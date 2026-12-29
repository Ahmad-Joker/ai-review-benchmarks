"""Attempt lifecycle: one file per attempt under experiment/attempts/, written atomically.

An attempt is one provider reviewing one case revision under one context condition in one
run. Its identity is the key (provider, case_id, case_revision, condition, run_id), spelled
as ``provider.case.rev8.condition.run_id``. Registering the same key again is a no-op, and
so is moving an attempt to the state it is already in; that is what makes duplicate
webhook deliveries and re-running a command after a crash harmless.

Kinds:
  measured  the scored observation for its (provider, case, condition)
  retry     re-run after a provider failure; ``of`` names the attempt it retries
  repeat    intentional second review of a pair to measure variability; never merged
  pilot     workflow rehearsal; never scored
"""

import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path

from . import manifest as mf
from .store import BenchmarkError, atomic_write_json, exclusive, json_files, read_json

STATES = ("awaiting_authorization", "pending", "in_progress", "completed",
          "failed", "quota_limited", "timed_out", "blocked")
TERMINAL = {"completed", "failed", "quota_limited", "timed_out", "blocked"}
TRANSITIONS = {
    "awaiting_authorization": {"pending", "blocked"},
    "pending": {"in_progress", "awaiting_authorization", "blocked"},
    "in_progress": {"completed", "failed", "quota_limited", "timed_out", "blocked"},
}
KINDS = ("measured", "retry", "repeat", "pilot")
RUN_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,30}")


def utcnow() -> str:
    """Current UTC time; BENCH_NOW overrides it so tests are deterministic."""
    fixed = os.environ.get("BENCH_NOW")
    if fixed:
        return fixed
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_time(value: str) -> dt.datetime:
    return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))


def attempts_dir(root: Path) -> Path:
    return Path(root) / "experiment" / "attempts"


def attempt_id(provider, case: mf.Case, condition, run_id) -> str:
    return f"{provider}.{case.id}.{case.revision[:8]}.{condition}.{run_id}"


def is_fixture_root(manifest: mf.Manifest) -> bool:
    return bool(manifest.upstream.get("fixture"))


@dataclass
class Store:
    root: Path

    def path(self, aid: str) -> Path:
        if "/" in aid or "\\" in aid or aid.startswith("."):
            raise BenchmarkError(f"invalid attempt id {aid!r}")
        return attempts_dir(self.root) / f"{aid}.json"

    def get(self, aid: str) -> dict:
        path = self.path(aid)
        if not path.exists():
            raise BenchmarkError(f"no such attempt {aid!r}; run `python -m benchmark status` to list attempts")
        return read_json(path)

    def all(self) -> list[dict]:
        return [read_json(p) for p in json_files(attempts_dir(self.root))]

    def save(self, record: dict) -> None:
        atomic_write_json(self.path(record["attempt_id"]), record)


def register(root: Path, provider: str, case_id: str, condition: str, run_id: str,
             kind: str = "measured", of: str | None = None, synthetic: bool = False,
             state: str = "pending", note: str = "") -> tuple[dict, bool]:
    """Create an attempt, or return the existing one with the same key. Returns (record, created)."""
    manifest = mf.load(root)
    manifest.provider(provider)
    case = manifest.case(case_id)
    manifest.check_condition(case, condition)
    if not RUN_ID_RE.fullmatch(run_id):
        raise BenchmarkError("run id must be lowercase letters, digits and hyphens, e.g. r1")
    if kind not in KINDS:
        raise BenchmarkError(f"kind must be one of {', '.join(KINDS)}")
    if state not in ("pending", "awaiting_authorization"):
        raise BenchmarkError("a new attempt starts as pending or awaiting_authorization")
    if synthetic != is_fixture_root(manifest):
        raise BenchmarkError("synthetic attempts may only be registered in a fixture root, and real "
                             "attempts never in one (keeps test data out of real evidence)")
    store = Store(Path(root))
    if kind in ("retry", "repeat"):
        if not of:
            raise BenchmarkError(f"a {kind} must name the attempt it relates to with --of")
        target = store.get(of)
        if (target["provider"], target["case_id"], target["condition"]) != (provider, case_id, condition):
            raise BenchmarkError(f"--of {of} is a different provider/case/condition")
        if kind == "retry" and target["state"] not in ("failed", "timed_out"):
            raise BenchmarkError(f"only failed or timed-out attempts can be retried; {of} is {target['state']}")
    elif of:
        raise BenchmarkError("--of is only valid for retry and repeat attempts")

    aid = attempt_id(provider, case, condition, run_id)
    path = store.path(aid)
    if path.exists():
        existing = read_json(path)
        same = (existing["kind"], existing.get("of")) == (kind, of)
        if not same:
            raise BenchmarkError(f"attempt {aid} already exists as kind={existing['kind']} of={existing.get('of')}; "
                                 "use a new --run-id for a different attempt")
        return existing, False
    if kind == "measured":
        for other in store.all():
            if (other["provider"], other["case_id"], other["case_revision"], other["condition"], other["kind"]) == \
                    (provider, case_id, case.revision, condition, "measured"):
                raise BenchmarkError(f"{other['attempt_id']} is already the measured attempt for this pair; "
                                     "register a repeat (--kind repeat --of ...) or a retry instead")
    now = utcnow()
    record = {
        "attempt_id": aid, "provider": provider, "case_id": case_id, "case_revision": case.revision,
        "base_sha": case.base_sha, "condition": condition, "run_id": run_id, "kind": kind, "of": of,
        "synthetic": synthetic, "state": state, "created_at": now, "note": note,
        "history": [{"at": now, "from": None, "to": state, "reason": "registered"}],
        "pr": None, "window": None, "completion_evidence": [],
    }
    store.save(record)
    return record, True


