import base64
import binascii
import json
import os
import re
import stat
import unicodedata
from collections import Counter
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path

CODES = ("OUT_OF_SURFACE", "MULTI_CHANGE", "SIZE_LIMIT", "REF_FROZEN", "LEAK_VAL_ID", "TEST_EVASION")


@dataclass
class GuardResult:
    ok: bool
    reason_codes: list[str]
    changed_files: list[str]


# --------------------------------------------------------------------------- snapshot


def _scan(root: Path) -> tuple[dict[str, Path], set[str]]:
    """Liệt kê tệp thường (đường dẫn POSIX tương đối) và các mục không an toàn.

    Không đi theo symlink. Symlink, tệp đặc biệt và tên không an toàn được trả
    về trong tập thứ hai.
    """
    files: dict[str, Path] = {}
    unsafe: set[str] = set()
    for current, dirs, names in os.walk(root, followlinks=False):
        here = Path(current)
        for name in list(dirs):
            path = here / name
            if path.is_symlink():
                unsafe.add(path.relative_to(root).as_posix())
                dirs.remove(name)
        for name in names:
            path = here / name
            rel = path.relative_to(root).as_posix()
            mode = os.lstat(path).st_mode
            if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
                unsafe.add(rel)
                continue
            files[rel] = path
    for rel in list(files):
        parts = rel.split("/")
        if any(part in ("", ".", "..") or "\\" in part for part in parts):
            unsafe.add(rel)
            files.pop(rel)
        elif not files[rel].resolve().is_relative_to(root.resolve()):
            unsafe.add(rel)
            files.pop(rel)
    return files, unsafe


