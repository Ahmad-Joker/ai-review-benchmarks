"""Score attempts from findings, private grades and the private expected-issue key.

Primary output is raw counts. Rates are computed only when their denominator is non-zero;
otherwise they are None, which the report prints as N/A (never 0).
"""

from dataclasses import dataclass, field
from pathlib import Path

from . import attempts as at
from . import findings as fd
from . import manifest as mf
from .evidence import load_items
from .store import BenchmarkError, read_json

JUDGMENTS = ("confirmed", "false_positive", "duplicate", "context_dependent", "unverified")
COUNT_KEYS = JUDGMENTS + ("detected", "missed", "unexpected_confirmed", "non_claims")


def private_dir(root: Path) -> Path:
    return Path(root) / "private"


def load_expected(root: Path) -> dict:
    path = private_dir(root) / "expected.json"
    return read_json(path)["cases"] if path.exists() else {}


def load_grades(root: Path) -> dict:
    """Grades keyed by finding id. Keys written as blind labels (G-xxxxxxxx) are resolved
    through private/grade-sheet-key.json, so a grader never needs to see provider names."""
    path = private_dir(root) / "grades.json"
    if not path.exists():
        return {}
    raw = read_json(path).get("grades", {})
    key_path = private_dir(root) / "grade-sheet-key.json"
    key = read_json(key_path) if key_path.exists() else {}
    resolved = {}
    for k, v in raw.items():
        if k.startswith("G-"):
            if k not in key:
                raise BenchmarkError(f"grades.json: blind label {k} not in grade-sheet-key.json")
            k = key[k]
        if k in resolved:
            raise BenchmarkError(f"grades.json: finding {k} graded twice")
        resolved[k] = v
    return resolved


def eligible_issues(expected: dict, case_id: str, condition: str) -> list[str]:
    return [i["id"] for i in expected.get(case_id, {}).get("issues", [])
            if i.get("verified") and condition in i.get("conditions", [])]


@dataclass
class Cell:
    """The scored observation for one provider x case x condition."""
    provider: str
    case_id: str
    condition: str
    status: str                      # attempt state, 'unattempted', or 'completed (grading pending)'
    attempt_id: str | None = None
    retries: int = 0
    counts: dict | None = None       # None unless completed and fully graded
    detected_ids: list = field(default_factory=list)
    missed_ids: list = field(default_factory=list)
    eligible_ids: list = field(default_factory=list)
    problems: list = field(default_factory=list)

    @property
    def graded(self) -> bool:
        return self.counts is not None


def select_records(root: Path, include_synthetic: bool) -> list[dict]:
    manifest = mf.load(root)
    records = at.Store(Path(root)).all()
    synthetic = [r["attempt_id"] for r in records if r.get("synthetic")]
    if synthetic and not at.is_fixture_root(manifest) and not include_synthetic:
        raise BenchmarkError(f"synthetic attempts found in a real experiment root: {synthetic}; "
                             "they must live under tests/fixtures")
    return [r for r in records if include_synthetic or not r.get("synthetic")
            or at.is_fixture_root(manifest)]


def chain_result(records: list[dict], measured: dict) -> tuple[dict, int]:
    """Follow retries from the measured attempt. Scored = first completed, else the last tried."""
    by_of = {}
    for r in records:
        if r["kind"] == "retry":
            by_of.setdefault(r["of"], []).append(r)
    current, retries = measured, 0
    while current["state"] != "completed" and by_of.get(current["attempt_id"]):
        current = sorted(by_of[current["attempt_id"]], key=lambda r: r["created_at"])[0]
        retries += 1
    return current, retries


