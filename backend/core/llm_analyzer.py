"""
AI-powered code analyser using Google Gemini.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

from google import genai
from google.genai import types

from backend.config import settings
from backend.models.schemas import AnalysisSource, Issue, IssueType, Severity

logger = logging.getLogger(__name__)

# Gemini model
_MODEL_NAME = "gemini-3.8-flash"

_SYSTEM_PROMPT = """
You are an expert Python code reviewer with deep knowledge of software
engineering best practices, PEP 8, SOLID principles, security vulnerabilities,
and performance optimisation.

Review the provided Python code and return a JSON object with this structure:

{
  "issues": [
    {
      "type": "code_smell|style|performance|security|maintainability|bug_risk|complexity",
      "severity": "critical|high|medium|low|info",
      "line": 1,
      "symbol": "function_name",
      "message": "Description of the problem",
      "suggestion": "Specific recommended fix",
      "refactored_snippet": "Corrected code"
    }
  ],
  "summary": "Overall assessment of code quality"
}

Rules:
- Return ONLY valid JSON.
- Focus on meaningful issues.
- Avoid repeating simple linting issues.
- Provide actionable suggestions.
- Consider logic errors, security risks, API misuse,
  race conditions, resource leaks and performance.
"""


_VALID_TYPES = {e.value for e in IssueType}
_VALID_SEVERITIES = {e.value for e in Severity}


def _parse_issue(raw: dict) -> Optional[Issue]:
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

    except Exception as exc:
        logger.warning("Could not parse LLM issue: %s", exc)
        return None


def _extract_json(text: str) -> dict:
    text = text.strip()

    fence = re.match(r"^```(?:json)?\s*(.*?)```$", text, re.DOTALL)

    if fence:
        text = fence.group(1).strip()

    return json.loads(text)


async def analyze(
    source_code: str,
    filename: str = "code.py"
) -> tuple[list[Issue], str]:

    """
    Analyse Python source code using Gemini AI.
    """

    if not settings.gemini_api_key:
        logger.warning("Gemini API key not configured.")
        return [], "AI analysis skipped: API key not configured."

    prompt = (
        f"# File: {filename}\n\n"
        f"```python\n{source_code}\n```"
    )

    client = genai.Client(api_key=settings.gemini_api_key)

    try:
        async with client.aio as aclient:

            response = await aclient.models.generate_content(
                model=_MODEL_NAME,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=_SYSTEM_PROMPT,
                    temperature=0.2,
                    max_output_tokens=4096,
                    response_mime_type="application/json",
                ),
            )

            raw_text = response.text or ""

    except Exception as exc:
        logger.error("Gemini API error: %s", exc)
        return [], f"AI analysis failed: {exc}"

    try:
        data = _extract_json(raw_text)

    except json.JSONDecodeError as exc:
        logger.error("Gemini JSON parsing failed: %s", exc)
        return [], "AI analysis returned an invalid response."

    raw_issues: list[dict] = data.get("issues", [])

    summary: str = data.get(
        "summary",
        "No summary provided."
    )

    issues = [_parse_issue(item) for item in raw_issues]

    issues = [
        issue for issue in issues
        if issue is not None
    ]

    logger.info(
        "Gemini analysis: %d issues found for %s",
        len(issues),
        filename
    )

    return issues, summary