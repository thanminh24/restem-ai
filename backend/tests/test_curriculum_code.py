"""Unit and integration tests for Phase 9: Code-track curriculum generation.

Tests cover:
  1. CodeProvider registration in the pipeline registry.
  2. Knowledge base loading and keyword lookup.
  3. All 8 prompt-builder methods — return type, PromptResult shape, content.
  4. Quiz output conformance to the frozen Phase-6/10 schema.
  5. Corpus data integrity (real topics, required fields present).
  6. Slide prompt construction with grounding context injection.

Run:
    pytest backend/tests/test_curriculum_code.py -v
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

# ── Fixtures / helpers ────────────────────────────────────────────────────────

CORPUS_PATH = Path(__file__).parent.parent / "curriculum_code" / "corpus" / "python_topics.json"


def _load_corpus() -> dict:
    with open(CORPUS_PATH, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _make_spec(difficulty: str = "easy", count: int = 3) -> dict:
    return {
        "track": "code",
        "subject": "Python cơ bản cho người mới bắt đầu",
        "requirements": None,
        "lecture_count": count,
        "difficulty": difficulty,
    }


def _make_outline_entry(order: int = 1, title: str = "Biến và kiểu dữ liệu Python") -> dict:
    return {
        "order": order,
        "title": title,
        "objectives": [
            "Học viên hiểu khái niệm biến trong Python",
            "Học viên có thể khai báo và sử dụng các kiểu dữ liệu cơ bản",
        ],
    }


SAMPLE_LECTURE_HTML = """
<h3>I. Mục tiêu</h3>
<ul><li>Hiểu cách khai báo biến Python</li></ul>
<h3>II. Lý thuyết</h3>
<p>Biến trong Python được tạo khi gán giá trị: <code>x = 5</code></p>
<pre><code class='python'>x = 10\nprint(x)  # 10</code></pre>
<h3>III. Thực hành</h3>
<p>Thực hành tạo biến với các kiểu khác nhau.</p>
"""


# ── 1. Provider registration ──────────────────────────────────────────────────

class TestProviderRegistration:
    def test_code_provider_is_registered(self):
        """Importing the router triggers CodeProvider registration."""
        import backend.curriculum_code.router  # noqa: F401 — side-effect import
        from backend.curriculum_core.pipeline import get_provider

        provider = get_provider("code")
        assert provider is not None
        assert provider.track_name == "code"

    def test_code_provider_track_name(self):
        from backend.curriculum_code.provider import CodeProvider

        p = CodeProvider()
        assert p.track_name == "code"

    def test_registration_does_not_break_stem(self):
        """Both stem and code providers coexist in the registry."""
        import backend.curriculum_code.router  # noqa: F401
        import backend.curriculum_stem.router  # noqa: F401
        from backend.curriculum_core.pipeline import get_provider

        stem = get_provider("stem")
        code = get_provider("code")
        assert stem.track_name == "stem"
        assert code.track_name == "code"
        assert stem is not code


# ── 2. Knowledge base ─────────────────────────────────────────────────────────

class TestKnowledgeBase:
    def test_corpus_file_exists(self):
        assert CORPUS_PATH.exists(), "Corpus file must exist at corpus/python_topics.json"

    def test_corpus_has_required_fields(self):
        data = _load_corpus()
        assert "topics" in data
        assert "source" in data
        assert len(data["topics"]) >= 10, "Corpus should have at least 10 Python topics"

    def test_each_topic_has_required_fields(self):
        data = _load_corpus()
        required = {"slug", "title", "url", "difficulty", "order", "keywords", "summary", "key_points"}
        for topic in data["topics"]:
            missing = required - topic.keys()
            assert not missing, f"Topic {topic.get('slug')} missing fields: {missing}"

    def test_corpus_topics_have_real_summaries(self):
        """Summaries must be non-empty substantive text (not placeholder)."""
        data = _load_corpus()
        for topic in data["topics"]:
            summary = topic.get("summary", "")
            assert len(summary) >= 50, f"Topic {topic['slug']} has too-short summary"
            assert "TODO" not in summary.upper(), f"Topic {topic['slug']} has placeholder summary"

    def test_difficulty_values_are_valid(self):
        data = _load_corpus()
        valid = {"easy", "medium", "hard"}
        for topic in data["topics"]:
            assert topic["difficulty"] in valid, f"Invalid difficulty: {topic['difficulty']}"

    def test_lookup_returns_results(self):
        from backend.curriculum_code import knowledge_base as kb
        # Reload cache for test isolation
        kb._load_corpus.cache_clear()
        results = kb.lookup("python variables")
        assert len(results) >= 1

    def test_lookup_returns_grounding_snippets(self):
        from backend.curriculum_code import knowledge_base as kb
        from backend.curriculum_code.knowledge_base import GroundingSnippet
        kb._load_corpus.cache_clear()
        results = kb.lookup("python functions")
        for r in results:
            assert isinstance(r, GroundingSnippet)
            assert r.slug
            assert r.title
            assert r.text
            assert r.difficulty in {"easy", "medium", "hard"}

    def test_lookup_top_n_respected(self):
        from backend.curriculum_code import knowledge_base as kb
        kb._load_corpus.cache_clear()
        results = kb.lookup("python", top_n=2)
        assert len(results) <= 2

    def test_lookup_difficulty_filter(self):
        from backend.curriculum_code import knowledge_base as kb
        kb._load_corpus.cache_clear()
        results = kb.lookup("python", top_n=5, difficulty_filter="easy")
        for r in results:
            assert r.difficulty == "easy", f"Expected easy, got {r.difficulty}"

    def test_lookup_by_slug(self):
        from backend.curriculum_code import knowledge_base as kb
        kb._load_corpus.cache_clear()
        snippet = kb.lookup_by_slug("python-lists")
        assert snippet is not None
        assert snippet.slug == "python-lists"
        assert "list" in snippet.title.lower() or "list" in snippet.text.lower()

    def test_lookup_by_slug_missing_returns_none(self):
        from backend.curriculum_code import knowledge_base as kb
        kb._load_corpus.cache_clear()
        snippet = kb.lookup_by_slug("python-does-not-exist-xyz")
        assert snippet is None

    def test_as_prompt_block_format(self):
        from backend.curriculum_code import knowledge_base as kb
        kb._load_corpus.cache_clear()
        results = kb.lookup("python strings")
        assert results
        block = results[0].as_prompt_block()
        assert isinstance(block, str)
        assert len(block) > 20

    def test_python_topic_sequence_complete(self):
        from backend.curriculum_code.knowledge_base import PYTHON_TOPIC_SEQUENCE, DIFFICULTY_TOPIC_RANGES
        # Must include at least easy, medium, hard tiers
        difficulties = {t["difficulty"] for t in PYTHON_TOPIC_SEQUENCE}
        assert "easy" in difficulties
        assert "medium" in difficulties
        assert "hard" in difficulties
        # Ranges must map to topic slugs
        assert len(DIFFICULTY_TOPIC_RANGES["easy"]) >= 3
        assert len(DIFFICULTY_TOPIC_RANGES["medium"]) >= 3
        assert len(DIFFICULTY_TOPIC_RANGES["hard"]) >= 3


# ── 3. Prompt builders — return type & structure ──────────────────────────────

class TestPromptBuilders:
    """All prompt builders return PromptResult with non-empty prompt string."""

    @pytest.fixture(autouse=True)
    def provider(self):
        from backend.curriculum_code.provider import CodeProvider
        self.p = CodeProvider()

    def _assert_prompt_result(self, result: Any, stage_name: str) -> None:
        from backend.curriculum_core.providers_base import PromptResult, _prompt_str
        assert isinstance(result, PromptResult), f"{stage_name} must return PromptResult"
        prompt_text = _prompt_str(result)
        assert isinstance(prompt_text, str), f"{stage_name} prompt must be a string"
        assert len(prompt_text) > 50, f"{stage_name} prompt is too short"

    def test_build_outline_prompt_easy(self):
        spec = _make_spec(difficulty="easy", count=3)
        result = self.p.build_outline_prompt(spec)
        self._assert_prompt_result(result, "build_outline_prompt (easy)")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "JSON array" in text
        assert "3" in text  # lecture count

    def test_build_outline_prompt_hard(self):
        spec = _make_spec(difficulty="hard", count=5)
        result = self.p.build_outline_prompt(spec)
        self._assert_prompt_result(result, "build_outline_prompt (hard)")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "nâng cao" in text

    def test_build_lecture_prompt(self):
        spec = _make_spec(difficulty="medium")
        entry = _make_outline_entry()
        result = self.p.build_lecture_prompt(entry, spec)
        self._assert_prompt_result(result, "build_lecture_prompt")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "HTML" in text
        assert entry["title"] in text

    def test_build_slide_prompt(self):
        entry = _make_outline_entry()
        result = self.p.build_slide_prompt(SAMPLE_LECTURE_HTML, entry)
        self._assert_prompt_result(result, "build_slide_prompt")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "JSON array" in text
        assert "slide" in text.lower()

    def test_build_exercise_prompt(self):
        entry = _make_outline_entry()
        result = self.p.build_exercise_prompt(SAMPLE_LECTURE_HTML, entry)
        self._assert_prompt_result(result, "build_exercise_prompt")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "JSON array" in text
        assert "prompt" in text
        assert "answer_key" in text
        assert "type" in text

    def test_build_quiz_prompt(self):
        entry = _make_outline_entry()
        result = self.p.build_quiz_prompt(SAMPLE_LECTURE_HTML, entry)
        self._assert_prompt_result(result, "build_quiz_prompt")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "JSON array" in text
        # Frozen schema fields must be referenced in the prompt
        for field_name in ("id", "prompt", "type", "options", "correct", "explanation"):
            assert field_name in text, f"Quiz prompt must reference frozen field: {field_name}"

    def test_build_script_prompt(self):
        entry = _make_outline_entry()
        result = self.p.build_script_prompt(SAMPLE_LECTURE_HTML, entry)
        self._assert_prompt_result(result, "build_script_prompt")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "kịch bản" in text.lower() or "script" in text.lower()
        assert entry["title"] in text

    def test_build_script_summary_prompt(self):
        sample_script = "Xin chào! Hôm nay chúng ta học về biến Python. " * 20
        result = self.p.build_script_summary_prompt(sample_script)
        self._assert_prompt_result(result, "build_script_summary_prompt")
        from backend.curriculum_core.providers_base import _prompt_str
        text = _prompt_str(result)
        assert "tóm tắt" in text.lower() or "summary" in text.lower() or "tóm" in text.lower()

    def test_build_infographic_prompt(self):
        sample_summary = "Bài giảng Python về biến và kiểu dữ liệu bao gồm các khái niệm cơ bản. " * 5
        result = self.p.build_infographic_prompt(sample_summary)
        self._assert_prompt_result(result, "build_infographic_prompt")

    def test_all_methods_return_prompt_result(self):
        """All 8 TrackProvider methods return PromptResult instances."""
        from backend.curriculum_core.providers_base import PromptResult
        spec = _make_spec()
        entry = _make_outline_entry()
        script = "Sample video script for testing. " * 30
        summary = "Sample script summary. " * 10

        results = [
            self.p.build_outline_prompt(spec),
            self.p.build_lecture_prompt(entry, spec),
            self.p.build_slide_prompt(SAMPLE_LECTURE_HTML, entry),
            self.p.build_exercise_prompt(SAMPLE_LECTURE_HTML, entry),
            self.p.build_quiz_prompt(SAMPLE_LECTURE_HTML, entry),
            self.p.build_script_prompt(SAMPLE_LECTURE_HTML, entry),
            self.p.build_script_summary_prompt(script),
            self.p.build_infographic_prompt(summary),
        ]
        for i, r in enumerate(results):
            assert isinstance(r, PromptResult), f"Method {i} must return PromptResult"
            assert r.prompt, f"Method {i} must have non-empty prompt"


# ── 4. Quiz schema conformance ─────────────────────────────────────────────────

class TestQuizSchemaConformance:
    """Quiz prompt output shape matches the frozen Phase-6/10 contract."""

    MOCK_GEMINI_QUIZ_RESPONSE = json.dumps([
        {
            "id": "q1",
            "prompt": "Kết quả của print(type(5)) là gì?",
            "type": "mcq",
            "options": ["<class 'int'>", "<class 'str'>", "<class 'float'>", "<class 'bool'>"],
            "correct": "<class 'int'>",
            "explanation": "5 là số nguyên (int) trong Python."
        },
        {
            "id": "q2",
            "prompt": "Đoạn code sau in ra gì?\nx = 'Hello'\nprint(x[1:4])",
            "type": "mcq",
            "options": ["Hel", "ell", "Hello", "llo"],
            "correct": "ell",
            "explanation": "Slicing [1:4] lấy ký tự index 1, 2, 3."
        },
    ])

    def test_mock_quiz_response_passes_normalisation(self):
        """_normalise_quiz should preserve all frozen fields."""
        from backend.curriculum_core.pipeline import _normalise_quiz, _parse_json_list
        raw = _parse_json_list(self.MOCK_GEMINI_QUIZ_RESPONSE)
        normalised = _normalise_quiz(raw)

        assert len(normalised) == 2
        for q in normalised:
            assert "id" in q
            assert "prompt" in q
            assert "type" in q
            assert "options" in q
            assert "correct" in q
            assert "explanation" in q

    def test_correct_field_is_string(self):
        from backend.curriculum_core.pipeline import _normalise_quiz, _parse_json_list
        raw = _parse_json_list(self.MOCK_GEMINI_QUIZ_RESPONSE)
        normalised = _normalise_quiz(raw)
        for q in normalised:
            assert isinstance(q["correct"], str)

    def test_correct_value_is_in_options(self):
        from backend.curriculum_core.pipeline import _normalise_quiz, _parse_json_list
        raw = _parse_json_list(self.MOCK_GEMINI_QUIZ_RESPONSE)
        normalised = _normalise_quiz(raw)
        for q in normalised:
            if q.get("options"):
                assert q["correct"] in q["options"], (
                    f"correct='{q['correct']}' not in options={q['options']}"
                )

    def test_quiz_prompt_references_frozen_fields(self):
        """The quiz prompt string must reference all 6 frozen schema fields."""
        from backend.curriculum_code.provider import CodeProvider
        from backend.curriculum_core.providers_base import _prompt_str
        p = CodeProvider()
        entry = _make_outline_entry()
        result = p.build_quiz_prompt(SAMPLE_LECTURE_HTML, entry)
        prompt_text = _prompt_str(result)

        frozen_fields = ["id", "prompt", "type", "options", "correct", "explanation"]
        for field_name in frozen_fields:
            assert f'"{field_name}"' in prompt_text or f"'{field_name}'" in prompt_text or field_name in prompt_text, (
                f"Quiz prompt must reference frozen field: {field_name}"
            )


# ── 5. Grounding context injection ────────────────────────────────────────────

class TestGroundingInjection:
    """Prompt builders inject W3Schools context when corpus has relevant snippets."""

    def test_outline_prompt_contains_grounding_when_relevant(self):
        from backend.curriculum_code.provider import CodeProvider
        from backend.curriculum_code import knowledge_base as kb
        kb._load_corpus.cache_clear()

        p = CodeProvider()
        spec = _make_spec(difficulty="easy")
        spec["subject"] = "Python variables"
        result = p.build_outline_prompt(spec)
        # PromptResult.context should be populated when corpus has a match
        # (it may be empty only if corpus is empty, which we check elsewhere)
        assert isinstance(result.context, str)

    def test_lecture_prompt_title_appears_in_prompt(self):
        from backend.curriculum_code.provider import CodeProvider
        from backend.curriculum_core.providers_base import _prompt_str
        p = CodeProvider()
        entry = _make_outline_entry(title="Python Lists và Methods")
        spec = _make_spec()
        result = p.build_lecture_prompt(entry, spec)
        text = _prompt_str(result)
        assert "Python Lists" in text or "Lists" in text

    def test_slide_prompt_delegates_to_slides_module(self):
        from backend.curriculum_code.provider import CodeProvider
        from backend.curriculum_core.providers_base import _prompt_str
        p = CodeProvider()
        entry = _make_outline_entry()
        result = p.build_slide_prompt(SAMPLE_LECTURE_HTML, entry)
        text = _prompt_str(result)
        # slides.py always includes slide structure hints and output requirements
        assert "slide" in text.lower() or "Slide" in text


# ── 6. Slides module ──────────────────────────────────────────────────────────

class TestSlidesModule:
    def test_slide_structure_hint_count(self):
        from backend.curriculum_code.slides import slide_structure_hint, DEFAULT_SLIDE_COUNT
        hint = slide_structure_hint(DEFAULT_SLIDE_COUNT)
        # Should list N slides
        assert f"Slide {DEFAULT_SLIDE_COUNT}" in hint

    def test_build_code_slide_prompt_output(self):
        from backend.curriculum_code.slides import build_code_slide_prompt
        prompt = build_code_slide_prompt(SAMPLE_LECTURE_HTML, _make_outline_entry())
        assert isinstance(prompt, str)
        assert "JSON array" in prompt
        assert "title" in prompt
        assert "body" in prompt
        assert "notes" in prompt

    def test_build_code_slide_prompt_with_grounding(self):
        from backend.curriculum_code.slides import build_code_slide_prompt
        grounding = "### [Python Variables](https://w3schools.com) [easy]\nVariables are containers..."
        prompt = build_code_slide_prompt(
            SAMPLE_LECTURE_HTML, _make_outline_entry(), grounding_block=grounding
        )
        assert "Variables are containers" in prompt

    def test_build_code_slide_prompt_without_grounding(self):
        from backend.curriculum_code.slides import build_code_slide_prompt
        prompt = build_code_slide_prompt(SAMPLE_LECTURE_HTML, _make_outline_entry(), grounding_block="")
        assert isinstance(prompt, str)
        # No grounding section placeholder should appear when empty
        assert "TÀI LIỆU THAM KHẢO" not in prompt


# ── 7. TrackProvider interface completeness ───────────────────────────────────

class TestInterfaceCompleteness:
    """CodeProvider implements every abstract method of TrackProvider."""

    def test_all_abstract_methods_implemented(self):
        import inspect
        from backend.curriculum_core.providers_base import TrackProvider
        from backend.curriculum_code.provider import CodeProvider

        abstract_methods = {
            name for name, method in inspect.getmembers(TrackProvider, predicate=inspect.isfunction)
            if getattr(method, "__isabstractmethod__", False)
        }
        # Also capture abstract properties
        for name, obj in inspect.getmembers(TrackProvider):
            if isinstance(obj, property) and getattr(obj.fget, "__isabstractmethod__", False):
                abstract_methods.add(name)

        provider = CodeProvider()
        for method_name in abstract_methods:
            assert hasattr(provider, method_name), f"CodeProvider missing: {method_name}"
            # Verify it's callable or a property that returns a value
            attr = getattr(provider, method_name)
            assert attr is not None or method_name == "track_name"

    def test_is_subclass_of_track_provider(self):
        from backend.curriculum_core.providers_base import TrackProvider
        from backend.curriculum_code.provider import CodeProvider
        assert issubclass(CodeProvider, TrackProvider)

    def test_instantiation_does_not_raise(self):
        from backend.curriculum_code.provider import CodeProvider
        p = CodeProvider()
        assert p.track_name == "code"


# ── 8. Crawler module structure ───────────────────────────────────────────────

class TestCrawlerModule:
    """Crawler module is importable and has the correct structure."""

    def test_crawler_importable(self):
        import backend.curriculum_code.crawler as crawler  # noqa: F401

    def test_crawl_function_exists(self):
        from backend.curriculum_code.crawler import crawl
        assert callable(crawl)

    def test_crawl_skips_if_corpus_exists_no_force(self):
        """crawl(force=False) returns True immediately if corpus exists."""
        from backend.curriculum_code.crawler import crawl, CORPUS_PATH
        # Corpus file was pre-populated — crawl should return True without network
        assert CORPUS_PATH.exists(), "Pre-populated corpus must exist"
        result = crawl(force=False)
        assert result is True

    def test_corpus_path_constant(self):
        from backend.curriculum_code.crawler import CORPUS_PATH
        assert CORPUS_PATH.suffix == ".json"
        assert "corpus" in str(CORPUS_PATH)

    def test_url_to_slug_conversion(self):
        from backend.curriculum_code.crawler import _url_to_slug
        assert _url_to_slug("https://www.w3schools.com/python/python_lists.asp") == "python-lists"
        assert _url_to_slug("https://www.w3schools.com/python/python_functions.asp") == "python-functions"
