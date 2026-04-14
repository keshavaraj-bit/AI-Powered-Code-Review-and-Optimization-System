"""Pydantic schemas for request/response models."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


# ──────────────────────────────────────────────
# Enumerations
# ──────────────────────────────────────────────

class IssueType(str, Enum):
    code_smell = "code_smell"
    style = "style"
    performance = "performance"
    security = "security"
    maintainability = "maintainability"
    bug_risk = "bug_risk"
    complexity = "complexity"


class Severity(str, Enum):
    critical = "critical"
    high = "high"
    medium = "medium"
    low = "low"
    info = "info"


class AnalysisSource(str, Enum):
    static = "static"
    llm = "llm"
    both = "both"


# ──────────────────────────────────────────────
# Issue model
# ──────────────────────────────────────────────

class Issue(BaseModel):
    type: IssueType
    severity: Severity
    source: AnalysisSource = AnalysisSource.static
    line: Optional[int] = Field(None, description="1-based line number where the issue occurs")
    line_end: Optional[int] = Field(None, description="End line for multi-line issues")
    symbol: Optional[str] = Field(None, description="Variable / function / class name involved")
    message: str = Field(..., description="Human-readable description of the issue")
    suggestion: str = Field(..., description="Actionable suggestion to fix the issue")
    refactored_snippet: Optional[str] = Field(None, description="Optional corrected code snippet")


# ──────────────────────────────────────────────
# Request model
# ──────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    code: Optional[str] = Field(None, description="Raw Python source code to analyze")
    github_url: Optional[str] = Field(None, description="GitHub repository or file URL")
    filename: str = Field("code.py", description="Name used in issue reporting")
    enable_llm: bool = Field(True, description="Whether to run LLM analysis")

    @model_validator(mode="after")
    def require_code_or_url(self) -> "AnalyzeRequest":
        if not self.code and not self.github_url:
            raise ValueError("Either 'code' or 'github_url' must be provided.")
        return self


# ──────────────────────────────────────────────
# Response models
# ──────────────────────────────────────────────

class FileAnalysis(BaseModel):
    filename: str
    issues: list[Issue]
    score: int = Field(..., ge=0, le=100)
    line_count: int


class AnalyzeResponse(BaseModel):
    files: list[FileAnalysis]
    total_issues: int
    overall_score: int = Field(..., ge=0, le=100)
    llm_summary: Optional[str] = None
    static_issue_count: int
    llm_issue_count: int