def lock_path(root: Path, aid: str) -> Path:
    return attempts_dir(root) / f".{aid}.lock"


def transition(root: Path, aid: str, to: str, reason: str, pr_url: str | None = None,
               evidence: list | None = None, window_minutes: int | None = None,
               started_at: str | None = None) -> tuple[dict, bool]:
    """Move an attempt to a new state. Returns (record, changed)."""
    Store(Path(root)).get(aid)  # clear error for an unknown id before taking a lock
    with exclusive(lock_path(root, aid)):
        return _transition(root, aid, to, reason, pr_url, evidence, window_minutes, started_at)


def window_closed(record: dict, now: str | None = None) -> bool:
    deadline = (record.get("window") or {}).get("deadline")
    return bool(deadline) and parse_time(now or utcnow()) > parse_time(deadline)


def _transition(root, aid, to, reason, pr_url, evidence, window_minutes, started_at):
    if to not in STATES:
        raise BenchmarkError(f"unknown state {to!r}; states: {', '.join(STATES)}")
    if not reason or not reason.strip():
        raise BenchmarkError("a transition needs a --reason")
    store = Store(Path(root))
    record = store.get(aid)
    current = record["state"]
    if current == to:
        return record, False  # idempotent: duplicate delivery of the same event
    if to not in TRANSITIONS.get(current, set()):
        raise BenchmarkError(f"{aid}: cannot move from {current} to {to}"
                             + (" (terminal state; register a retry or repeat instead)" if current in TERMINAL else ""))
    now = utcnow()
    if to == "in_progress":
        if not pr_url:
            raise BenchmarkError("starting an attempt needs --pr-url (the review opportunity)")
        m = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/pull/(\d+)/?", pr_url)
        if not m:
            raise BenchmarkError("--pr-url must look like https://github.com/OWNER/REPO/pull/N")
        minutes = window_minutes or mf.load(root).review_window_minutes
        start = started_at or now  # the PR's creation time if it was recorded after the fact
        try:
            if parse_time(start) > parse_time(now):
                raise BenchmarkError("--started-at is in the future")
        except ValueError as error:
            raise BenchmarkError(f"--started-at must be an ISO-8601 UTC time: {error}") from error
        deadline = parse_time(start) + dt.timedelta(minutes=minutes)
        record["pr"] = {"repo": m.group(1), "number": int(m.group(2)), "url": pr_url.rstrip("/")}
        record["window"] = {"started_at": start, "minutes": minutes,
                            "deadline": deadline.isoformat().replace("+00:00", "Z")}
    if to == "completed":
        from .evidence import load_items  # local import avoids a cycle

        items = {i["raw_id"]: i for i in load_items(Path(root), aid)}
        known = set(items)
        if not evidence:
            raise BenchmarkError("completing an attempt needs --evidence RAW_ID: the review, summary or "
                                 "status item that shows the provider finished (a review with zero "
                                 "findings still has one)")
        missing = [e for e in evidence if e not in known]
        if missing:
            raise BenchmarkError(f"unknown raw evidence for {aid}: {', '.join(missing)}; import it first")
        late = [e for e in evidence if items[e].get("late")]
        if late:
            raise BenchmarkError(f"{', '.join(late)} arrived after the review window closed; record the "
                                 "attempt as timed_out (PROTOCOL.md: late output is kept but not scored)")
        record["completion_evidence"] = sorted(set(evidence))
    record["state"] = to
    record["history"].append({"at": now, "from": current, "to": to, "reason": reason.strip()})
    store.save(record)
    return record, True
