"""The user's own words: terms given to the model as a hint, and fixes applied to finished transcripts."""
from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field, field_validator

SETTING = "vocabulary"
MAX_ENTRIES, MAX_ENTRY_LENGTH = 200, 80
# Scripts written without spaces between words, where a "whole word" cannot be found by its edges.
# Hangul is spaced, so Korean fixes use word edges like Latin text.
_UNSPACED = re.compile(r"[\u0e00-\u0eff\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
# Longest first, so 에서 is tried before 에. A remainder that is only these particles still counts as the same word.
_KOREAN_PARTICLES = (
    "에서부터", "에서까지", "으로서", "으로써", "이라고", "이라도", "이든지",
    "에서", "에게", "한테", "부터", "까지", "처럼", "보다", "으로", "로서", "로써",
    "이나", "라도", "든지", "께서", "하고", "이랑", "만큼", "밖에", "조차", "마저",
    "이야", "이여", "은", "는", "이", "가", "을", "를", "의", "에", "께", "로",
    "와", "과", "랑", "도", "만", "뿐", "나", "요", "야", "여",
)
_KOREAN_PARTICLE_TAIL = "(?:" + "|".join(map(re.escape, _KOREAN_PARTICLES)) + ")"


def _tidy(value: str) -> str:
    return " ".join("".join(ch for ch in value if ch.isprintable() or ch.isspace()).split())


class Replacement(BaseModel):
    model_config = {"populate_by_name": True}
    source: str = Field(alias="from", min_length=1, max_length=MAX_ENTRY_LENGTH)
    target: str = Field(alias="to", max_length=MAX_ENTRY_LENGTH)

    @field_validator("source", "target")
    @classmethod
    def tidy(cls, value: str) -> str:
        return _tidy(value)


class Vocabulary(BaseModel):
    terms: list[str] = Field(default_factory=list, max_length=MAX_ENTRIES)
    replacements: list[Replacement] = Field(default_factory=list, max_length=MAX_ENTRIES)

    @field_validator("terms")
    @classmethod
    def tidy_terms(cls, values: list[str]) -> list[str]:
        seen: dict[str, str] = {}
        for term in filter(None, map(_tidy, values)):
            seen.setdefault(term.casefold(), term)  # the first spelling wins
        cleaned = list(seen.values())
        if any(len(term) > MAX_ENTRY_LENGTH for term in cleaned):
            raise ValueError(f"A term can be at most {MAX_ENTRY_LENGTH} characters")
        return cleaned

    @field_validator("replacements")
    @classmethod
    def one_rule_each(cls, values: list[Replacement]) -> list[Replacement]:
        rules = {rule.source.casefold(): rule for rule in values if rule.source and rule.source != rule.target}
        return list(rules.values())

    def stored(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True)


def load(store: Any) -> Vocabulary:
    try:
        return Vocabulary.model_validate(store.get_setting(SETTING) or {})
    except ValueError:
        return Vocabulary()


def hint(vocabulary: Vocabulary, prompt: str | None, limit: int) -> str | None:
    """The request's own hint followed by as many saved terms as fit, in saved order.

    A term that does not fit is skipped, so one long term cannot hide the shorter ones after it.
    """
    text = (prompt or "").strip()
    for term in vocabulary.terms:
        longer = f"{text}, {term}" if text else term
        if len(longer) > limit:
            continue
        text = longer
    return text or None


def _pattern(source: str) -> str:
    escaped = re.escape(source)
    if _UNSPACED.search(source):
        return escaped
    start = r"(?<!\w)" if source[0].isalnum() else ""
    if source[-1].isalnum() and _HANGUL.search(source):
        # Keep 서울시 unchanged, but still rewrite 서울 when a particle is attached: 서울에서 → 부산에서.
        end = rf"(?=(?:{_KOREAN_PARTICLE_TAIL})*(?!\w))"
    else:
        end = r"(?!\w)" if source[-1].isalnum() else ""
    return f"{start}{escaped}{end}"


def apply(vocabulary: Vocabulary, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """Rows with every fix applied in one pass (so fixes never chain), and how many places changed."""
    rules = sorted(vocabulary.replacements, key=lambda rule: -len(rule.source))
    if not rules:
        return rows, 0
    matcher = re.compile("|".join(f"({_pattern(rule.source)})" for rule in rules), re.IGNORECASE)
    changed = 0

    def swap(match: re.Match[str]) -> str:
        nonlocal changed
        target = rules[match.lastindex - 1].target
        changed += target != match.group(0)
        return target

    result = []
    for row in rows:
        text = matcher.sub(swap, row.get("text") or "")
        result.append(row if text == row.get("text") else {**row, "text": " ".join(text.split())})
    return result, changed
