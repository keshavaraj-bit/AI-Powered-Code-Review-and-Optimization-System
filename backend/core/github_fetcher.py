"""
GitHub repository fetcher.

Supports:
  • Single raw file URLs   (raw.githubusercontent.com/...)
  • GitHub blob file URLs  (github.com/user/repo/blob/branch/path)
  • GitHub repo URLs       (github.com/user/repo) — fetches all .py files via Trees API
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

from backend.config import settings

logger = logging.getLogger(__name__)

GITHUB_API = "https://api.github.com"
RAW_BASE = "https://raw.githubusercontent.com"
MAX_FILES = settings.max_github_files
MAX_FILE_BYTES = settings.max_file_size_kb * 1024


@dataclass
class FetchedFile:
    filename: str
    content: str


def _build_headers() -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if settings.github_token:
        headers["Authorization"] = f"Bearer {settings.github_token}"
    return headers


def _parse_github_url(url: str) -> dict:
    """
    Parse a github.com URL into its components.

    Returns dict with keys: owner, repo, branch (optional), path (optional), type
    type is one of: 'repo', 'blob', 'raw'
    """
    url = url.rstrip("/")

    # raw.githubusercontent.com/owner/repo/branch/path
    raw_match = re.match(
        r"https?://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)", url
    )
    if raw_match:
        return {
            "type": "raw",
            "owner": raw_match.group(1),
            "repo": raw_match.group(2),
            "branch": raw_match.group(3),
            "path": raw_match.group(4),
            "raw_url": url,
        }

    # github.com/owner/repo/blob/branch/path/to/file.py
    blob_match = re.match(
        r"https?://github\.com/([^/]+)/([^/]+)/blob/([^/]+)/(.+)", url
    )
    if blob_match:
        owner, repo, branch, path = blob_match.groups()
        raw_url = f"{RAW_BASE}/{owner}/{repo}/{branch}/{path}"
        return {
            "type": "blob",
            "owner": owner,
            "repo": repo,
            "branch": branch,
            "path": path,
            "raw_url": raw_url,
        }

    # github.com/owner/repo  (repo root)
    repo_match = re.match(r"https?://github\.com/([^/]+)/([^/]+)$", url)
    if repo_match:
        return {
            "type": "repo",
            "owner": repo_match.group(1),
            "repo": repo_match.group(2),
        }

    raise ValueError(f"Unrecognised GitHub URL format: {url}")


async def _fetch_raw_file(client: httpx.AsyncClient, raw_url: str, filename: str) -> FetchedFile:
    resp = await client.get(raw_url)
    resp.raise_for_status()
    content = resp.text
    if len(content.encode()) > MAX_FILE_BYTES:
        content = content[: MAX_FILE_BYTES * 4 // 5]  # rough char estimate
        logger.warning("File %s truncated to %d KB", filename, settings.max_file_size_kb)
    return FetchedFile(filename=filename, content=content)


async def _fetch_repo_files(
    client: httpx.AsyncClient, owner: str, repo: str
) -> list[FetchedFile]:
    """Fetch all .py files from a public GitHub repo using the Trees API."""
    # Get default branch
    repo_resp = await client.get(f"{GITHUB_API}/repos/{owner}/{repo}")
    repo_resp.raise_for_status()
    default_branch = repo_resp.json().get("default_branch", "main")

    # Fetch recursive tree
    tree_resp = await client.get(
        f"{GITHUB_API}/repos/{owner}/{repo}/git/trees/{default_branch}",
        params={"recursive": "1"},
    )
    tree_resp.raise_for_status()
    tree = tree_resp.json()

    py_files = [
        item
        for item in tree.get("tree", [])
        if item.get("type") == "blob"
        and item.get("path", "").endswith(".py")
        and item.get("size", 0) < MAX_FILE_BYTES
    ][:MAX_FILES]

    if not py_files:
        raise ValueError(f"No Python (.py) files found in {owner}/{repo}.")

    logger.info("Fetching %d Python files from %s/%s", len(py_files), owner, repo)

    files: list[FetchedFile] = []
    for item in py_files:
        raw_url = f"{RAW_BASE}/{owner}/{repo}/{default_branch}/{item['path']}"
        try:
            f = await _fetch_raw_file(client, raw_url, item["path"])
            files.append(f)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Skipping %s: %s", item["path"], exc)

    return files


# ──────────────────────────────────────────────
# Public API
# ──────────────────────────────────────────────

async def fetch(github_url: str) -> list[FetchedFile]:
    """
    Fetch Python source file(s) from a GitHub URL.

    Args:
        github_url: A GitHub repo, blob, or raw file URL.

    Returns:
        List of FetchedFile objects with filename and content.

    Raises:
        ValueError: If the URL format is not recognised.
        httpx.HTTPError: On network or HTTP errors.
    """
    parsed = _parse_github_url(github_url)
    headers = _build_headers()

    async with httpx.AsyncClient(headers=headers, timeout=30.0, follow_redirects=True) as client:
        if parsed["type"] in ("raw", "blob"):
            path = parsed.get("path", "file.py")
            filename = path.split("/")[-1]
            fetched = await _fetch_raw_file(client, parsed["raw_url"], filename)
            return [fetched]

        if parsed["type"] == "repo":
            return await _fetch_repo_files(client, parsed["owner"], parsed["repo"])

    raise ValueError(f"Unknown URL type: {parsed['type']}")
