"""Normalization: split raw reviewer output into traceable findings.

experiment/findings/<attempt_id>.json is written by a person. ``draft`` creates a starting
file with one candidate per first-response item, which the grader then splits, merges or
deletes. ``check`` enforces the traceability rules:

* every finding cites raw items of *this* attempt;
* ``claim_quote`` is verbatim text from one of those items (whitespace-insensitive), so a
  paraphrase can never replace what the reviewer actually said;
* no candidate is left in ``draft`` status.
"""

import re
from pathlib import Path

from . import attempts as at
from .evidence import first_response_items, load_items
from .store import BenchmarkError, atomic_write_json, read_json

KINDS = ("defect",)


def findings_path(root: Path, aid: str) -> Path:
    return Path(root) / "experiment" / "findings" / f"{aid}.json"


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def draft(root: Path, aid: str) -> Path:
    at.Store(Path(root)).get(aid)
    path = findings_path(root, aid)
    if path.exists():
        raise BenchmarkError(f"{path} already exists; edit it instead of regenerating")
    candidates = []
    for n, item in enumerate(first_response_items(root, aid), 1):
        candidates.append({
            "finding_id": f"{aid}#F{n}", "status": "draft", "kind": "defect", "raw_ids": [item["raw_id"]],
            "claim_quote": _squash(item["body"])[:400],
            "location": {"path": item.get("path"), "line": item.get("line")},
            "claimed_behavior": "", "claimed_impact": "", "suggested_fix": "",
        })
    atomic_write_json(path, {"attempt_id": aid, "findings": candidates, "non_claims": 0,
                             "notes": "Split into one entry per distinct claim; delete non-claims and "
                                      "count them in non_claims; set status to 'final'."})
    return path


def load(root: Path, aid: str) -> dict | None:
    path = findings_path(root, aid)
    return read_json(path) if path.exists() else None


def check(root: Path, aid: str) -> list[str]:
    doc = load(root, aid)
    if doc is None:
        return [f"{aid}: no findings file (run: python -m benchmark normalize {aid})"]
    problems = []
    if doc.get("attempt_id") != aid:
        problems.append(f"{aid}: findings file names attempt {doc.get('attempt_id')!r}")
    raw = {i["raw_id"]: i for i in load_items(root, aid)}
    if not isinstance(doc.get("non_claims"), int) or doc["non_claims"] < 0:
        problems.append(f"{aid}: non_claims must be a non-negative integer")
    seen = set()
    for f in doc.get("findings", []):
        fid = f.get("finding_id", "?")
        if not fid.startswith(f"{aid}#"):
            problems.append(f"{fid}: finding id must start with '{aid}#'")
        if fid in seen:
            problems.append(f"{fid}: duplicate finding id")
        seen.add(fid)
        if f.get("status") != "final":
            problems.append(f"{fid}: status is {f.get('status')!r}, expected 'final'")
        if f.get("kind") not in KINDS:
            problems.append(f"{fid}: kind must be one of {KINDS}")
        ids = f.get("raw_ids") or []
        if not ids:
            problems.append(f"{fid}: cites no raw evidence")
        missing = [r for r in ids if r not in raw]
        if missing:
            problems.append(f"{fid}: unknown raw ids {missing}")
        quote = _squash(f.get("claim_quote", ""))
        if not quote:
            problems.append(f"{fid}: empty claim_quote")
        elif not any(quote in _squash(raw[r]["body"]) for r in ids if r in raw):
            problems.append(f"{fid}: claim_quote is not verbatim text from its cited raw items")
    return problems
