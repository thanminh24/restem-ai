"""Knowledge base for the Code curriculum track.

Loads the pre-crawled Python topic corpus from corpus/python_topics.json and
provides keyword-based lookup to retrieve grounding snippets for prompt
construction.  No network access at runtime — all data is read from the local
corpus file.

Lookup strategy:
  1. Exact slug match.
  2. Exact title match (case-insensitive).
  3. Scored keyword overlap — each topic keyword that appears in the query adds
     1 point; topic keywords that appear as substrings of query words add 0.5
     points.  Top-N results returned sorted by score descending.

The returned GroundingSnippet aggregates summary + key_points into a compact
text block suitable for injection into a Gemini prompt.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# Corpus file is co-located with this module's package directory
_CORPUS_PATH = Path(__file__).parent / "corpus" / "python_topics.json"

# Python topic difficulty ordering — handed to Phase 6 for tier-display
PYTHON_TOPIC_SEQUENCE: list[dict] = [
    # easy tier (beginner fundamentals)
    {"slug": "python-intro",        "title": "Python Introduction",     "difficulty": "easy",   "order": 1},
    {"slug": "python-syntax",       "title": "Python Syntax",           "difficulty": "easy",   "order": 2},
    {"slug": "python-variables",    "title": "Python Variables",        "difficulty": "easy",   "order": 3},
    {"slug": "python-data-types",   "title": "Python Data Types",       "difficulty": "easy",   "order": 4},
    {"slug": "python-numbers",      "title": "Python Numbers",          "difficulty": "easy",   "order": 5},
    {"slug": "python-strings",      "title": "Python Strings",          "difficulty": "easy",   "order": 6},
    {"slug": "python-booleans",     "title": "Python Booleans",         "difficulty": "easy",   "order": 7},
    {"slug": "python-operators",    "title": "Python Operators",        "difficulty": "easy",   "order": 8},
    {"slug": "python-if-else",      "title": "Python If...Else",        "difficulty": "easy",   "order": 9},
    # medium tier (control flow + core data structures)
    {"slug": "python-while-loops",  "title": "Python While Loops",      "difficulty": "medium", "order": 10},
    {"slug": "python-for-loops",    "title": "Python For Loops",        "difficulty": "medium", "order": 11},
    {"slug": "python-lists",        "title": "Python Lists",            "difficulty": "medium", "order": 12},
    {"slug": "python-tuples",       "title": "Python Tuples",           "difficulty": "medium", "order": 13},
    {"slug": "python-dictionaries", "title": "Python Dictionaries",     "difficulty": "medium", "order": 14},
    {"slug": "python-sets",         "title": "Python Sets",             "difficulty": "medium", "order": 15},
    {"slug": "python-functions",    "title": "Python Functions",        "difficulty": "medium", "order": 16},
    # hard tier (advanced concepts)
    {"slug": "python-lambda",       "title": "Python Lambda Functions", "difficulty": "hard",   "order": 17},
    {"slug": "python-classes",      "title": "Python Classes/Objects",  "difficulty": "hard",   "order": 18},
    {"slug": "python-modules",      "title": "Python Modules",          "difficulty": "hard",   "order": 19},
    {"slug": "python-exceptions",   "title": "Python Exceptions",       "difficulty": "hard",   "order": 20},
    {"slug": "python-file-handling","title": "Python File Handling",    "difficulty": "hard",   "order": 21},
    {"slug": "python-list-comprehensions", "title": "List Comprehensions", "difficulty": "hard","order": 22},
    {"slug": "python-scope",        "title": "Python Scope (LEGB)",     "difficulty": "hard",   "order": 23},
    {"slug": "python-iterators",    "title": "Python Iterators",        "difficulty": "hard",   "order": 24},
]

# Difficulty-tier ranges for Phase 6's tier-display
DIFFICULTY_TOPIC_RANGES: dict[str, list[str]] = {
    "easy":   [t["slug"] for t in PYTHON_TOPIC_SEQUENCE if t["difficulty"] == "easy"],
    "medium": [t["slug"] for t in PYTHON_TOPIC_SEQUENCE if t["difficulty"] == "medium"],
    "hard":   [t["slug"] for t in PYTHON_TOPIC_SEQUENCE if t["difficulty"] == "hard"],
}


@dataclass
class GroundingSnippet:
    """Compact reference context to inject into a Gemini prompt."""
    slug: str
    title: str
    url: str
    difficulty: str
    text: str          # summary + key_points concatenated
    code_examples: list[dict] = field(default_factory=list)

    def as_prompt_block(self, max_examples: int = 2) -> str:
        """Format the snippet as a fenced prompt block for Gemini injection."""
        lines = [
            f"### [{self.title}]({self.url}) [{self.difficulty}]",
            "",
            self.text,
        ]
        if self.code_examples:
            lines.append("\nCode examples:")
            for ex in self.code_examples[:max_examples]:
                lines.append(f"  // {ex.get('description', '')}")
                code = ex.get("code", "").replace("\n", "\n  ")
                lines.append(f"  {code}")
        return "\n".join(lines)


@lru_cache(maxsize=1)
def _load_corpus() -> list[dict]:
    """Load and cache the corpus from disk.  Returns [] if file is missing."""
    if not _CORPUS_PATH.exists():
        logger.warning(
            f"Corpus file not found at {_CORPUS_PATH}. "
            "Run crawler.py to build the corpus first."
        )
        return []
    try:
        with open(_CORPUS_PATH, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        topics = data.get("topics", [])
        logger.info(f"Corpus loaded: {len(topics)} Python topics from {_CORPUS_PATH}")
        return topics
    except (json.JSONDecodeError, OSError) as exc:
        logger.error(f"Failed to load corpus: {exc}")
        return []


def _topic_to_snippet(topic: dict) -> GroundingSnippet:
    """Convert a raw corpus dict to a GroundingSnippet."""
    key_points = topic.get("key_points", [])
    key_points_text = "\n".join(f"• {kp}" for kp in key_points)
    text = f"{topic.get('summary', '')}\n\nKey points:\n{key_points_text}"
    return GroundingSnippet(
        slug=topic.get("slug", ""),
        title=topic.get("title", ""),
        url=topic.get("url", ""),
        difficulty=topic.get("difficulty", ""),
        text=text,
        code_examples=topic.get("code_examples", []),
    )


def _tokenise(text: str) -> set[str]:
    """Lower-case word tokens from a string, for overlap scoring."""
    return set(re.findall(r"[a-z][a-z0-9_-]*", text.lower()))


def lookup(
    query: str,
    *,
    top_n: int = 3,
    difficulty_filter: Optional[str] = None,
) -> list[GroundingSnippet]:
    """Return up to `top_n` grounding snippets relevant to `query`.

    Args:
        query:            Free-text topic description or title (e.g. "Python functions").
        top_n:            Maximum number of snippets to return.
        difficulty_filter: If set, restrict results to 'easy', 'medium', or 'hard'.

    Returns:
        List of GroundingSnippet, sorted by relevance score descending.
    """
    topics = _load_corpus()
    if not topics:
        return []

    query_lower = query.lower()
    query_tokens = _tokenise(query)

    scored: list[tuple[float, dict]] = []
    for topic in topics:
        # Hard filter by difficulty
        if difficulty_filter and topic.get("difficulty") != difficulty_filter:
            continue

        score = 0.0

        # Exact slug match → highest priority
        if topic.get("slug", "").replace("-", " ") == query_lower.strip():
            score += 10.0

        # Title overlap
        title_lower = topic.get("title", "").lower()
        if query_lower in title_lower or title_lower in query_lower:
            score += 5.0

        # Keyword overlap scoring
        kw_tokens = _tokenise(" ".join(topic.get("keywords", [])))
        # Full-word matches
        score += len(query_tokens & kw_tokens) * 1.0
        # Substring matches (partial)
        for qt in query_tokens:
            for kw in kw_tokens:
                if qt in kw or kw in qt:
                    score += 0.5

        if score > 0:
            scored.append((score, topic))

    # Sort by score descending, then by corpus order for tie-breaking
    scored.sort(key=lambda pair: (-pair[0], pair[1].get("order", 999)))

    return [_topic_to_snippet(t) for _, t in scored[:top_n]]


def lookup_by_slug(slug: str) -> Optional[GroundingSnippet]:
    """Return the snippet for a specific topic slug, or None if not found."""
    for topic in _load_corpus():
        if topic.get("slug") == slug:
            return _topic_to_snippet(topic)
    return None


def get_topics_for_difficulty(difficulty: str) -> list[GroundingSnippet]:
    """Return all corpus topics for a given difficulty tier."""
    return [
        _topic_to_snippet(t)
        for t in _load_corpus()
        if t.get("difficulty") == difficulty
    ]
