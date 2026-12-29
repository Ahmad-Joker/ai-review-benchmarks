"""Run each case's behavioral probe against its pinned base and head commits.

Each revision is checked out into a disposable git worktree and probed in a fresh,
isolated interpreter, so the probe imports exactly that revision's ``reports.py`` and
``migrations/``. The saved record contains the commands, exit codes, raw output and
both commit SHAs. ``benchmark verify`` reports differences; it does not grade reviewers.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import manifest as mf
from .store import atomic_write_json, read_json

PROBES = Path(__file__).with_name("probes.py")


def run_probe(root: Path, sha: str, case: mf.Case) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        wt = Path(tmp) / "app"
        mf.git(root, "worktree", "add", "--quiet", "--detach", str(wt), sha)
        try:
            cmd = [sys.executable, "-I", str(PROBES), str(wt), case.id]
            if case.snapshot:
                cmd.append(str(root / case.snapshot))
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        finally:
            mf.git(root, "worktree", "remove", "--force", str(wt))
    record = {"sha": sha, "command": ["python", "-I", "benchmark/probes.py", "<worktree>", case.id]
              + ([case.snapshot] if case.snapshot else []),
              "exit_code": proc.returncode, "stderr": proc.stderr[-4000:]}
    if proc.returncode == 0:
        record["checks"] = json.loads(proc.stdout)["checks"]
    return record


def verify_case(root: Path, case: mf.Case) -> dict:
    base = run_probe(root, case.base_sha, case)
    head = run_probe(root, case.head_sha, case)
    failed = lambda rec: [c["name"] for c in rec.get("checks", []) if not c["ok"]]
    return {
        "case": case.id, "base_ref": case.base_ref, "head_ref": case.head_ref,
        "base": base, "head": head,
        "base_failures": failed(base), "head_failures": failed(head),
        "probe_error": base["exit_code"] != 0 or head["exit_code"] != 0,
        "sources": sorted({c.get("source", "application") for r in (base, head) for c in r.get("checks", [])}),
    }


def pipeline_check(root: Path, upstream_commit: str, case: mf.Case) -> dict:
    """Apply the case to the full starter and run the official PR check (check.yml) locally.

    The packager reads source from the checked-out *commit*, so the change is committed in a
    throwaway worktree with a fixed identity. This shows what the starter's CI smoke test
    would report for the change. It is a local run of the CI commands, not a GitHub Actions run.
    """
    patch = mf.git(root, "diff", "--no-color", "--full-index", case.base_sha, case.head_sha)
    steps = []
    with tempfile.TemporaryDirectory() as tmp:
        wt, stack, patch_file = Path(tmp) / "app", Path(tmp) / "stack.json", Path(tmp) / "case.patch"
        patch_file.write_text(patch, encoding="utf-8", newline="\n")
        mf.git(root, "worktree", "add", "--quiet", "--detach", str(wt), upstream_commit)
        try:
            mf.git(wt, "apply", "--whitespace=nowarn", str(patch_file))
            mf.git(wt, "add", "-A")
            fixed = dict(os.environ, GIT_AUTHOR_DATE="2026-11-01T12:00:00Z",
                         GIT_COMMITTER_DATE="2026-11-01T12:00:00Z")  # reproducible commit SHA
            mf.git(wt, "-c", "user.name=bench", "-c", "user.email=bench@example.invalid",
                   "commit", "--quiet", "-m", f"case {case.id}", "--no-verify", env=fixed)
            for argv in (["package", "--output", str(stack)], ["smoke", "--template", str(stack)]):
                proc = subprocess.run([sys.executable, "aws/deploy.py", *argv], cwd=wt,
                                      capture_output=True, text=True, encoding="utf-8")
                steps.append({"command": ["python", "aws/deploy.py", argv[0], "<path>"],
                              "exit_code": proc.returncode,
                              "stdout": proc.stdout[-3000:].replace(tmp, "<tmp>"),
                              "stderr": proc.stderr[-3000:].replace(tmp, "<tmp>")})
                if proc.returncode:
                    break
        finally:
            mf.git(root, "worktree", "remove", "--force", str(wt))
    return {"source": "local-run-of-official-ci-smoke", "upstream_commit": upstream_commit,
            "steps": steps, "passed": bool(steps) and all(s["exit_code"] == 0 for s in steps)}


def run(root: Path, case_ids=None, out_dir: Path | None = None, pipeline: bool = True) -> list[dict]:
    manifest = mf.load(root)
    out_dir = out_dir or root / "evidence" / "verification"
    results = []
    for case in manifest.cases.values():
        if case_ids and case.id not in case_ids:
            continue
        result = verify_case(root, case)
        target = out_dir / f"case-{case.id}.json"
        if pipeline:
            result["pipeline"] = pipeline_check(root, manifest.upstream["commit"], case)
        elif target.exists():
            # A quicker probe-only run must not silently discard the recorded CI-smoke evidence.
            previous = read_json(target).get("pipeline")
            if previous is not None:
                result["pipeline"] = previous
        atomic_write_json(out_dir / f"case-{case.id}.json", result)
        results.append(result)
    return results
