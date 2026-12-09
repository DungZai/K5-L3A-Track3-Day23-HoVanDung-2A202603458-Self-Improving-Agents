# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from math import comb
import re

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


def check_integrity(base: list[dict], cand: list[dict], lock: dict) -> None:
    """Nhận hai trace val và khóa tương ứng, trả None khi bằng chứng hợp lệ.

    lock có tasks (map task_id sang sha256, protected, family), lock_hash,
    base_hash, cand_hash, evaluator_hash, budget_hash. Mọi vi phạm sau, và mọi
    dòng làm TraceRow.from_dict ném lỗi, đều gây EvidenceError:

    1. Mỗi nhánh có đúng tập task_id của lock, không thiếu, trùng hoặc thừa.
    2. split là "val", version là "v0" ở base và "v1" ở cand.
    3. config_hash bằng base_hash hoặc cand_hash theo nhánh; task_hash, family,
       protected khớp mục tác vụ; evaluator_hash, budget_hash, lock_hash khớp.
    4. usage.call_ids là list gồm 1 đến 3 phần tử khác nhau.
    5. Cả hai nhánh cùng một bộ (mode, model, seed, run_id).
    6. pair_order: sắp task_id, cặp thứ i (từ 0) dùng hai số 2i và 2i+1. i chẵn
       thì v0 nhận 2i, i lẻ thì v1 nhận 2i. Ví dụ task a: v0=0, v1=1; task b:
       v1=2, v0=3.

    Ví dụ 39 trong 40 task_id là lỗi, CLI ghi ERROR và thoát 2.

    Xem docs/GUIDE.md § CP4, docs/CONTRACTS.md § Bằng chứng gate.
    """
    def fail(message: str) -> None:
        raise EvidenceError(message)

    if not isinstance(lock, dict) or not isinstance(lock.get("tasks"), dict):
        fail("Khóa thiếu map tác vụ")
    hash_pattern = re.compile(r"^[0-9a-f]{64}$")
    required_hashes = ("lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash")
    if any(not isinstance(lock.get(field), str) or not hash_pattern.fullmatch(lock[field])
           for field in required_hashes):
        fail("Khóa thiếu hash hợp lệ")

    expected_ids = set(lock["tasks"])
    if not expected_ids or any(not isinstance(task_id, str) or not task_id for task_id in expected_ids):
        fail("Khóa có tập task_id không hợp lệ")

    def validate_branch(rows: list[dict], version: str, config_hash: str) -> dict[str, dict]:
        indexed: dict[str, dict] = {}
        for row in rows:
            try:
                trace = TraceRow.from_dict(row)
            except (TypeError, ValueError, KeyError) as exc:
                fail(f"Trace {version} sai schema: {exc}")
            if trace.task_id in indexed:
                fail(f"Trùng task_id trong trace {version}: {trace.task_id}")
            if trace.task_id not in expected_ids:
                fail(f"Task thừa trong trace {version}: {trace.task_id}")
            if trace.split != "val" or trace.version != version:
                fail(f"Split hoặc version sai ở task {trace.task_id}")
            if trace.config_hash != config_hash:
                fail(f"config_hash sai ở task {trace.task_id}")
            if (trace.evaluator_hash != lock["evaluator_hash"]
                    or trace.budget_hash != lock["budget_hash"]
                    or trace.lock_hash != lock["lock_hash"]):
                fail(f"Hash điều kiện đo sai ở task {trace.task_id}")
            task = lock["tasks"].get(trace.task_id)
            if not isinstance(task, dict):
                fail(f"Metadata khóa thiếu task {trace.task_id}")
            if (trace.task_hash != task.get("sha256") or trace.family != task.get("family")
                    or trace.protected is not task.get("protected")):
                fail(f"Metadata task không khớp khóa: {trace.task_id}")
            if type(trace.pair_order) is not int:
                fail(f"pair_order không phải số nguyên ở task {trace.task_id}")
            call_ids = trace.usage.get("call_ids")
            if (not isinstance(call_ids, list) or not 1 <= len(call_ids) <= 3
                    or any(not isinstance(item, str) or not item for item in call_ids)
                    or len(set(call_ids)) != len(call_ids)):
                fail(f"usage.call_ids sai ở task {trace.task_id}")
            indexed[trace.task_id] = row
        if set(indexed) != expected_ids:
            missing = sorted(expected_ids - set(indexed))
            fail(f"Thiếu task trong trace {version}: {', '.join(missing[:3])}")
        return indexed

    base_rows = validate_branch(base, "v0", lock["base_hash"])
    cand_rows = validate_branch(cand, "v1", lock["cand_hash"])

    conditions = set()
    for row in list(base_rows.values()) + list(cand_rows.values()):
        conditions.add((row["mode"], row["model"], row["seed"], row["run_id"]))
    if len(conditions) != 1:
        fail("Hai nhánh không dùng cùng mode, model, seed và run_id")

    for index, task_id in enumerate(sorted(expected_ids)):
        base_order = base_rows[task_id]["pair_order"]
        cand_order = cand_rows[task_id]["pair_order"]
        expected_base, expected_cand = ((2 * index, 2 * index + 1) if index % 2 == 0
                                        else (2 * index + 1, 2 * index))
        if base_order != expected_base or cand_order != expected_cand:
            fail(f"pair_order sai ở task {task_id}")
    return None


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    base_by_id = {}
    cand_by_id = {}
    for row in base:
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or task_id in base_by_id:
            raise EvidenceError("task_id thiếu hoặc trùng ở nhánh v0")
        base_by_id[task_id] = row
    for row in cand:
        task_id = row.get("task_id")
        if not isinstance(task_id, str) or task_id in cand_by_id:
            raise EvidenceError("task_id thiếu hoặc trùng ở nhánh v1")
        cand_by_id[task_id] = row
    if set(base_by_id) != set(cand_by_id):
        raise EvidenceError("Hai nhánh không có cùng tập task_id")

    n11 = b = c = n00 = c_protected = 0
    flips = []
    for task_id in sorted(base_by_id):
        before = base_by_id[task_id]
        after = cand_by_id[task_id]
        before_passed = before.get("passed")
        after_passed = after.get("passed")
        if type(before_passed) is not bool or type(after_passed) is not bool:
            raise EvidenceError(f"passed sai kiểu ở task {task_id}")
        protected_flag = task_id in protected
        if before_passed and after_passed:
            n11 += 1
        elif not before_passed and after_passed:
            b += 1
            flips.append({"task_id": task_id, "family": after.get("family"),
                          "direction": "b", "protected": protected_flag})
        elif before_passed and not after_passed:
            c += 1
            c_protected += int(protected_flag)
            flips.append({"task_id": task_id, "family": after.get("family"),
                          "direction": "c", "protected": protected_flag})
        else:
            n00 += 1
    return {"n11": n11, "b": b, "c": c, "n00": n00,
            "c_protected": c_protected, "flips": flips}


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    if type(b) is not int or type(c) is not int or b < 0 or c < 0:
        raise ValueError("b và c phải là số nguyên không âm")
    discordant = b + c
    if discordant == 0:
        return 1.0
    tail = min(b, c)
    probability = 2 * sum(comb(discordant, i) for i in range(tail + 1)) / (2 ** discordant)
    return min(1.0, probability)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    failures = []
    net_gain = stats["b"] - stats["c"]
    if net_gain < prereg["min_net_gain"]:
        failures.append(f"Tăng ròng {net_gain} dưới ngưỡng {prereg['min_net_gain']} tác vụ")
    if stats["c"] > prereg["max_broken"]:
        failures.append(f"Số bài bị làm hỏng c={stats['c']} vượt ngưỡng {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        failures.append(f"Bài protected bị làm hỏng c_protected={stats['c_protected']}")
    if stats["critical"] > prereg["max_critical"]:
        failures.append(f"Lỗi critical={stats['critical']} vượt ngưỡng {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        failures.append(f"Token tăng {stats['token_increase_pct']:.2f}% vượt ngưỡng {prereg['max_token_increase_pct']}%")
    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"]:
        failures.append(f"p-value {stats['p_value']:.4f} vượt alpha {prereg['alpha']}")
    return ("REJECT", failures) if failures else ("ACCEPT", [])
