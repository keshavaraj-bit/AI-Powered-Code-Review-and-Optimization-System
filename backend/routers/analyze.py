"""
AI-Powered Code Review and Optimization System.
Handles automated source code analysis and optimization recommendations.
"""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException

from backend.core import ast_analyzer, github_fetcher, llm_analyzer, scorer
from backend.core.github_fetcher import FetchedFile
from backend.models.schemas import AnalyzeRequest, AnalyzeResponse, FileAnalysis

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["Analysis"])


async def _analyse_file(file: FetchedFile, enable_llm: bool) -> FileAnalysis:
    """Run full analysis pipeline on a single FetchedFile."""
    source = file.content
    line_count = source.count("\n") + 1

    # Static analysis (sync → run in thread pool to avoid blocking event loop)
    static_issues = await asyncio.get_event_loop().run_in_executor(
        None, ast_analyzer.analyze, source, file.filename
    )

    # LLM analysis (async)
    llm_issues: list = []
    llm_summary = ""
    if enable_llm:
        try:
            llm_issues, llm_summary = await llm_analyzer.analyze(source, file.filename)
        except Exception as exc:  # noqa: BLE001
            logger.error("LLM analysis failed for %s: %s", file.filename, exc)
            llm_summary = f"LLM analysis error: {exc}"

    merged = scorer.merge_issues(static_issues, llm_issues)
    score = scorer.compute_score(merged)

    return FileAnalysis(
        filename=file.filename,
        issues=merged,
        score=score,
        line_count=line_count,
    ), llm_summary, len(static_issues), len(llm_issues)


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze_code(request: AnalyzeRequest) -> AnalyzeResponse:
    """
   Analyse Python code using AST-based static analysis and AI-powered reasoning.

    Accepts either raw code or a GitHub repository / file URL.
    Returns structured code review findings, optimization suggestions and a 0–100 quality score.
    """
    files_to_analyse: list[FetchedFile] = []

    if request.github_url:
        try:
            files_to_analyse = await github_fetcher.fetch(request.github_url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:  # noqa: BLE001
            logger.error("GitHub fetch error: %s", exc)
            raise HTTPException(
                status_code=502,
                detail=f"Failed to fetch from GitHub: {exc}",
            ) from exc
    else:
        files_to_analyse = [
            FetchedFile(filename=request.filename, content=request.code or "")
        ]

    if not files_to_analyse:
        raise HTTPException(status_code=400, detail="No Python files found to analyse.")

    # Analyse files (concurrently if multiple)
    tasks = [_analyse_file(f, request.enable_llm) for f in files_to_analyse]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    file_analyses: list[FileAnalysis] = []
    all_llm_summaries: list[str] = []
    total_static = 0
    total_llm = 0

    for result in results:
        if isinstance(result, Exception):
            logger.error("File analysis error: %s", result)
            continue
        fa, summary, n_static, n_llm = result
        file_analyses.append(fa)
        if summary:
            all_llm_summaries.append(summary)
        total_static += n_static
        total_llm += n_llm

    if not file_analyses:
        raise HTTPException(status_code=500, detail="All file analyses failed.")

    overall_score = (
        sum(fa.score for fa in file_analyses) // len(file_analyses)
        if file_analyses
        else 0
    )
    total_issues = sum(len(fa.issues) for fa in file_analyses)
    combined_summary = " | ".join(all_llm_summaries) if all_llm_summaries else None

    return AnalyzeResponse(
        files=file_analyses,
        total_issues=total_issues,
        overall_score=overall_score,
        llm_summary=combined_summary,
        static_issue_count=total_static,
        llm_issue_count=total_llm,
    )
