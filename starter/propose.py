from pathlib import Path
import json
import shutil
from pathlib import PurePosixPath

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.proposals import Proposal, parse_proposal, write_candidate_record


def build_reflection_prompt(clusters: list[dict], config_dir: Path, max_cards: int = 3) -> list[dict]:
    """Nhận các cụm dev và snapshot v0, trả messages chứa role và content.

    Message cuối có content là chuỗi JSON với 3 khóa split ("dev"), cards và
    config. Card lấy từ các cụm đầu danh sách theo đúng thứ tự nhận vào, tối
    đa min(3, max_cards) và không âm. Mỗi card có key, count (len task_ids) và
    events tóm tắt từ dev (chỉ giữ suite, passed, attempt, failed_tags).
    config ánh xạ đường dẫn tương đối (system_prompt.md, skills/*.md,
    memory.jsonl) sang nội dung của snapshot. Không gửi nội dung test hoặc
    metadata riêng của evaluator. Từ chối cụm ngoài dev
    bằng ValueError. Ví dụ 5 cụm dev với max_cards=9 cho tối đa 3 card.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    cards = []
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm từ split dev")
    for cluster in clusters[:max(0, min(3, max_cards))]:
        summaries = []
        for item in cluster.get("evidence", []):
            if not isinstance(item, dict) or item.get("split") != "dev":
                raise ValueError("Evidence của proposer phải thuộc split dev")
            event = item.get("event")
            if not isinstance(event, dict) or event.get("type") != "test_result":
                continue
            summaries.append({key: event[key] for key in ("suite", "passed", "attempt", "failed_tags")
                              if key in event})
        cards.append({"key": cluster.get("key", ""),
                      "count": len(set(cluster.get("task_ids", []))),
                      "events": summaries})

    config_dir = Path(config_dir)
    config = {}
    prompt_path = config_dir / "system_prompt.md"
    if prompt_path.is_file():
        config["system_prompt.md"] = prompt_path.read_text(encoding="utf-8")
    skills_dir = config_dir / "skills"
    if skills_dir.is_dir():
        for path in sorted(skills_dir.glob("*.md")):
            if path.is_symlink():
                raise ValueError("Snapshot cấu hình chứa symlink")
            config[path.relative_to(config_dir).as_posix()] = path.read_text(encoding="utf-8")
    memory_path = config_dir / "memory.jsonl"
    if memory_path.is_file():
        config["memory.jsonl"] = memory_path.read_text(encoding="utf-8")

    payload = json.dumps({"split": "dev", "cards": cards, "config": config},
                         ensure_ascii=False, sort_keys=True)
    return [
        {"role": "system", "content": "Review only the supplied dev failure evidence and current configuration. "
                                       "Suggest one focused, evidence-based improvement. Do not use validation data."},
        {"role": "user", "content": payload},
    ]


def make_candidate(proposal: Proposal, base_dir: Path, out_dir: Path) -> Path:
    """Áp Proposal lên bản sao snapshot base_dir và trả đường dẫn out_dir.

    Tạo đúng 1 thay đổi cấu hình, rồi gọi write_candidate_record(out_dir,
    proposal, before, after) với nội dung trước và sau của target_file để ghi
    diff cạnh out_dir và results/candidate.json. edit_prompt và add_skill thay
    hoặc tạo cả tệp, add_memory nối vào cuối memory.jsonl. Không sửa
    state.json: checksum memory do bước release tính lại, sửa ở đây sẽ thành
    tệp đổi thứ hai và bị guard từ chối. Giữ nguyên các tệp khác. Từ chối ghi đè thư mục
    ứng viên, skill trùng và thay đổi rỗng bằng ValueError. Lỗi đọc hoặc ghi
    có thể gây OSError. Ví dụ nối 3 dòng memory chỉ đổi 1 tệp và sinh 1 diff.

    Xem docs/GUIDE.md § CP3, docs/CONTRACTS.md § Proposer.
    """
    base_dir = Path(base_dir)
    out_dir = Path(out_dir)
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError("Thư mục ứng viên đã tồn tại")
    if not base_dir.is_dir():
        raise ValueError("Snapshot gốc không hợp lệ")
    if not isinstance(proposal, Proposal) or not all(isinstance(value, str) for value in
            (proposal.change_type, proposal.target_file, proposal.content, proposal.target_cluster,
             proposal.hypothesis)):
        raise ValueError("Proposal không hợp lệ")

    target = PurePosixPath(proposal.target_file)
    if proposal.change_type == "edit_prompt":
        if target.as_posix() != "system_prompt.md":
            raise ValueError("Đường dẫn prompt không hợp lệ")
    elif proposal.change_type == "add_skill":
        if (len(target.parts) != 2 or target.parts[0] != "skills" or target.suffix != ".md"
                or target.name in {".", ".."}):
            raise ValueError("Đường dẫn skill không hợp lệ")
    elif proposal.change_type == "add_memory":
        if target.as_posix() != "memory.jsonl":
            raise ValueError("Đường dẫn memory không hợp lệ")
    else:
        raise ValueError("Loại thay đổi không được hỗ trợ")

    before = ""
    after = proposal.content
    source = base_dir.joinpath(*target.parts)
    if proposal.change_type == "add_skill":
        if source.exists():
            raise ValueError("Skill đã tồn tại")
    else:
        if not source.is_file() or source.is_symlink():
            raise ValueError("Tệp đích không hợp lệ")
        before = source.read_text(encoding="utf-8")
        if proposal.change_type == "add_memory":
            lines = proposal.content.strip().splitlines()
            if not 1 <= len(lines) <= 5:
                raise ValueError("Memory cần từ 1 đến 5 object JSONL")
            for line in lines:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError("Memory JSONL không hợp lệ") from exc
                if not isinstance(record, dict):
                    raise ValueError("Mỗi dòng memory phải là object JSON")
            separator = "" if not before or before.endswith("\n") else "\n"
            after = before + separator + "\n".join(lines) + "\n"
    if before.replace("\r\n", "\n") == after.replace("\r\n", "\n"):
        raise ValueError("Thay đổi ứng viên rỗng")

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    try:
        shutil.copytree(base_dir, out_dir)
        destination = out_dir.joinpath(*target.parts)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(after, encoding="utf-8")
        write_candidate_record(out_dir, proposal, before, after)
    except Exception:
        if out_dir.exists():
            shutil.rmtree(out_dir)
        raise
    return out_dir
