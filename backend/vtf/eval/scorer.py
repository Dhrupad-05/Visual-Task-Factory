"""Type-aware parsing and scoring with strict Answer: extraction."""

import re
from dataclasses import dataclass

from vtf.schemas import Task


@dataclass(frozen=True)
class ScoreResult:
    """Parsed prediction and scoring outcome."""

    correct: bool
    format_failure: bool
    parsed: object | None
    raw_text: str


_ANSWER_PREFIX_RE = re.compile(r"answer:\s*([^\n\r]+)", re.IGNORECASE)


def extract_answer_segment(raw_text: str, *, require_prefix: bool = False) -> str | None:
    """Extract the answer payload after the final ``Answer:`` marker if present."""

    matches = _ANSWER_PREFIX_RE.findall(raw_text)
    if matches:
        return matches[-1].strip()
    if require_prefix:
        return None
    return raw_text


def parse_numeric(raw_text: str, *, require_prefix: bool = False) -> float | None:
    """Parse common numeric answer forms, prioritizing an explicit ``Answer:`` line."""

    segment = extract_answer_segment(raw_text, require_prefix=require_prefix)
    if segment is None:
        return None
    match = re.search(r"[-+]?\$?\d[\d,]*(?:\.\d+)?\s*[kKmMbB]?%?", segment)
    if not match:
        return None
    token = match.group(0).replace(",", "").replace("$", "").strip()
    multiplier = 1.0
    if token[-1:].lower() in {"k", "m", "b"}:
        multiplier = {"k": 1_000.0, "m": 1_000_000.0, "b": 1_000_000_000.0}[token[-1].lower()]
        token = token[:-1].strip()
    token = token.rstrip("%").strip()
    return float(token) * multiplier


def _normalize(raw_text: str, *, require_prefix: bool = False) -> str:
    segment = extract_answer_segment(raw_text, require_prefix=require_prefix)
    if segment is None:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", segment.lower()).strip()


def _parse_yes_no(raw_text: str, *, require_prefix: bool = False) -> bool | None:
    normalized = _normalize(raw_text, require_prefix=require_prefix)
    if normalized.startswith("yes") or normalized == "true":
        return True
    if normalized.startswith("no") or normalized == "false":
        return False
    return None


def score_task(task: Task, raw_text: str, *, require_answer_prefix: bool = False) -> ScoreResult:
    """Score one raw answer according to its declared answer type."""

    if task.answer_type == "numeric":
        parsed = parse_numeric(raw_text, require_prefix=require_answer_prefix)
        if parsed is None:
            return ScoreResult(False, True, None, raw_text)
        truth = float(task.reference_answer)
        correct = abs(parsed - truth) <= (task.tolerance or 0.0)
        return ScoreResult(correct, False, parsed, raw_text)
    if task.answer_type == "yes_no":
        parsed = _parse_yes_no(raw_text, require_prefix=require_answer_prefix)
        return ScoreResult(
            parsed is not None and parsed == task.reference_answer,
            parsed is None,
            parsed,
            raw_text,
        )
    if task.answer_type == "choice":
        parsed = _normalize(raw_text, require_prefix=require_answer_prefix)
        if not parsed:
            return ScoreResult(False, True, None, raw_text)
        return ScoreResult(
            parsed == _normalize(str(task.reference_answer)),
            False,
            parsed,
            raw_text,
        )
    if task.answer_type == "set":
        segment = extract_answer_segment(raw_text, require_prefix=require_answer_prefix)
        if segment is None:
            return ScoreResult(False, True, None, raw_text)
        parsed = {_normalize(item) for item in segment.split(",") if item.strip()}
        truth = {_normalize(str(item)) for item in task.reference_answer}
        return ScoreResult(bool(parsed) and parsed == truth, not bool(parsed), parsed, raw_text)
    segment = extract_answer_segment(raw_text, require_prefix=require_answer_prefix)
    if segment is None:
        return ScoreResult(False, True, None, raw_text)
    parsed_text = segment.strip()
    return ScoreResult(
        bool(parsed_text) and parsed_text == str(task.reference_answer),
        not bool(parsed_text),
        parsed_text,
        raw_text,
    )
