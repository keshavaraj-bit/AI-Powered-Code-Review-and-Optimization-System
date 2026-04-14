"""
AST-based static code analyser for Python source code.

Detectors implemented:
  • Unused variables
  • Long functions (> 50 lines)
  • Deep nesting (> 3 levels)
  • Naming convention violations
  • Missing docstrings on public functions/classes
  • Bare except clauses
  • Mutable default arguments
  • Too many function arguments (> 7)
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from typing import Optional

from backend.models.schemas import AnalysisSource, Issue, IssueType, Severity


# ──────────────────────────────────────────────
# Configuration thresholds
# ──────────────────────────────────────────────

MAX_FUNCTION_LINES = 50
MAX_NESTING_DEPTH = 3
MAX_FUNCTION_ARGS = 7
SNAKE_CASE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
CONSTANT_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


# ──────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────

def _make_issue(
    issue_type: IssueType,
    severity: Severity,
    message: str,
    suggestion: str,
    line: Optional[int] = None,
    line_end: Optional[int] = None,
    symbol: Optional[str] = None,
    refactored_snippet: Optional[str] = None,
) -> Issue:
    return Issue(
        type=issue_type,
        severity=severity,
        source=AnalysisSource.static,
        line=line,
        line_end=line_end,
        symbol=symbol,
        message=message,
        suggestion=suggestion,
        refactored_snippet=refactored_snippet,
    )


def _nesting_depth(node: ast.AST) -> int:
    """Recursively compute max nesting depth of control-flow nodes."""
    control_nodes = (ast.If, ast.For, ast.While, ast.With, ast.Try, ast.ExceptHandler)
    if not isinstance(node, control_nodes):
        depths = [_nesting_depth(child) for child in ast.iter_child_nodes(node)]
        return max(depths, default=0)
    child_depths = [_nesting_depth(child) for child in ast.iter_child_nodes(node)]
    return 1 + max(child_depths, default=0)


# ──────────────────────────────────────────────
# Individual detectors
# ──────────────────────────────────────────────

@dataclass
class _UnusedVarVisitor(ast.NodeVisitor):
    """Detect variables that are assigned but never read."""
    issues: list[Issue] = field(default_factory=list)
    _assigned: dict[str, int] = field(default_factory=dict)   # name -> lineno
    _used: set[str] = field(default_factory=set)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        # Analyse each function scope independently
        inner = _UnusedVarVisitor()
        for child in node.body:
            inner.visit(child)
        inner._report()
        self.issues.extend(inner.issues)

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id != "_":
                self._assigned[target.id] = node.lineno
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            self._used.add(node.id)

    def _report(self) -> None:
        for name, lineno in self._assigned.items():
            if name not in self._used:
                self.issues.append(
                    _make_issue(
                        IssueType.code_smell,
                        Severity.medium,
                        f"Variable '{name}' is assigned but never used.",
                        f"Remove the assignment or use the variable, or prefix with '_' to indicate intentional non-use.",
                        line=lineno,
                        symbol=name,
                    )
                )


def _check_unused_variables(tree: ast.Module) -> list[Issue]:
    visitor = _UnusedVarVisitor()
    visitor.visit(tree)
    visitor._report()
    return visitor.issues


def _check_long_functions(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            start = node.lineno
            end = node.end_lineno or node.lineno
            length = end - start + 1
            if length > MAX_FUNCTION_LINES:
                issues.append(
                    _make_issue(
                        IssueType.maintainability,
                        Severity.high,
                        f"Function '{node.name}' is {length} lines long (limit: {MAX_FUNCTION_LINES}).",
                        "Break this function into smaller, single-responsibility functions.",
                        line=start,
                        line_end=end,
                        symbol=node.name,
                    )
                )
    return issues


def _check_deep_nesting(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            depth = _nesting_depth(node)
            if depth > MAX_NESTING_DEPTH:
                issues.append(
                    _make_issue(
                        IssueType.complexity,
                        Severity.high,
                        f"Function '{node.name}' has nesting depth of {depth} (limit: {MAX_NESTING_DEPTH}).",
                        "Reduce nesting via early returns, guard clauses, or extracting inner logic into helper functions.",
                        line=node.lineno,
                        symbol=node.name,
                        refactored_snippet=(
                            "# Use early returns to flatten nesting:\n"
                            "def example(x):\n"
                            "    if not x:\n"
                            "        return  # guard clause\n"
                            "    process(x)"
                        ),
                    )
                )
    return issues


def _check_naming(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []

    for node in ast.walk(tree):
        # Variable names
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            name = node.id
            if name == "_":
                continue
            if len(name) == 1 and name not in ("i", "j", "k", "x", "y", "z", "n", "e"):
                issues.append(
                    _make_issue(
                        IssueType.style,
                        Severity.low,
                        f"Single-character variable name '{name}' at line {node.lineno} is not descriptive.",
                        "Use a descriptive name that communicates the variable's purpose.",
                        line=node.lineno,
                        symbol=name,
                    )
                )
            elif not SNAKE_CASE_RE.match(name) and not CONSTANT_RE.match(name):
                issues.append(
                    _make_issue(
                        IssueType.style,
                        Severity.low,
                        f"Variable '{name}' at line {node.lineno} does not follow snake_case convention.",
                        f"Rename to '{_to_snake(name)}'.",
                        line=node.lineno,
                        symbol=name,
                    )
                )

        # Function names
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not SNAKE_CASE_RE.match(node.name):
                issues.append(
                    _make_issue(
                        IssueType.style,
                        Severity.medium,
                        f"Function '{node.name}' does not follow snake_case convention.",
                        f"Rename to '{_to_snake(node.name)}'.",
                        line=node.lineno,
                        symbol=node.name,
                    )
                )

        # Class names — should be PascalCase
        if isinstance(node, ast.ClassDef):
            if not re.match(r"^[A-Z][a-zA-Z0-9]*$", node.name):
                issues.append(
                    _make_issue(
                        IssueType.style,
                        Severity.medium,
                        f"Class '{node.name}' does not follow PascalCase convention.",
                        f"Rename to PascalCase (e.g., '{node.name.title().replace('_', '')}').",
                        line=node.lineno,
                        symbol=node.name,
                    )
                )

    return issues


def _to_snake(name: str) -> str:
    """Convert camelCase or PascalCase to snake_case."""
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()


def _check_missing_docstrings(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if node.name.startswith("_"):
                continue  # skip private
            has_docstring = (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            )
            if not has_docstring:
                kind = "Class" if isinstance(node, ast.ClassDef) else "Function"
                issues.append(
                    _make_issue(
                        IssueType.maintainability,
                        Severity.low,
                        f"{kind} '{node.name}' is missing a docstring.",
                        f'Add a docstring: """{kind} description."""',
                        line=node.lineno,
                        symbol=node.name,
                    )
                )
    return issues


def _check_bare_except(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is None:
            issues.append(
                _make_issue(
                    IssueType.bug_risk,
                    Severity.high,
                    "Bare 'except:' clause catches all exceptions including SystemExit and KeyboardInterrupt.",
                    "Catch specific exceptions: 'except Exception as e:' or narrow it further.",
                    line=node.lineno,
                    refactored_snippet="except Exception as e:\n    logger.error('Error: %s', e)\n    raise",
                )
            )
    return issues


def _check_mutable_defaults(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []
    mutable_types = (ast.List, ast.Dict, ast.Set)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for default in node.args.defaults:
                if isinstance(default, mutable_types):
                    issues.append(
                        _make_issue(
                            IssueType.bug_risk,
                            Severity.high,
                            f"Function '{node.name}' uses a mutable default argument. "
                            "This is shared across all calls and causes subtle bugs.",
                            "Use None as default and initialize inside the function body.",
                            line=node.lineno,
                            symbol=node.name,
                            refactored_snippet=(
                                f"def {node.name}(arg=None):\n"
                                "    if arg is None:\n"
                                "        arg = []  # or {}, set()"
                            ),
                        )
                    )
    return issues


def _check_too_many_args(tree: ast.Module) -> list[Issue]:
    issues: list[Issue] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            n_args = len(node.args.args)
            if n_args > MAX_FUNCTION_ARGS:
                issues.append(
                    _make_issue(
                        IssueType.maintainability,
                        Severity.medium,
                        f"Function '{node.name}' has {n_args} parameters (limit: {MAX_FUNCTION_ARGS}).",
                        "Consider grouping related parameters into a dataclass or config object.",
                        line=node.lineno,
                        symbol=node.name,
                    )
                )
    return issues


# ──────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────

def analyze(source_code: str, filename: str = "code.py") -> list[Issue]:
    """
    Parse and statically analyse Python source code.

    Args:
        source_code: Raw Python source as a string.
        filename: Used in error messages.

    Returns:
        List of Issue objects found during analysis.
    """
    try:
        tree = ast.parse(source_code, filename=filename)
    except SyntaxError as exc:
        return [
            _make_issue(
                IssueType.bug_risk,
                Severity.critical,
                f"Syntax error at line {exc.lineno}: {exc.msg}",
                "Fix the syntax error before further analysis.",
                line=exc.lineno,
            )
        ]

    detectors = [
        _check_unused_variables,
        _check_long_functions,
        _check_deep_nesting,
        _check_naming,
        _check_missing_docstrings,
        _check_bare_except,
        _check_mutable_defaults,
        _check_too_many_args,
    ]

    issues: list[Issue] = []
    for detector in detectors:
        try:
            issues.extend(detector(tree))
        except Exception:  # noqa: BLE001 — don't crash on detector error
            pass

    # Sort by line number
    issues.sort(key=lambda i: (i.line or 0, i.severity))
    return issues
