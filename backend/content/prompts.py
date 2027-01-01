"""Nạp template prompt từ ``prompts/`` + nối guardrails §0 đầu MỌI prompt.

Quy ước tích hợp (refs prompts §0): guardrails = system prompt, template từng
bước = user prompt. ``gemini_client.generate`` nhận một chuỗi duy nhất nên
``build_prompt`` nối guardrails (đã điền {{khoi_lop}}/{{mon}}) + template.

Placeholder dạng ``{{ten_bien}}`` (KHÔNG dùng ``str.format`` vì template chứa
JSON schema đầy ngoặc nhọn). Placeholder không được cấp giá trị → raise ngay
(fail-fast, không gửi prompt thủng lên model).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

# prompts/ nằm ở repo root, cạnh backend/
_PROMPTS_DIR = Path(__file__).resolve().parents[2] / "prompts"

_GUARDRAILS_TEMPLATE = "00_guardrails"

_PLACEHOLDER_RE = re.compile(r"\{\{([a-z_][a-z0-9_]*)\}\}")

TEMPLATE_NAMES = (
    "00_guardrails",
    "02_giao_an",
    "04_summarize",
    "05a_slide",
    "05b_quiz",
    "05c_script_video",
    "06_bien_the",
)


class PromptTemplateError(Exception):
    """Template thiếu file hoặc thiếu biến — lỗi lập trình, fail ngay."""


@lru_cache(maxsize=32)
def _load_template(template_name: str) -> str:
    path = _PROMPTS_DIR / f"{template_name}.md"
    if not path.is_file():
        raise PromptTemplateError(
            f"Không tìm thấy template prompt: {path} — kiểm tra thư mục prompts/"
        )
    return path.read_text(encoding="utf-8")


def _fill(template_text: str, variables: dict[str, str], template_name: str) -> str:
    def _sub(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in variables:
            raise PromptTemplateError(
                f"Template '{template_name}' thiếu biến bắt buộc: {{{{{name}}}}}"
            )
        return str(variables[name])

    return _PLACEHOLDER_RE.sub(_sub, template_text)


def build_prompt(template_name: str, **variables: object) -> str:
    """Guardrails §0 (điền khoi_lop/mon) + template bước đã điền biến.

    Args:
        template_name: một trong :data:`TEMPLATE_NAMES` (trừ 00_guardrails).
        **variables: PHẢI có ``khoi_lop`` và ``mon`` (guardrails cần) + các
            biến riêng của template.

    Raises:
        PromptTemplateError: template không tồn tại / thiếu biến.
    """
    if template_name == _GUARDRAILS_TEMPLATE:
        raise PromptTemplateError(
            "00_guardrails không gọi trực tiếp — nó tự động nối đầu mọi prompt"
        )
    str_vars = {k: str(v) for k, v in variables.items()}
    for required in ("khoi_lop", "mon"):
        if required not in str_vars:
            raise PromptTemplateError(
                f"build_prompt('{template_name}') thiếu biến '{required}' (guardrails §0 cần)"
            )

    guardrails = _fill(_load_template(_GUARDRAILS_TEMPLATE), str_vars, _GUARDRAILS_TEMPLATE)
    body = _fill(_load_template(template_name), str_vars, template_name)
    return f"{guardrails}\n\n{body}"


def build_reask_prompt(raw_text: str) -> str:
    """Prompt tầng 5 — 'chỉ trả JSON' cho response hỏng (refs parse tầng 5)."""
    return (
        "Văn bản dưới đây LẼ RA phải là một object JSON hợp lệ nhưng bị hỏng định dạng.\n"
        "Hãy trả về DUY NHẤT object JSON hợp lệ trích từ nội dung đó, giữ nguyên dữ liệu, "
        "không thêm lời dẫn, không markdown fence, không thêm ký tự nào ngoài JSON.\n\n"
        f"---\n{raw_text}"
    )
