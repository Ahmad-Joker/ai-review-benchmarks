"""Reviewer adapters: turn a provider's original output into RawItem dicts.

An adapter never interprets review content. It only maps the source format onto common
provenance fields. Fields the source does not provide are listed in ``unavailable``
rather than invented. Adding a reviewer that posts on GitHub needs no new code: list its
bot login in experiment/manifest.json. A reviewer that does not post on GitHub can be
captured with the manual format, or with a new class implementing ``Adapter.parse``.
"""

import json
import subprocess
from typing import Iterable, Protocol

from .store import BenchmarkError

GITHUB_ENDPOINTS = {
    "reviews": "repos/{repo}/pulls/{number}/reviews",
    "review_comments": "repos/{repo}/pulls/{number}/comments",
    "issue_comments": "repos/{repo}/issues/{number}/comments",
}
PROVENANCE = ("url", "github_id", "author", "created_at", "path", "line", "commit_id")


class Adapter(Protocol):
    name: str

    def parse(self, payload, context: dict) -> Iterable[dict]:
        """Yield raw items (dicts with at least source, source_id and body)."""


def _item(source, source_id, body, context, **fields):
    item = {"source": source, "source_id": str(source_id), "body": body if body is not None else "",
            "repo": context.get("repo"), "pr_number": context.get("pr_number")}
    item.update(fields)
    item["unavailable"] = sorted(k for k in PROVENANCE if item.get(k) in (None, ""))
    return item


class GitHubAdapter:
    """GitHub REST payloads for PR reviews, inline review comments and issue comments."""

    name = "github"

    def parse(self, payload: dict, context: dict) -> Iterable[dict]:
        logins = {login.lower() for login in context.get("logins", [])}
        if not logins:
            raise BenchmarkError("provider has no github_logins in the manifest; add the bot login "
                                 "(for example 'name[bot]') before importing")
        unknown = set(payload) - set(GITHUB_ENDPOINTS)
        if unknown:
            raise BenchmarkError(f"unexpected GitHub payload sections: {sorted(unknown)}")
        for kind, entries in sorted(payload.items()):
            if not isinstance(entries, list):
                raise BenchmarkError(f"GitHub payload section {kind!r} must be a list")
            for e in entries:
                if not isinstance(e, dict) or "id" not in e:
                    raise BenchmarkError(f"malformed GitHub {kind} entry (no id)")
                author = (e.get("user") or {}).get("login")
                if not author or author.lower() not in logins:
                    continue
                common = dict(github_id=e["id"], node_id=e.get("node_id"), author=author,
                              url=e.get("html_url"), commit_id=e.get("commit_id"))
                if kind == "reviews":
                    yield _item("github-review", e["id"], e.get("body"), context, state=e.get("state"),
                                created_at=e.get("submitted_at"), **common)
                elif kind == "review_comments":
                    yield _item("github-review-comment", e["id"], e.get("body"), context,
                                created_at=e.get("created_at"), updated_at=e.get("updated_at"),
                                path=e.get("path"), line=e.get("line") or e.get("original_line"),
                                side=e.get("side"), review_id=e.get("pull_request_review_id"),
                                in_reply_to=e.get("in_reply_to_id"), diff_hunk=e.get("diff_hunk"), **common)
                else:
                    yield _item("github-issue-comment", e["id"], e.get("body"), context,
                                created_at=e.get("created_at"), updated_at=e.get("updated_at"), **common)


class ManualAdapter:
    """A JSON list exported by hand: [{"id", "author", "body", "url"?, "created_at"?, "path"?, "line"?}]."""

    name = "manual"

    def parse(self, payload, context: dict) -> Iterable[dict]:
        if not isinstance(payload, list):
            raise BenchmarkError("manual evidence must be a JSON list of items")
        for i, e in enumerate(payload):
            if not isinstance(e, dict) or not e.get("id") or not e.get("body") or not e.get("author"):
                raise BenchmarkError(f"manual item {i}: id, author and body are required")
            yield _item("manual", e["id"], e["body"], context, author=e["author"], url=e.get("url"),
                        created_at=e.get("created_at"), path=e.get("path"), line=e.get("line"),
                        provenance_note=e.get("provenance_note"))


def fetch_github(repo: str, number: int) -> dict:
    """Read the three PR feedback endpoints with the GitHub CLI (read-only)."""
    payload = {}
    for kind, template in GITHUB_ENDPOINTS.items():
        endpoint = template.format(repo=repo, number=number)
        try:
            out = subprocess.run(["gh", "api", "--paginate", "--slurp", endpoint], check=True,
                                 capture_output=True, text=True, encoding="utf-8").stdout
        except FileNotFoundError as error:
            raise BenchmarkError("GitHub CLI (gh) not found; install it or use --from-file") from error
        except subprocess.CalledProcessError as error:
            raise BenchmarkError(f"gh api {endpoint} failed: {error.stderr.strip()}") from error
        payload[kind] = [entry for page in json.loads(out) for entry in page]
    return payload


ADAPTERS = {"github": GitHubAdapter(), "manual": ManualAdapter()}
