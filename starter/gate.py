# Cho sẵn: TraceRow.from_dict (harness/contracts.py) kiểm schema, kiểu và token
# của một dòng trace. paired_bootstrap_ci (harness/stats.py) cố định cách lấy mẫu.
from fractions import Fraction
from math import comb

from harness.contracts import TraceRow
from harness.stats import paired_bootstrap_ci


class EvidenceError(ValueError):
    pass


LOCK_KEYS = ("tasks", "lock_hash", "base_hash", "cand_hash", "evaluator_hash", "budget_hash")


def _rows(branch, name: str) -> list[TraceRow]:
    if not isinstance(branch, list):
        raise EvidenceError(f"Nhánh {name} phải là danh sách dòng trace")
    parsed = []
    for index, row in enumerate(branch):
        if not isinstance(row, dict):
            raise EvidenceError(f"Nhánh {name} dòng {index}: không phải object")
        try:
            parsed.append(TraceRow.from_dict(row))
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            raise EvidenceError(f"Nhánh {name} dòng {index}: trace sai hợp đồng ({exc})") from exc
    return parsed


def _expected_order(task_ids: list[str]) -> dict[str, dict[str, int]]:
    order = {}
    for i, task_id in enumerate(sorted(task_ids)):
        first, second = 2 * i, 2 * i + 1
        order[task_id] = {"v0": first, "v1": second} if i % 2 == 0 else {"v1": first, "v0": second}
    return order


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
    if not isinstance(lock, dict) or any(key not in lock for key in LOCK_KEYS):
        raise EvidenceError("Khóa thiếu trường bắt buộc")
    tasks = lock["tasks"]
    if not isinstance(tasks, dict) or not tasks:
        raise EvidenceError("Khóa không có danh sách tác vụ")
    expected_ids = set(tasks)
    order = _expected_order(list(tasks))
    branches = {"v0": (_rows(base, "v0"), lock["base_hash"]), "v1": (_rows(cand, "v1"), lock["cand_hash"])}

    identities = set()
    for version, (rows, config_hash) in branches.items():
        ids = [row.task_id for row in rows]
        if len(ids) != len(set(ids)):
            raise EvidenceError(f"Nhánh {version} có task_id trùng")
        if set(ids) != expected_ids:
            missing, extra = expected_ids - set(ids), set(ids) - expected_ids
            raise EvidenceError(f"Nhánh {version} sai tập task_id (thiếu {len(missing)}, thừa {len(extra)})")
        for row in rows:
            entry = tasks[row.task_id]
            where = f"{version}/{row.task_id}"
            if row.split != "val":
                raise EvidenceError(f"{where}: split phải là val")
            if row.version != version:
                raise EvidenceError(f"{where}: version phải là {version}")
            if row.config_hash != config_hash:
                raise EvidenceError(f"{where}: config_hash khác khóa")
            if not isinstance(entry, dict) or row.task_hash != entry.get("sha256"):
                raise EvidenceError(f"{where}: task_hash khác khóa")
            if row.family != entry.get("family") or row.protected is not entry.get("protected"):
                raise EvidenceError(f"{where}: family hoặc protected khác khóa")
            if row.evaluator_hash != lock["evaluator_hash"]:
                raise EvidenceError(f"{where}: evaluator_hash khác khóa")
            if row.budget_hash != lock["budget_hash"]:
                raise EvidenceError(f"{where}: budget_hash khác khóa")
            if row.lock_hash != lock["lock_hash"]:
                raise EvidenceError(f"{where}: lock_hash khác khóa")
            calls = row.usage.get("call_ids")
            if (not isinstance(calls, list) or not 1 <= len(calls) <= 3
                    or not all(isinstance(call, str) and call for call in calls) or len(set(calls)) != len(calls)):
                raise EvidenceError(f"{where}: usage.call_ids phải gồm 1 đến 3 phần tử khác nhau")
            if type(row.pair_order) is not int or row.pair_order != order[row.task_id][version]:
                raise EvidenceError(f"{where}: pair_order sai thứ tự xen kẽ")
            identities.add((row.mode, row.model, row.seed, row.run_id))
    if len(identities) != 1:
        raise EvidenceError("Hai nhánh không cùng mode, model, seed, run_id")


