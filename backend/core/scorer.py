"""
Result aggregation and quality scoring.

Merges static and LLM issues, removes near-duplicates,
and computes a 0–100 quality score.
"""
from __future__ import annotations

from backend.models.schemas import Issue, Severity

# Severity weights used in score penalty calculation
_SEVERITY_PENALTY: dict[str, int] = {
    Severity.critical: 20,
    Severity.high: 10,
    Severity.medium: 5,
    Severity.low: 2,
    Severity.info: 0,
}

# Maximum total penalty before score hits 0
_MAX_PENALTY = 100


def compute_score(issues: list[Issue]) -> int:
    """
    Compute a 0–100 quality score from detected issues.

    Each issue subtracts a severity-weighted penalty from 100.
    Score is clamped to [0, 100].

    Args:
        issues: Combined list of static + LLM issues.

    Returns:
        Integer score between 0 and 100.
    """
    penalty = sum(_SEVERITY_PENALTY.get(issue.severity, 0) for issue in issues)
    score = max(0, 100 - penalty)
    return score


def _issues_are_duplicate(a: Issue, b: Issue) -> bool:
    """
    Heuristic to detect near-duplicate issues from static + LLM.

    Two issues are considered duplicates if they share the same line
    and their messages overlap significantly.
    """
    if a.line is None or b.line is None:
        return False
    if a.line != b.line:
        return False
    # Word overlap check
    words_a = set(a.message.lower().split())
    words_b = set(b.message.lower().split())
    if not words_a or not words_b:
        return False
    overlap = len(words_a & words_b) / min(len(words_a), len(words_b))
    return overlap > 0.6


def merge_issues(static_issues: list[Issue], llm_issues: list[Issue]) -> list[Issue]:
    """
    Merge static and LLM issues, removing near-duplicates.

    Static analysis issues take precedence; LLM-only issues that do not
    significantly overlap with a static issue are appended.

    Args:
        static_issues: Issues from AST analysis.
        llm_issues: Issues from Gemini LLM.

    Returns:
        Deduplicated merged list sorted by severity then line number.
    """
    merged: list[Issue] = list(static_issues)

    for llm_issue in llm_issues:
        is_dup = any(_issues_are_duplicate(llm_issue, existing) for existing in merged)
        if not is_dup:
            merged.append(llm_issue)

    # Sort: critical first, then by line number
    severity_order = {
        Severity.critical: 0,
        Severity.high: 1,
        Severity.medium: 2,
        Severity.low: 3,
        Severity.info: 4,
    }
    merged.sort(key=lambda i: (severity_order.get(i.severity, 99), i.line or 9999))
    return merged
