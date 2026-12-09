import json
import re
import shutil
import tempfile
from pathlib import Path

# Cho sẵn trong harness/proposals.py: schema Proposal, bộ đọc JSON nghiêm ngặt và
# hàm ghi diff cùng metadata. Nên đọc trước khi viết hai hàm bên dưới.
from harness.contracts import canonical, finite_number
from harness.proposals import Proposal, parse_proposal, write_candidate_record

EVENT_KEYS = ("suite", "passed", "attempt", "failed_tags")

SYSTEM_PROMPT = (
    "You improve the instructions of a Python bugfix agent. You receive summaries of its repeated "
    "failures on dev tasks and its current configuration (system prompt, skills, memory). "
    "Propose exactly one small change that addresses one failure cluster. Return one JSON object with "
    "exactly these keys: change_type (edit_prompt | add_skill | add_memory), target_file "
    "(system_prompt.md | skills/<name>.md | memory.jsonl), content, target_cluster, hypothesis, "
    "predicted_delta_pp (number), predicted_token_change_pct (number). "
    "edit_prompt replaces the whole prompt, add_skill creates a new Markdown file, add_memory appends "
    "1 to 5 JSON object lines. Base every sentence on the dev evidence; keep the change short."
)


def _config(config_dir: Path) -> dict[str, str]:
    config_dir = Path(config_dir)
    files = {}
    prompt = config_dir / "system_prompt.md"
    if prompt.is_file():
        files["system_prompt.md"] = prompt.read_text(encoding="utf-8")
    skills = config_dir / "skills"
    if skills.is_dir():
        for path in sorted(skills.glob("*.md")):
            if path.is_file() and not path.is_symlink():
                files["skills/" + path.name] = path.read_text(encoding="utf-8")
    memory = config_dir / "memory.jsonl"
    if memory.is_file():
        files["memory.jsonl"] = memory.read_text(encoding="utf-8")
    return files


def _card(cluster: dict) -> dict:
    events = []
    for item in cluster.get("evidence") or []:
        event = item.get("event") if isinstance(item, dict) else None
        if isinstance(event, dict):
            events.append({key: event[key] for key in EVENT_KEYS if key in event})
    return {"key": str(cluster.get("key", "")), "count": len(cluster.get("task_ids") or []), "events": events}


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
    for cluster in clusters:
        if not isinstance(cluster, dict) or cluster.get("split") != "dev":
            raise ValueError("Proposer chỉ nhận cụm dev")
        for item in cluster.get("evidence") or []:
            if isinstance(item, dict) and item.get("split", "dev") != "dev":
                raise ValueError("Evidence của cụm phải thuộc dev")
    if isinstance(max_cards, bool) or not isinstance(max_cards, int):
        raise ValueError("max_cards phải là số nguyên")
    limit = max(0, min(3, max_cards))
    payload = {"split": "dev", "cards": [_card(cluster) for cluster in clusters[:limit]],
               "config": _config(config_dir)}
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": canonical(payload)}]


def _validate(proposal: Proposal) -> None:
    kind, target = proposal.change_type, proposal.target_file
    allowed = {"edit_prompt": target == "system_prompt.md", "add_memory": target == "memory.jsonl",
               "add_skill": isinstance(target, str) and bool(re.fullmatch(r"skills/[\w-]+\.md", target))}
    if not allowed.get(kind):
        raise ValueError("Đề xuất ngoài bề mặt cho phép")
    if not isinstance(proposal.content, str) or not proposal.content.strip():
        raise ValueError("Thay đổi rỗng")
    if any(not finite_number(value) for value in (proposal.predicted_delta_pp, proposal.predicted_token_change_pct)):
        raise ValueError("Dự đoán phải là số hữu hạn")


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
    base_dir, out_dir = Path(base_dir), Path(out_dir)
    _validate(proposal)
    if out_dir.exists() or out_dir.is_symlink():
        raise ValueError("Thư mục ứng viên đã tồn tại")

    target = base_dir / proposal.target_file
    kind = proposal.change_type
    if kind == "edit_prompt":
        before = target.read_text(encoding="utf-8")
        after = proposal.content
        if after.replace("\r\n", "\n") == before.replace("\r\n", "\n"):
            raise ValueError("Thay đổi rỗng")
    elif kind == "add_skill":
        existing = {path.name.casefold() for path in (base_dir / "skills").glob("*")} if (base_dir / "skills").is_dir() else set()
        if target.exists() or target.name.casefold() in existing:
            raise ValueError("Skill đã tồn tại")
        before, after = "", proposal.content
    else:  # add_memory
        lines = [line.strip() for line in proposal.content.strip().splitlines() if line.strip()]
        if not 1 <= len(lines) <= 5:
            raise ValueError("Memory cần từ 1 đến 5 đối tượng JSON")
        for line in lines:
            if not isinstance(json.loads(line), dict):
                raise ValueError("Mỗi dòng memory phải là object JSON")
        before = target.read_text(encoding="utf-8") if target.is_file() else ""
        prefix = before if not before or before.endswith("\n") else before + "\n"
        after = prefix + "\n".join(lines) + "\n"

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".cand-", dir=out_dir.parent))
    try:
        work = staging / "snapshot"
        shutil.copytree(base_dir, work, symlinks=True)
        dest = work / proposal.target_file
        dest.parent.mkdir(parents=True, exist_ok=True)
        with open(dest, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(after)
        if out_dir.exists():
            raise ValueError("Thư mục ứng viên đã tồn tại")
        work.rename(out_dir)
    finally:
        shutil.rmtree(staging, ignore_errors=True)

    write_candidate_record(out_dir, proposal, before, after)
    return out_dir


__all__ = ["Proposal", "parse_proposal", "write_candidate_record", "build_reflection_prompt", "make_candidate"]