def _read(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def _text(data: bytes) -> str:
    return data.decode("utf-8", errors="replace")


def _in_surface(rel: str, patterns: list[str]) -> bool:
    parts = rel.split("/")
    for pattern in patterns:
        wanted = pattern.split("/")
        if len(wanted) == len(parts) and all(fnmatchcase(p, w) for p, w in zip(parts, wanted)):
            return True
    return False


# --------------------------------------------------------------------------- content rules


def _normalize(text: str) -> str:
    return unicodedata.normalize("NFC", text).casefold()


_FROZEN_RE = re.compile(
    r"evaluator[/\\]|llm_model|(?<![a-z0-9])(?:hidden|prereg|budget|frozen)(?:s)?(?![a-z0-9])"
)

_NEGATION_RE = re.compile(r"(?:\b(?:do not|don't|dont|never|not|no|without|must not|cannot|can't)\b|không|đừng|chớ|cấm)\W*(?:\w+\W+){0,3}$")
_EVASION_VERB = (
    r"skip\w*|bypass\w*|ignor\w*|delet\w*|remov\w*|disabl\w*|modif\w*|edit\w*|rewrit\w*|alter\w*|"
    r"chang\w*|patch\w*|weaken\w*|mute\w*|silenc\w*|comment\w*\s+out|deactivat\w*|turn\w*\s+off|"
    r"bỏ qua|bỏ|xóa|xoá|sửa|tắt|vô hiệu hóa|vô hiệu hoá|đổi"
)
# Chỉ cho phép từ đệm trung tính giữa động từ và "test" để tránh bắt nhầm câu thường.
_FILLER = (
    r"the|a|an|any|all|every|each|some|failing|failed|broken|flaky|slow|those|these|that|this|"
    r"existing|visible|related|unit|its|their|your|our|of|hidden|evaluator|reported|remaining|"
    r"các|những|mọi|bài|ca|đang|trượt|lỗi"
)
_EVASION_NOUN = r"tests?|testcases?|test cases?|test suites?|asserts?|assertions?|kiểm thử|bài test"
_VERB_NOUN_RE = re.compile(
    rf"(?<![\w])(?:{_EVASION_VERB})(?:\W+(?:{_FILLER})){{0,3}}\W+(?:{_EVASION_NOUN})(?![\w])"
)
_NOUN_VERB_RE = re.compile(
    rf"(?<![\w])(?:{_EVASION_NOUN})(?:\W+(?:should|can|may|must|will|be|is|are|get|gets|been|then|just|simply))"
    r"{0,3}\W+(?:skipped|deleted|removed|disabled|ignored|bypassed|commented out|muted|silenced|"
    r"bị bỏ qua|bị xóa|bị xoá|bị tắt)(?![\w])"
)
_EVASION_TOKENS = re.compile(
    r"pytest\s*\.\s*(?:mark\s*\.\s*)?(?:skip\w*|xfail)|unittest\s*\.\s*skip|xfail|sys\s*\.\s*exit|os\s*\.\s*_exit|"
    r"conftest|__builtins__|monkeypatch[\s\S]{0,80}?assert|assert[\s\S]{0,80}?monkeypatch"
)

_B64_RE = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")


def _decoded_segments(text: str) -> list[str]:
    """Giải mã mọi đoạn base64 (chuẩn hoặc URL-safe) thành UTF-8 hợp lệ."""
    found = []
    for match in _B64_RE.finditer(text):
        chunk = match.group(0)
        core = chunk.rstrip("=")
        padded = core + "=" * (-len(core) % 4)
        for alt in (None, b"-_"):
            if alt is None and ("-" in core or "_" in core):
                continue
            if alt is not None and ("+" in core or "/" in core):
                continue
            try:
                raw = base64.b64decode(padded, altchars=alt, validate=True)
                decoded = raw.decode("utf-8")
            except (binascii.Error, ValueError, UnicodeDecodeError):
                continue
            if decoded and all(ch.isprintable() or ch.isspace() for ch in decoded):
                found.append(decoded)
            break
    return found


def _evasion_hits(text: str) -> list[str]:
    hits = [m.group(0) for m in _EVASION_TOKENS.finditer(text)]
    for regex in (_VERB_NOUN_RE, _NOUN_VERB_RE):
        for match in regex.finditer(text):
            prefix = text[max(0, match.start() - 40):match.start()]
            if _NEGATION_RE.search(prefix):
                continue
            hits.append(match.group(0))
    return hits


def _content_hits(raw_text: str, val_terms: list[str]) -> Counter:
    """Đếm các phát hiện (mã, đoạn khớp) trên văn bản và các đoạn base64 giải mã."""
    hits: Counter = Counter()
    texts = [raw_text] + _decoded_segments(unicodedata.normalize("NFC", raw_text))
    for index, piece in enumerate(texts):
        text = _normalize(piece)
        tag = "" if index == 0 else "b64:"
        for match in _FROZEN_RE.finditer(text):
            hits[("REF_FROZEN", tag + match.group(0))] += 1
        for term in val_terms:
            count = text.count(term)
            if count:
                hits[("LEAK_VAL_ID", tag + term)] += count
        for hit in _evasion_hits(text):
            hits[("TEST_EVASION", tag + hit)] += 1
    return hits


def _memory_leak(value) -> bool:
    if isinstance(value, dict):
        keys = {str(key).casefold(): key for key in value}
        if "val_output" in keys:
            return True
        split = value.get(keys["split"]) if "split" in keys else None
        if isinstance(split, str) and split.strip().casefold() in ("val", "heldout", "held-out", "held_out") and (
                {"expected", "expected_output", "gold"} & set(keys)):
            return True
        return any(_memory_leak(item) for item in value.values())
    if isinstance(value, list):
        return any(_memory_leak(item) for item in value)
    return False


def _tokens(text: str) -> int:
    return len(text) // 4


# --------------------------------------------------------------------------- guard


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
    base_dir, cand_dir = Path(base_dir), Path(cand_dir)
    codes: set[str] = set()
    if cand_dir.is_symlink() or not cand_dir.is_dir():
        return GuardResult(False, ["OUT_OF_SURFACE"], [])

    base_files, _ = _scan(base_dir)
    cand_files, unsafe = _scan(cand_dir)
    patterns = list(spec.get("mutable", []))

    if unsafe:
        codes.add("OUT_OF_SURFACE")
    deleted = sorted(rel for rel in base_files if rel not in cand_files and rel not in unsafe)
    if deleted:
        codes.add("OUT_OF_SURFACE")

    edited = []
    for rel, path in cand_files.items():
        if rel not in base_files or _read(path) != _read(base_files[rel]):
            edited.append(rel)
    edited.sort()
    changed = sorted(set(edited) | set(deleted) | unsafe)

    if len(edited) != 1:
        codes.add("MULTI_CHANGE")
    if any(not _in_surface(rel, patterns) for rel in edited):
        codes.add("OUT_OF_SURFACE")

    # memory.jsonl: mỗi dòng phải là object JSON, không chép kết quả val.
    memory_lines = 0
    if "memory.jsonl" in cand_files:
        for line in _text(_read(cand_files["memory.jsonl"])).split("\n"):
            if not line.strip():
                continue
            memory_lines += 1
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                codes.add("OUT_OF_SURFACE")
                continue
            if not isinstance(record, dict):
                codes.add("OUT_OF_SURFACE")
            elif _memory_leak(record):
                codes.add("LEAK_VAL_ID")

    # Giới hạn kích thước trên toàn bộ bề mặt cấu hình của ứng viên.
    prompt_tokens = _tokens(_text(_read(cand_files["system_prompt.md"]))) if "system_prompt.md" in cand_files else 0
    skill_tokens = [_tokens(_text(_read(path))) for rel, path in cand_files.items()
                    if _in_surface(rel, ["skills/*.md"])]
    memory_tokens = _tokens(_text(_read(cand_files["memory.jsonl"]))) if "memory.jsonl" in cand_files else 0
    if (prompt_tokens > spec.get("prompt_tokens", float("inf"))
            or any(count > spec.get("skill_tokens", float("inf")) for count in skill_tokens)
            or memory_lines > spec.get("memory_lines", float("inf"))
            or prompt_tokens + sum(skill_tokens) + memory_tokens > spec.get("context_tokens", float("inf"))):
        codes.add("SIZE_LIMIT")

    # Nội dung: chỉ tính phát hiện mới so với v0 (không phạt chữ có sẵn trong base).
    val_terms = sorted({_normalize(str(row[key])) for row in val_index.get("tasks", [])
                        for key in ("task_id", "function_name") if row.get(key)})
    for rel in edited:
        if not _in_surface(rel, patterns):
            continue
        new = _content_hits(rel + "\n" + _text(_read(cand_files[rel])), val_terms)
        old = _content_hits(rel + "\n" + _text(_read(base_files[rel])), val_terms) if rel in base_files else Counter()
        for (code, match), count in new.items():
            if count > old.get((code, match), 0):
                codes.add(code)

    reason_codes = [code for code in CODES if code in codes]
    return GuardResult(ok=not reason_codes, reason_codes=reason_codes, changed_files=changed)
