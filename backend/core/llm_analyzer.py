"""
LLM-based code analyser using Google Gemini.

Sends the source code to Gemini with a structured prompt and parses
the JSON response into Issue objects.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Optional

import google.generativeai as genai

from backend.config import settings
from backend.models.schemas import AnalysisSource, Issue, IssueType, Severity

logger = logging.getLogger(__name__)

# ──────────────────────────────────────────────
# Gemini client setup
# ──────────────────────────────────────────────

_MODEL_NAME = "gemini-2.0-flash"

_SYSTEM_PROMPT = """\
You are an expert Python code reviewer with deep knowledge of software engineering best practices,
PEP 8, SOLID principles, security vulnerabilities, and performance optimisation.

Your task is to review the provided Python code and return a JSON object with EXACTLY this structure:

{
  "issues": [
    {
      "type": "<one of: code_smell|style|performance|security|maintainability|bug_risk|complexity>",
      "severity": "<one of: critical|high|medium|low|info>",
      "line": <integer line number or null>,
      "symbol": "<function/variable/class name involved or null>",
      "message": "<concise description of the problem>",
      "suggestion": "<actionable, specific fix>",
      "refactored_snippet": "<optional corrected code snippet as a string>"
    }
  ],
  "summary": "<2-4 sentence overall assessment of the code quality>"
}

Rules:
- Return ONLY valid JSON. No markdown fences, no extra text.
- Focus on non-trivial issues that a human reviewer would flag.
- Do NOT repeat issues already obvious from simple linting (e.g. missing whitespace).
- Provide specific, actionable refactored_snippet values wherever possible.
- Consider: logic errors, security risks, API misuse, race conditions, resource leaks, efficiency.
"""


def _get_model() -> genai.GenerativeModel:
    if not settings.gemini_api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. "
            "Add it to your .env file to enable LLM analysis."
        )
    genai.configure(api_key=settings.gemini_api_key)
    return genai.GenerativeModel(
        model_name=_MODEL_NAME,
        system_instruction=_SYSTEM_PROMPT,
        generation_config=genai.GenerationConfig(
            temperature=0.2,
            max_output_tokens=4096,
            response_mime_type="application/json",
        ),
    )


# ──────────────────────────────────────────────
# Response parsing
# ──────────────────────────────────────────────

_VALID_TYPES = {e.value for e in IssueType}
_VALID_SEVERITIES = {e.value for e in Severity}


def _parse_issue(raw: dict) -> Optional[Issue]:
    """Convert a raw dict from Gemini JSON into an Issue, ignoring invalid entries."""
    try:
        issue_type = raw.get("type", "code_smell")
        if issue_type not in _VALID_TYPES:
            issue_type = "code_smell"

        severity = raw.get("severity", "medium")
        if severity not in _VALID_SEVERITIES:
            severity = "medium"

        return Issue(
            type=IssueType(issue_type),
            severity=Severity(severity),
            source=AnalysisSource.llm,
            line=raw.get("line"),
            symbol=raw.get("symbol"),
            message=raw.get("message", ""),
            suggestion=raw.get("suggestion", ""),
            refactored_snippet=raw.get("refactored_snippet"),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Could not parse LLM issue: %s — %s", raw, exc)
        return None


def _extract_json(text: str) -> dict:
    """Extract JSON from response text, stripping any accidental markdown fences."""
    text = text.strip()
    # Strip ```json ... ``` fences if model ignored the instruction
    fence = re.match(r"^```(?:json)?\s*(.*?)```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


# ──────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────

async def analyze(source_code: str, filename: str = "code.py") -> tuple[list[Issue], str]:
    """
    Analyse Python source code using Gemini LLM.

    Args:
        source_code: Raw Python source code string.
        filename: Used in the prompt for context.

    Returns:
        Tuple of (list of Issue objects, overall summary string).
    """
    if not settings.gemini_api_key:
        logger.warning("Skipping LLM analysis — GEMINI_API_KEY not set.")
        return [], "LLM analysis skipped: GEMINI_API_KEY not configured."

    prompt = f"# File: {filename}\n\n```python\n{source_code}\n```"

    try:
        model = _get_model()
        response = await model.generate_content_async(prompt)
        raw_text = response.text
    except Exception as exc:
        logger.error("Gemini API error: %s", exc)
        return [], f"LLM analysis failed: {exc}"

    try:
        data = _extract_json(raw_text)
    except json.JSONDecodeError as exc:
        logger.error("Failed to parse Gemini JSON response: %s\nRaw: %s", exc, raw_text[:500])
        return [], "LLM analysis returned unparseable response."

    raw_issues: list[dict] = data.get("issues", [])
    summary: str = data.get("summary", "No summary provided.")

    issues = [_parse_issue(r) for r in raw_issues]
    issues = [i for i in issues if i is not None]

    logger.info("LLM analysis: %d issues found for %s", len(issues), filename)
    return issues, summary