def score_attempt(root: Path, record: dict, expected: dict, grades: dict) -> Cell:
    cell = Cell(record["provider"], record["case_id"], record["condition"], record["state"],
                attempt_id=record["attempt_id"])
    if record["state"] != "completed":
        return cell
    aid = record["attempt_id"]
    problems = fd.check(root, aid)
    if problems:
        cell.status, cell.problems = "completed (grading pending)", problems
        return cell
    doc = fd.load(root, aid)
    items = {i["raw_id"]: i for i in load_items(root, aid)}
    first = lambda f: any(items[r].get("version", 1) == 1 and not items[r].get("late") for r in f["raw_ids"])
    scored = [f for f in doc["findings"] if first(f)]
    ids = {f["finding_id"] for f in scored}
    eligible = eligible_issues(expected, record["case_id"], record["condition"])
    all_issue_ids = {i["id"] for i in expected.get(record["case_id"], {}).get("issues", [])}
    counts = {k: 0 for k in COUNT_KEYS}
    counts["non_claims"] = doc.get("non_claims", 0)
    detected = set()
    for f in scored:
        fid = f["finding_id"]
        g = grades.get(fid)
        if not g:
            problems.append(f"{fid}: not graded")
            continue
        j = g.get("judgment")
        if j not in JUDGMENTS:
            problems.append(f"{fid}: invalid judgment {j!r}")
            continue
        if j == "duplicate" and g.get("duplicate_of") not in ids - {fid}:
            problems.append(f"{fid}: duplicate_of must name another finding of the same attempt")
        match = g.get("matches_expected")
        if match:
            if match not in all_issue_ids:
                problems.append(f"{fid}: matches_expected {match!r} is not an expected issue of case {record['case_id']}")
            elif j not in ("confirmed", "context_dependent"):
                problems.append(f"{fid}: only confirmed or context_dependent findings can match an expected issue")
            elif match in eligible:
                detected.add(match)
        if not g.get("reasoning"):
            problems.append(f"{fid}: grade has no reasoning")
        counts[j] += 1
        if j == "confirmed" and not match:
            counts["unexpected_confirmed"] += 1
    if problems:
        cell.status, cell.problems = "completed (grading pending)", problems
        return cell
    cell.detected_ids = sorted(detected)
    cell.missed_ids = sorted(set(eligible) - detected)
    cell.eligible_ids = sorted(eligible)
    counts["detected"], counts["missed"] = len(detected), len(cell.missed_ids)
    cell.counts = counts
    return cell


def build_matrix(root: Path, include_synthetic: bool = False) -> dict:
    """Return {'cells': {(provider, case, condition): Cell}, 'repeats': [...], 'pilots': [...]}."""
    root = Path(root)
    manifest = mf.load(root)
    expected, grades = load_expected(root), load_grades(root)
    records = select_records(root, include_synthetic)
    cells = {}
    for provider in manifest.providers:
        for case in manifest.cases.values():
            for condition in case.conditions:
                measured = [r for r in records if r["kind"] == "measured" and r["provider"] == provider
                            and r["case_id"] == case.id and r["condition"] == condition
                            and r["case_revision"] == case.revision]
                if not measured:
                    cells[(provider, case.id, condition)] = Cell(provider, case.id, condition, "unattempted")
                    continue
                chosen, retries = chain_result(records, measured[0])
                cell = score_attempt(root, chosen, expected, grades)
                cell.retries = retries
                cells[(provider, case.id, condition)] = cell
    repeats = [score_attempt(root, r, expected, grades) for r in records if r["kind"] == "repeat"]
    pilots = [r["attempt_id"] for r in records if r["kind"] == "pilot"]
    current = {c.id: c.revision for c in manifest.cases.values()}
    superseded = sorted(r["attempt_id"] for r in records if current.get(r["case_id"]) != r["case_revision"])
    return {"cells": cells, "repeats": repeats, "pilots": pilots, "superseded": superseded}


def rate(num: int, den: int):
    return None if den == 0 else num / den


def totals(cells: list[Cell]) -> dict:
    graded = [c for c in cells if c.graded]
    t = {k: sum(c.counts[k] for c in graded) for k in COUNT_KEYS}
    t["graded_reviews"] = len(graded)
    t["precision"] = rate(t["confirmed"], t["confirmed"] + t["false_positive"])
    t["recall"] = rate(t["detected"], t["detected"] + t["missed"])
    t["excluded_from_precision"] = t["duplicate"] + t["context_dependent"] + t["unverified"]
    return t


def shared_cases(cells: dict, providers: list[str], condition: str) -> list[str]:
    """Cases where every listed provider has a completed, fully graded review."""
    case_ids = sorted({k[1] for k in cells if k[2] == condition})
    return [c for c in case_ids
            if all(cells.get((p, c, condition)) and cells[(p, c, condition)].graded for p in providers)]