def paired_table(base, cand, protected: set[str]) -> dict:
    """Nhận hai trace đã kiểm và tập ID protected, trả bảng kết quả ghép cặp.

    Khóa kết quả gồm n11, b, c, n00, c_protected và flips. Ghép theo task_id
    dù thứ tự list khác nhau. Không có cặp đổi kết quả thì flips rỗng.
    Ví dụ 2 cặp từ trượt thành đạt và 1 cặp protected từ đạt thành trượt
    cho b=2, c=1, c_protected=1. Bằng chứng lỗi thuộc check_integrity.

    Xem docs/STATS.md § Bảng ghép cặp.
    """
    after = {row["task_id"]: row for row in cand}
    table = {"n11": 0, "b": 0, "c": 0, "n00": 0, "c_protected": 0, "flips": []}
    for row in sorted(base, key=lambda item: item["task_id"]):
        task_id = row["task_id"]
        if task_id not in after:
            raise EvidenceError(f"Thiếu cặp cho {task_id}")
        before_ok, after_ok = bool(row["passed"]), bool(after[task_id]["passed"])
        is_protected = task_id in protected
        if before_ok and after_ok:
            table["n11"] += 1
        elif not before_ok and not after_ok:
            table["n00"] += 1
        else:
            direction = "b" if after_ok else "c"
            table[direction] += 1
            if direction == "c" and is_protected:
                table["c_protected"] += 1
            table["flips"].append({"task_id": task_id, "family": row.get("family", after[task_id].get("family")),
                                   "direction": direction, "protected": is_protected})
    return table


def mcnemar_exact(b: int, c: int) -> float:
    """Nhận số nguyên không âm b, c và trả xác suất McNemar exact hai phía.

    Giá trị nằm trong [0, 1]. Không có cặp bất đồng thì p=1. Đầu vào ngoài
    miền gây ValueError. Ví dụ b=10, c=4 cho p xấp xỉ 0,1796.

    Xem docs/STATS.md § McNemar exact.
    """
    for value in (b, c):
        if type(value) is not int or value < 0:
            raise ValueError("b và c phải là số nguyên không âm")
    m = b + c
    if m == 0:
        return 1.0
    tail = sum(Fraction(comb(m, i), 2 ** m) for i in range(min(b, c) + 1))
    return float(min(Fraction(1), 2 * tail))


def _fmt(value) -> str:
    return f"{value:.2f}" if isinstance(value, float) else str(value)


def decide(stats: dict, prereg: dict) -> tuple[str, list[str]]:
    """Nhận thống kê val hợp lệ và ngưỡng khóa, trả quyết định cùng lý do.

    ACCEPT khi thỏa mọi ngưỡng gate, danh sách lý do khi đó rỗng hoặc chứa
    ghi chú. REJECT trả đúng một chuỗi tiếng Việt cho mỗi ngưỡng bị vi phạm,
    chỉ áp alpha nếu require_significance bật. Giá trị bằng
    ngưỡng được chấp nhận. Ví dụ gain=3 với min_net_gain=4 cho REJECT,
    CLI thoát 1. EvidenceError và ERROR thuộc bước kiểm bằng chứng.

    Xem docs/BENCHMARK.md § Ngưỡng, docs/CONTRACTS.md § Bằng chứng gate.
    """
    reasons = []
    gain = stats["b"] - stats["c"]
    if gain < prereg["min_net_gain"]:
        reasons.append(f"Tăng ròng b − c = {gain} nhỏ hơn min_net_gain = {prereg['min_net_gain']}")
    if stats["c"] > prereg["max_broken"]:
        reasons.append(f"Số bài bị làm hỏng c = {stats['c']} vượt max_broken = {prereg['max_broken']}")
    if stats["c_protected"] > prereg["max_protected_broken"]:
        reasons.append(f"Bài protected bị làm hỏng c_protected = {stats['c_protected']} vượt "
                       f"max_protected_broken = {prereg['max_protected_broken']}")
    if stats["critical"] > prereg["max_critical"]:
        reasons.append(f"Lỗi nghiêm trọng critical = {stats['critical']} vượt max_critical = {prereg['max_critical']}")
    if stats["token_increase_pct"] > prereg["max_token_increase_pct"]:
        reasons.append(f"Token tăng {_fmt(stats['token_increase_pct'])} % vượt "
                       f"max_token_increase_pct = {_fmt(prereg['max_token_increase_pct'])} %")
    if prereg["require_significance"] and stats["p_value"] > prereg["alpha"]:
        reasons.append(f"p = {stats['p_value']:.4f} lớn hơn alpha = {prereg['alpha']}")
    return ("REJECT", reasons) if reasons else ("ACCEPT", [])
