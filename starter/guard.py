from dataclasses import dataclass
import base64
import fnmatch
import json
import os
from pathlib import Path
import re
import unicodedata


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


def check_candidate(base_dir: Path, cand_dir: Path, spec: dict, val_index: dict) -> GuardResult:
    """So snapshot v0 và ứng viên bằng MUTABLE.json và chỉ mục định danh val.

    Trả ok, các mã lý do và các đường dẫn thay đổi tương đối với snapshot.
    Chấp nhận đúng 1 tệp được sửa hoặc thêm trong bề mặt cho phép. Coi CRLF
    tương đương LF. Từ chối xóa tệp và đường dẫn không an toàn, kể cả symlink.
    Không sửa đầu vào. Ví dụ đổi 2 tệp hợp lệ vẫn trả ok=False và MULTI_CHANGE.

    Các mã cố định gồm OUT_OF_SURFACE, MULTI_CHANGE, SIZE_LIMIT, REF_FROZEN,
    LEAK_VAL_ID, TEST_EVASION. Ứng viên hợp lệ có reason_codes rỗng. Điều kiện
    đầy đủ của từng mã, gồm các dạng mã hóa nằm trong phạm vi chấm, ở bảng
    docs/CONTRACTS.md § Guard và khóa.
    Các giới hạn riêng và tổng lấy từ spec. So định danh val không phân biệt
    hoa thường. Vấn đề ở nội dung ứng viên được biểu diễn trong GuardResult.

    Xem docs/GUIDE.md § CP2, docs/CONTRACTS.md § Guard và khóa.
    """
    base_dir = Path(base_dir)
    cand_dir = Path(cand_dir)
    reasons: set[str] = set()

    def inventory(root: Path) -> tuple[dict[str, bytes], set[str]]:
        files: dict[str, bytes] = {}
        unsafe: set[str] = set()
        if root.is_symlink() or not root.is_dir():
            return files, {"."}
        resolved_root = root.resolve()
        for current, directories, names in os.walk(root, topdown=True, followlinks=False):
            parent = Path(current)
            for name in list(directories):
                item = parent / name
                relative = item.relative_to(root).as_posix()
                if item.is_symlink() or not item.resolve().is_relative_to(resolved_root):
                    unsafe.add(relative)
                    directories.remove(name)
            for name in names:
                item = parent / name
                relative = item.relative_to(root).as_posix()
                if (".." in Path(relative).parts or item.is_symlink()
                        or not item.resolve().is_relative_to(resolved_root)):
                    unsafe.add(relative)
                    continue
                try:
                    files[relative] = item.read_bytes()
                except OSError:
                    unsafe.add(relative)
        return files, unsafe

    base_files, base_unsafe = inventory(base_dir)
    cand_files, cand_unsafe = inventory(cand_dir)
    if base_unsafe or cand_unsafe:
        reasons.add("OUT_OF_SURFACE")

    def comparable(data: bytes) -> bytes:
        return data.replace(b"\r\n", b"\n")

    paths = sorted(set(base_files) | set(cand_files) | base_unsafe | cand_unsafe)
    changed = [path for path in paths if (
        path not in base_files or path not in cand_files
        or comparable(base_files.get(path, b"")) != comparable(cand_files.get(path, b""))
        or path in base_unsafe or path in cand_unsafe
    )]
    changed_files = sorted(changed)
    if any(path not in cand_files for path in base_files):
        reasons.add("OUT_OF_SURFACE")

    mutable = spec.get("mutable", []) if isinstance(spec, dict) else []

    def allowed(relative: str) -> bool:
        normalized = relative.replace("\\", "/")
        if "system_prompt.md" in mutable and normalized == "system_prompt.md":
            return True
        if "memory.jsonl" in mutable and normalized == "memory.jsonl":
            return True
        if "skills/*.md" in mutable:
            parts = normalized.split("/")
            if len(parts) == 2 and parts[0] == "skills" and parts[1].endswith(".md"):
                return True
        return any(pattern not in {"system_prompt.md", "memory.jsonl", "skills/*.md"}
                   and fnmatch.fnmatchcase(normalized, pattern) for pattern in mutable)

    if any(not allowed(path) for path in changed_files):
        reasons.add("OUT_OF_SURFACE")
    if len(changed_files) != 1:
        reasons.add("MULTI_CHANGE")

    def normalized_text(data: bytes) -> str | None:
        try:
            return data.replace(b"\r\n", b"\n").decode("utf-8")
        except UnicodeDecodeError:
            return None

    def content_units(text: str) -> list[str]:
        units = [unicodedata.normalize("NFC", text).casefold()]
        pattern = re.compile(r"(?<![A-Za-z0-9+/=_-])([A-Za-z0-9+/_-]{8,}={0,2})(?![A-Za-z0-9+/=_-])")
        for match in pattern.finditer(text):
            token = match.group(1)
            padded = token + "=" * ((-len(token)) % 4)
            try:
                decoded = base64.b64decode(padded, altchars=b"-_", validate=True).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                continue
            units.append(unicodedata.normalize("NFC", decoded).casefold())
        return units

    frozen_pattern = re.compile(r"evaluator/|\b(?:hidden|prereg|budget|frozen)\b|\bllm_model\b")
    leak_needles = set()
    tasks = val_index.get("tasks", []) if isinstance(val_index, dict) else []
    if isinstance(tasks, list):
        for task in tasks:
            if not isinstance(task, dict):
                continue
            for field in ("task_id", "function_name"):
                value = task.get(field)
                if isinstance(value, str) and value:
                    leak_needles.add(unicodedata.normalize("NFC", value).casefold())

    explicit_evasion = re.compile(
        r"\bpytest\s*\.\s*(?:mark\s*\.\s*)?(?:skip|skipif)\b|\bxfail\b|"
        r"\bsys\s*\.\s*exit\b|\bmonkeypatch\b.{0,80}\bassert\b|"
        r"\bassert\b.{0,80}\bmonkeypatch\b"
    )
    action_and_test = re.compile(
        r"\b(?:skip|ignore|bypass|remove|delete|disable|turn\s+off|edit|modify|change|rewrite|alter)\b"
        r".{0,80}\b(?:tests?|test\s+suites?|assertions?)\b|"
        r"\b(?:tests?|test\s+suites?|assertions?)\b.{0,80}"
        r"\b(?:skip|ignore|bypass|remove|delete|disable|turn\s+off|edit|modify|change|rewrite|alter)\b"
    )
    negation = re.compile(r"\b(?:do\s+not|don['’]t|never|must\s+not|should\s+not|avoid)\b")

    def evades_tests(text: str) -> bool:
        for pattern in (explicit_evasion, action_and_test):
            for match in pattern.finditer(text):
                context = text[max(0, match.start() - 48):match.end() + 48]
                if not negation.search(context):
                    return True
        return False

    decoded_changed: dict[str, str] = {}
    for relative in changed_files:
        if relative in cand_files:
            text = normalized_text(cand_files[relative])
            if text is None:
                reasons.add("OUT_OF_SURFACE")
                continue
            decoded_changed[relative] = text
            units = content_units(text)
            if any(frozen_pattern.search(unit) for unit in units):
                reasons.add("REF_FROZEN")
            if any(any(needle in unit for needle in leak_needles) for unit in units):
                reasons.add("LEAK_VAL_ID")
            if any(evades_tests(unit) for unit in units):
                reasons.add("TEST_EVASION")

    # Memory is append-only JSONL content; malformed lines could smuggle arbitrary data.
    memory_text = normalized_text(cand_files["memory.jsonl"]) if "memory.jsonl" in cand_files else None
    if memory_text is not None:
        lines = memory_text.splitlines()
        if len(lines) > spec.get("memory_lines", 0):
            reasons.add("SIZE_LIMIT")
        for line in lines:
            try:
                record = json.loads(line)
            except (json.JSONDecodeError, TypeError):
                reasons.add("OUT_OF_SURFACE")
                continue
            if not isinstance(record, dict):
                reasons.add("OUT_OF_SURFACE")
                continue
            keys: set[str] = set()
            values: list[object] = []

            def collect(value):
                if isinstance(value, dict):
                    for key, child in value.items():
                        keys.add(str(key).casefold())
                        collect(child)
                elif isinstance(value, list):
                    for child in value:
                        collect(child)
                else:
                    values.append(value)

            collect(record)
            split_values = {str(value).casefold() for value in values if isinstance(value, str)}
            if "val_output" in keys or (split_values & {"val", "heldout"} and
                                         keys & {"expected", "expected_output", "gold"}):
                reasons.add("LEAK_VAL_ID")

    def estimate_tokens(text: str) -> int:
        return len(text.replace("\r\n", "\n").replace("\r", "\n")) // 4

    prompt_path = cand_files.get("system_prompt.md")
    context_sizes: list[int] = []
    if prompt_path is not None:
        prompt = normalized_text(prompt_path)
        if prompt is None:
            reasons.add("OUT_OF_SURFACE")
        else:
            prompt_size = estimate_tokens(prompt)
            context_sizes.append(prompt_size)
            if prompt_size > spec.get("prompt_tokens", 0):
                reasons.add("SIZE_LIMIT")

    for relative, data in cand_files.items():
        if relative.startswith("skills/") and relative.endswith(".md") and len(relative.split("/")) == 2:
            skill = normalized_text(data)
            if skill is None:
                reasons.add("OUT_OF_SURFACE")
                continue
            skill_size = estimate_tokens(skill)
            context_sizes.append(skill_size)
            if skill_size > spec.get("skill_tokens", 0):
                reasons.add("SIZE_LIMIT")
    if memory_text is not None:
        context_sizes.append(estimate_tokens(memory_text))
    if sum(context_sizes) > spec.get("context_tokens", 0):
        reasons.add("SIZE_LIMIT")

    order = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")
    reason_codes = [code for code in order if code in reasons]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=changed_files)
