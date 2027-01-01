"""5 tầng parse JSON response Gemini + validator sau parse (SPEC P1, refs §1).

Thuật toán 5 tầng (specs/refs/prompts-guardrails.md §1 + spec P1):

    1. ``json.loads`` trực tiếp (chỉ nhận object/array).
    2. Bóc fence ``` ```json … ``` ``` rồi parse.
    3. Cắt từ ``{`` đầu tiên đến ``}`` cuối cùng; mở rộng: mảng trần ``[...]``
       → bọc ``{wrap_list_key: …}``; 2 JSON nối ``}{`` → tách object đầu.
    4. Sửa lỗi phổ biến: dấu phẩy thừa, smart quotes, nháy đơn → nháy kép,
       xuống dòng thô/ký tự điều khiển trong chuỗi, LaTeX ``\\(`` không escape.
    5. Gọi lại Gemini "chỉ trả JSON" (callable ``reask`` — caller cung cấp);
       vẫn hỏng → raise :class:`ParseError` mang văn bản thô (creator sửa tay
       hoặc bấm "Tạo lại" — KHÔNG bao giờ đẩy nội dung hỏng vào Bank).

Validator sau parse (refs §1 — 6 quy tắc): đủ trường bắt buộc, ``origin ==
"ai_draft"``, concept_tag thuộc whitelist (tag lạ → ``khac`` + cảnh báo),
không HTML thô (chống stored XSS), dedupe keyword, cắt slide > 4 gạch,
``dap_an_dung`` chữ A–D → index 0–3, script quá 280 từ → :class:`ScriptTooLong`.
Validator trả về ``(data_mới, warnings)`` — không mutate input.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional

# Tag dự phòng khi model bịa tag ngoài whitelist (refs §3).
FALLBACK_TAG = "khac"

# Script video ≤ 2 phút ≈ 140 từ/phút → 280 từ (refs §6).
MAX_SCRIPT_WORDS = 280

_MAX_SLIDE_BULLETS = 4

ReaskFn = Callable[[str], Awaitable[Optional[str]]]


class ParseError(Exception):
    """Qua đủ 5 tầng vẫn không ra JSON — giữ ``raw_text`` để hiển thị cho creator."""

    def __init__(self, message: str, raw_text: str) -> None:
        super().__init__(message)
        self.raw_text = raw_text


class ContentValidationError(Exception):
    """JSON parse được nhưng sai hợp đồng nội dung (thiếu trường, sai origin…)."""


class ScriptTooLong(ContentValidationError):
    """Script video vượt ngân sách từ — pipeline gọi lại với chỉ thị 'rút còn N từ'."""

    def __init__(self, word_count: int, max_words: int = MAX_SCRIPT_WORDS) -> None:
        super().__init__(
            f"Script {word_count} từ — vượt giới hạn {max_words} từ (≈ 2 phút đọc)"
        )
        self.word_count = word_count
        self.max_words = max_words


@dataclass(frozen=True)
class ParsedJSON:
    """Kết quả parse: dữ liệu + tầng đã bắt được (1..5, phục vụ log/D2)."""

    data: Any
    layer: int


# ─────────────────────────────────────────────────────────────────────────────
# 5 tầng parse
# ─────────────────────────────────────────────────────────────────────────────

_FENCE_RE = re.compile(r"```(?:json)?\s*([\s\S]*?)```", re.IGNORECASE)

# Escape hợp lệ trong JSON: " \ / b f n r t u — backslash trước ký tự khác là LaTeX/lỗi.
_BAD_BACKSLASH_RE = re.compile(r'\\(?!["\\/bfnrtu])')

_TRAILING_COMMA_RE = re.compile(r",\s*([}\]])")

_SMART_QUOTES = {
    "“": '"', "”": '"', "„": '"', "«": '"', "»": '"',
    "‘": "'", "’": "'",
}


def _accept(obj: Any, wrap_list_key: Optional[str], allow_wrap: bool) -> Optional[Any]:
    """Chỉ nhận object/array. Mảng trần chỉ được bọc từ tầng 3 (refs §1)."""
    if isinstance(obj, dict):
        return obj
    if isinstance(obj, list):
        if wrap_list_key is None:
            return obj
        if allow_wrap:
            return {wrap_list_key: obj}
        return None  # có wrap_list_key nhưng chưa tới tầng được phép bọc
    return None  # scalar không phải response hợp lệ


def _try_loads(candidate: str, wrap_list_key: Optional[str], allow_wrap: bool) -> Optional[Any]:
    try:
        return _accept(json.loads(candidate), wrap_list_key, allow_wrap)
    except (json.JSONDecodeError, ValueError):
        return None


def _fix_smart_quotes(text: str) -> str:
    for bad, good in _SMART_QUOTES.items():
        text = text.replace(bad, good)
    return text


def _escape_control_chars_in_strings(text: str) -> str:
    """Escape xuống dòng thô/ký tự điều khiển NẰM TRONG chuỗi JSON."""
    out: list[str] = []
    in_string = False
    escaped = False
    for ch in text:
        if in_string:
            if escaped:
                out.append(ch)
                escaped = False
                continue
            if ch == "\\":
                out.append(ch)
                escaped = True
                continue
            if ch == '"':
                in_string = False
                out.append(ch)
                continue
            if ch == "\n":
                out.append("\\n")
                continue
            if ch == "\t":
                out.append("\\t")
                continue
            if ord(ch) < 0x20:  # \r và ký tự điều khiển khác — bỏ
                continue
            out.append(ch)
        else:
            if ch == '"':
                in_string = True
            out.append(ch)
    return "".join(out)


def _layer4_attempts(candidate: str) -> list[str]:
    """Các phiên bản đã 'sửa lỗi phổ biến' của một candidate, theo thứ tự thử."""
    base = _fix_smart_quotes(candidate)
    fixed = _TRAILING_COMMA_RE.sub(r"\1", _escape_control_chars_in_strings(base))
    attempts = [fixed]
    # LaTeX \( \dots không escape → nhân đôi backslash (biến thể ⑤b)
    attempts.append(_BAD_BACKSLASH_RE.sub(r"\\\\", fixed))
    # Nháy đơn → nháy kép (model trả JSON kiểu Python)
    single_swapped = base.replace("'", '"')
    attempts.append(
        _TRAILING_COMMA_RE.sub(r"\1", _escape_control_chars_in_strings(single_swapped))
    )
    return attempts


def _layer3_candidates(text: str) -> list[str]:
    """Các khối JSON tiềm năng cắt từ văn bản lẫn chữ — khối NGOÀI CÙNG trước."""
    brace_slice: Optional[str] = None
    bracket_slice: Optional[str] = None
    first_brace = text.find("{")
    last_brace = text.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        brace_slice = text[first_brace : last_brace + 1]
    first_bracket = text.find("[")
    last_bracket = text.rfind("]")
    if first_bracket != -1 and last_bracket > first_bracket:
        bracket_slice = text[first_bracket : last_bracket + 1]

    # Mảng trần bao ngoài object (`[{...}]`) → thử mảng trước để còn bọc wrap_list_key.
    if brace_slice is not None and bracket_slice is not None and first_bracket < first_brace:
        return [bracket_slice, brace_slice]
    return [c for c in (brace_slice, bracket_slice) if c is not None]


def _parse_layers_1_to_4(text: str, wrap_list_key: Optional[str]) -> Optional[ParsedJSON]:
    # Tầng 1 — parse trực tiếp
    data = _try_loads(text, wrap_list_key, allow_wrap=False)
    if data is not None:
        return ParsedJSON(data, 1)

    # Tầng 2 — bóc fence markdown
    fence_contents = [m.strip() for m in _FENCE_RE.findall(text) if m.strip()]
    for content in fence_contents:
        data = _try_loads(content, wrap_list_key, allow_wrap=False)
        if data is not None:
            return ParsedJSON(data, 2)

    # Tầng 3 — cắt khối JSON khỏi văn bản (+ mảng trần bọc key, }{ tách object đầu)
    layer3_candidates = _layer3_candidates(text)
    for candidate in layer3_candidates:
        data = _try_loads(candidate, wrap_list_key, allow_wrap=True)
        if data is not None:
            return ParsedJSON(data, 3)
    # 2 JSON nối nhau `}{` → raw_decode lấy object đầu tiên
    first_brace = text.find("{")
    if first_brace != -1:
        try:
            obj, _ = json.JSONDecoder().raw_decode(text[first_brace:])
            data = _accept(obj, wrap_list_key, allow_wrap=True)
            if data is not None:
                return ParsedJSON(data, 3)
        except (json.JSONDecodeError, ValueError):
            pass

    # Tầng 4 — sửa lỗi phổ biến trên mọi candidate (fence → khối cắt → toàn văn)
    for candidate in [*fence_contents, *layer3_candidates, text]:
        for attempt in _layer4_attempts(candidate):
            data = _try_loads(attempt, wrap_list_key, allow_wrap=True)
            if data is not None:
                return ParsedJSON(data, 4)

    return None


async def parse_json_5_layers(
    text: str,
    *,
    reask: Optional[ReaskFn] = None,
    wrap_list_key: Optional[str] = None,
) -> ParsedJSON:
    """Parse response Gemini qua 5 tầng dự phòng.

    Args:
        text: response thô từ model.
        reask: coroutine tầng 5 — nhận văn bản hỏng, gọi lại Gemini
            "chỉ trả JSON", trả về response mới (hoặc None khi bó tay).
        wrap_list_key: template trả mảng trần thì bọc ``{key: [...]}`` ở tầng 3
            (ví dụ ``"slides"`` cho template ⑤a).

    Raises:
        ParseError: qua đủ 5 tầng vẫn hỏng — mang ``raw_text`` nguyên vẹn.
    """
    if not isinstance(text, str) or not text.strip():
        raise ParseError("Response rỗng — không có gì để parse", raw_text=text or "")

    result = _parse_layers_1_to_4(text, wrap_list_key)
    if result is not None:
        return result

    # Tầng 5 — gọi lại Gemini "chỉ trả JSON"
    if reask is not None:
        retry_text = await reask(text)
        if retry_text:
            retry_result = _parse_layers_1_to_4(retry_text, wrap_list_key)
            if retry_result is not None:
                return ParsedJSON(retry_result.data, 5)

    raise ParseError(
        "Không parse được JSON sau 5 tầng — hiển thị văn bản thô cho creator",
        raw_text=text,
    )


# ─────────────────────────────────────────────────────────────────────────────
# Validator sau parse (refs §1 — 6 quy tắc)
# ─────────────────────────────────────────────────────────────────────────────

# HTML thô: mở tag `<tên...>` — "a < b" (có khoảng trắng sau <) không khớp.
_HTML_TAG_RE = re.compile(r"<\s{0,2}/?[a-zA-Z][a-zA-Z0-9]*(\s[^>]*)?>")

_LETTER_TO_INDEX = {"a": 0, "b": 1, "c": 2, "d": 3}


def _check_no_raw_html(value: Any, path: str = "$") -> None:
    """Chống stored XSS — raise khi bất kỳ chuỗi nào chứa tag HTML thô."""
    if isinstance(value, str):
        if _HTML_TAG_RE.search(value):
            raise ContentValidationError(
                f"Phát hiện HTML thô trong output AI tại {path} — từ chối (chống XSS)"
            )
        return
    if isinstance(value, dict):
        for key, child in value.items():
            _check_no_raw_html(child, f"{path}.{key}")
        return
    if isinstance(value, list):
        for i, child in enumerate(value):
            _check_no_raw_html(child, f"{path}[{i}]")


def _require_ai_draft(data: dict) -> None:
    if data.get("origin") != "ai_draft":
        raise ContentValidationError(
            'Output AI phải có "origin": "ai_draft" (guardrails §0 quy tắc 6)'
        )


def _require_fields(data: dict, fields: list[str], ctx: str) -> None:
    missing = [f for f in fields if f not in data or data[f] in (None, "", [])]
    if missing:
        raise ContentValidationError(
            f"Output {ctx} thiếu trường bắt buộc: {', '.join(missing)}"
        )


def _normalize_tag(tag: Any, whitelist: list[str], warnings: list[str], ctx: str) -> str:
    if isinstance(tag, str) and tag in whitelist:
        return tag
    warnings.append(
        f"{ctx}: concept_tag '{tag}' không thuộc whitelist — đưa về '{FALLBACK_TAG}', "
        "creator kiểm tra lại"
    )
    return FALLBACK_TAG


def normalize_dap_an(value: Any) -> int:
    """Chuẩn hoá ``dap_an_dung`` về index 0–3 (chữ "A"–"D" → 0–3, refs §5b)."""
    if isinstance(value, bool):
        raise ContentValidationError(f"dap_an_dung không hợp lệ: {value!r}")
    if isinstance(value, int):
        if 0 <= value <= 3:
            return value
        raise ContentValidationError(f"dap_an_dung ngoài khoảng 0–3: {value}")
    if isinstance(value, str):
        cleaned = value.strip().rstrip(".)").strip().lower()
        if cleaned in _LETTER_TO_INDEX:
            return _LETTER_TO_INDEX[cleaned]
        if cleaned.isdigit():
            return normalize_dap_an(int(cleaned))
    raise ContentValidationError(f"dap_an_dung không hợp lệ: {value!r}")


def validate_giao_an(data: dict) -> tuple[dict, list[str]]:
    """② — khung 5512/2345: cần ten_bai, muc_tieu, tien_trinh ≥ 1 hoạt động."""
    warnings: list[str] = []
    _require_ai_draft(data)
    _require_fields(data, ["ten_bai", "muc_tieu", "tien_trinh"], "giáo án (②)")
    _check_no_raw_html(data)
    tien_trinh = data["tien_trinh"]
    if not isinstance(tien_trinh, list) or not tien_trinh:
        raise ContentValidationError("Giáo án (②): tien_trinh phải là mảng ≥ 1 hoạt động")
    if len(tien_trinh) < 4:
        warnings.append(
            "Giáo án chỉ có "
            f"{len(tien_trinh)} hoạt động (< 4) — kiểm tra thiếu hoạt động Vận dụng"
        )
    return dict(data), warnings


def validate_summarize(data: dict, whitelist: list[str]) -> tuple[dict, list[str]]:
    """④ — dàn ý + keywords; whitelist concept_tag + dedupe keyword trùng."""
    warnings: list[str] = []
    _require_ai_draft(data)
    _require_fields(data, ["dan_y", "keywords"], "summarize (④)")
    _check_no_raw_html(data)

    seen: set[str] = set()
    keywords: list[dict] = []
    for kw in data["keywords"]:
        tu_khoa = str(kw.get("tu_khoa", "")).strip()
        if not tu_khoa:
            warnings.append("④: keyword thiếu tu_khoa — bỏ qua")
            continue
        key = tu_khoa.casefold()
        if key in seen:
            continue  # dedupe không cần gọi lại (refs §1.2)
        seen.add(key)
        tag = kw.get("concept_tag")
        normalized = _normalize_tag(tag, whitelist, warnings, f"keyword '{tu_khoa}'")
        new_kw = {**kw, "concept_tag": normalized}
        if normalized == FALLBACK_TAG and not new_kw.get("tag_de_xuat"):
            new_kw["tag_de_xuat"] = tag if isinstance(tag, str) else None
        keywords.append(new_kw)
    if not keywords:
        raise ContentValidationError("Summarize (④): không còn keyword hợp lệ nào")
    return {**data, "keywords": keywords}, warnings


def validate_slides(data: dict, whitelist: list[str]) -> tuple[dict, list[str]]:
    """⑤a — slide vượt 4 gạch → cắt + đánh dấu ``bi_cat`` cho biên tập viên."""
    warnings: list[str] = []
    _require_ai_draft(data)
    _require_fields(data, ["slides"], "slide (⑤a)")
    _check_no_raw_html(data)

    slides: list[dict] = []
    for slide in data["slides"]:
        bullets = slide.get("gach_dau_dong") or []
        new_slide = {
            **slide,
            "concept_tag": _normalize_tag(
                slide.get("concept_tag"), [*whitelist, FALLBACK_TAG], warnings,
                f"slide {slide.get('so_thu_tu')}"
            ) if slide.get("concept_tag") else slide.get("concept_tag"),
        }
        if len(bullets) > _MAX_SLIDE_BULLETS:
            new_slide["gach_dau_dong"] = list(bullets[:_MAX_SLIDE_BULLETS])
            new_slide["bi_cat"] = True
            warnings.append(
                f"Slide {slide.get('so_thu_tu')} có {len(bullets)} gạch đầu dòng — "
                f"đã cắt còn {_MAX_SLIDE_BULLETS}, biên tập viên xem lại"
            )
        slides.append(new_slide)
    return {**data, "slides": slides}, warnings


def validate_quiz(
    data: dict,
    whitelist: list[str],
    *,
    expected_quiz_count: Optional[int] = None,
) -> tuple[dict, list[str]]:
    """⑤b — chuẩn hoá dap_an_dung, whitelist tag, kiểm số câu, chống HTML thô."""
    warnings: list[str] = []
    _require_ai_draft(data)
    _require_fields(data, ["quiz"], "quiz (⑤b)")
    _check_no_raw_html(data)

    quiz_in = data["quiz"]
    if not isinstance(quiz_in, list) or not quiz_in:
        raise ContentValidationError("Quiz (⑤b): mảng quiz rỗng")
    if expected_quiz_count is not None and len(quiz_in) != expected_quiz_count:
        raise ContentValidationError(
            f"Quiz (⑤b): yêu cầu {expected_quiz_count} câu nhưng model trả {len(quiz_in)} câu"
        )

    quiz: list[dict] = []
    for i, q in enumerate(quiz_in):
        _require_fields(q, ["cau_hoi", "lua_chon"], f"quiz câu {i + 1}")
        if "dap_an_dung" not in q:
            raise ContentValidationError(f"Quiz câu {i + 1} thiếu dap_an_dung")
        if not q.get("distractor_tags"):
            warnings.append(f"Quiz câu {i + 1} thiếu distractor_tags — hồ sơ misconception trống")
        quiz.append(
            {
                **q,
                "dap_an_dung": normalize_dap_an(q["dap_an_dung"]),
                "concept_tag": _normalize_tag(
                    q.get("concept_tag"), whitelist, warnings, f"quiz câu {i + 1}"
                ),
            }
        )

    out = {**data, "quiz": quiz}

    phieu = data.get("phieu_bai_tap")
    if isinstance(phieu, dict):
        trac_nghiem = [
            {**q, "dap_an_dung": normalize_dap_an(q["dap_an_dung"])}
            for q in phieu.get("trac_nghiem", [])
            if "dap_an_dung" in q
        ]
        out["phieu_bai_tap"] = {**phieu, "trac_nghiem": trac_nghiem}
    return out, warnings


def validate_script(data: dict, *, max_words: int = MAX_SCRIPT_WORDS) -> tuple[dict, list[str]]:
    """⑤c — đếm từ ≈140 từ/phút; quá 280 từ raise ScriptTooLong để gọi lại."""
    warnings: list[str] = []
    _require_ai_draft(data)
    _require_fields(data, ["phan_doan"], "script video (⑤c)")
    _check_no_raw_html(data)

    total_words = 0
    for seg in data["phan_doan"]:
        loi_doc = str(seg.get("loi_doc", ""))
        total_words += len(loi_doc.split())
        if seg.get("loai") not in ("hook", "y_chinh", "chot"):
            warnings.append(f"⑤c: phân đoạn có loai lạ: {seg.get('loai')!r}")
    if total_words > max_words:
        raise ScriptTooLong(total_words, max_words)
    return dict(data), warnings


def validate_bien_the(
    data: dict, whitelist: Optional[list[str]] = None
) -> tuple[dict, list[str]]:
    """⑥ — biến thể phải thuộc {cung_co, thu_thach}, đủ de_bai + dap_an."""
    warnings: list[str] = []
    _require_ai_draft(data)
    _require_fields(data, ["bien_the"], "biến thể (⑥)")
    _check_no_raw_html(data)

    bien_the: list[dict] = []
    for i, bt in enumerate(data["bien_the"]):
        difficulty = bt.get("difficulty")
        if difficulty not in ("cung_co", "thu_thach"):
            raise ContentValidationError(
                f"Biến thể #{i + 1}: difficulty {difficulty!r} không hợp lệ "
                "(phải là cung_co | thu_thach)"
            )
        _require_fields(bt, ["de_bai"], f"biến thể #{i + 1}")
        if "dap_an" not in bt:
            raise ContentValidationError(f"Biến thể #{i + 1} thiếu dap_an")
        new_bt = {**bt, "goi_y": list(bt.get("goi_y") or [])}
        if whitelist is not None and bt.get("concept_tag"):
            new_bt["concept_tag"] = _normalize_tag(
                bt["concept_tag"], whitelist, warnings, f"biến thể #{i + 1}"
            )
        bien_the.append(new_bt)
    return {**data, "bien_the": bien_the}, warnings
