"""Server-side diagnostic question banks for STEM and Code tracks.

Answer keys are defined here and never sent to the client — the grader
reads this module directly when scoring a diagnostic submission.

Question format:
    {
        "id":      str,          # unique within the bank
        "prompt":  str,          # question text (Vietnamese)
        "type":    "mcq" | "short_answer",
        "options": list[str],    # MCQ only, omit for short_answer
        "correct": str,          # answer key — server-side only
    }
"""
from __future__ import annotations

# ------------------------------------------------------------------
# STEM Track — green science / recycling / environmental curriculum
# ------------------------------------------------------------------
STEM_QUESTIONS: list[dict] = [
    {
        "id": "stem_q1",
        "prompt": "Nhựa PET thường mang ký hiệu tái chế số mấy?",
        "type": "mcq",
        "options": ["1", "2", "3", "5"],
        "correct": "1",
    },
    {
        "id": "stem_q2",
        "prompt": "Đơn vị đo lường ô nhiễm không khí phổ biến nhất là gì?",
        "type": "mcq",
        "options": ["PPM", "PSI", "RPM", "kPa"],
        "correct": "PPM",
    },
    {
        "id": "stem_q3",
        "prompt": "Quá trình nào biến đổi chất hữu cơ thành phân bón tự nhiên?",
        "type": "mcq",
        "options": ["Ủ phân (composting)", "Chôn lấp", "Đốt rác", "Hóa lỏng"],
        "correct": "Ủ phân (composting)",
    },
    {
        "id": "stem_q4",
        "prompt": "Kể tên một loại năng lượng tái tạo phổ biến.",
        "type": "short_answer",
        "correct": "năng lượng mặt trời",
    },
    {
        "id": "stem_q5",
        "prompt": "Ký hiệu hóa học của khí CO₂ được gọi là gì?",
        "type": "mcq",
        "options": [
            "Carbon dioxide",
            "Carbon monoxide",
            "Calcium oxide",
            "Chlorine dioxide",
        ],
        "correct": "Carbon dioxide",
    },
    {
        "id": "stem_q6",
        "prompt": "Loại rác nào KHÔNG nên trộn vào thùng tái chế nhựa?",
        "type": "mcq",
        "options": ["Pin cũ", "Chai nhựa sạch", "Hộp nhựa sạch", "Túi nhựa"],
        "correct": "Pin cũ",
    },
    {
        "id": "stem_q7",
        "prompt": "Hiệu ứng nhà kính chủ yếu do khí nào gây ra?",
        "type": "mcq",
        "options": ["CO₂", "O₂", "N₂", "Ar"],
        "correct": "CO₂",
    },
    {
        "id": "stem_q8",
        "prompt": "Phân loại rác tại nguồn giúp ích gì cho môi trường?",
        "type": "short_answer",
        "correct": "giảm ô nhiễm và tăng hiệu quả tái chế",
    },
]

# ------------------------------------------------------------------
# Code Track — Python / programming fundamentals
# ------------------------------------------------------------------
CODE_QUESTIONS: list[dict] = [
    {
        "id": "code_q1",
        "prompt": "Hàm nào dùng để in ra màn hình trong Python?",
        "type": "mcq",
        "options": ["print()", "echo()", "console.log()", "write()"],
        "correct": "print()",
    },
    {
        "id": "code_q2",
        "prompt": "Kiểu dữ liệu nào lưu chuỗi văn bản trong Python?",
        "type": "mcq",
        "options": ["str", "int", "bool", "list"],
        "correct": "str",
    },
    {
        "id": "code_q3",
        "prompt": "Câu lệnh nào dùng để lặp qua từng phần tử của danh sách?",
        "type": "mcq",
        "options": ["for", "while", "if", "switch"],
        "correct": "for",
    },
    {
        "id": "code_q4",
        "prompt": "Từ khóa nào dùng để định nghĩa một hàm trong Python?",
        "type": "mcq",
        "options": ["def", "func", "function", "lambda"],
        "correct": "def",
    },
    {
        "id": "code_q5",
        "prompt": "Kết quả của biểu thức Python: 3 ** 2 là bao nhiêu?",
        "type": "mcq",
        "options": ["9", "6", "8", "12"],
        "correct": "9",
    },
    {
        "id": "code_q6",
        "prompt": "Cấu trúc dữ liệu nào lưu trữ các cặp key-value trong Python?",
        "type": "mcq",
        "options": ["dict", "list", "tuple", "set"],
        "correct": "dict",
    },
    {
        "id": "code_q7",
        "prompt": "Viết một cách ngắn gọn về vòng lặp for trong Python.",
        "type": "short_answer",
        "correct": "for dùng để lặp qua các phần tử của một iterable",
    },
    {
        "id": "code_q8",
        "prompt": "Câu lệnh Python nào dùng để kiểm tra điều kiện và phân nhánh?",
        "type": "mcq",
        "options": ["if/else", "for/else", "while/else", "try/except"],
        "correct": "if/else",
    },
]

# Convenience lookup by track name
_BANKS: dict[str, list[dict]] = {
    "stem": STEM_QUESTIONS,
    "code": CODE_QUESTIONS,
}


def get_questions(track: str) -> list[dict]:
    """Return the question list for a given track.

    Args:
        track: "stem" or "code" (case-insensitive).

    Raises:
        ValueError: if the track is not recognised.
    """
    key = track.strip().lower()
    if key not in _BANKS:
        raise ValueError(f"Unknown track '{track}'. Supported: {list(_BANKS)}")
    return _BANKS[key]


def get_client_questions(track: str) -> list[dict]:
    """Return question list safe for the client — correct answer stripped."""
    return [
        {k: v for k, v in q.items() if k != "correct"}
        for q in get_questions(track)
    ]
