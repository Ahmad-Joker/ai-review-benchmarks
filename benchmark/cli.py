"""Command-line interface: python -m benchmark <command> --help.

Exit codes: 0 success, 1 a check found problems, 2 operator error (bad input or state).
"""

import argparse
import json
import sys
from pathlib import Path

from . import attempts as at
from . import findings as fd
from . import manifest as mf
from . import report as rp
from . import scoring as sc
from .adapters import fetch_github
from .evidence import import_payload, load_items
from .store import BenchmarkError, read_json

ROOT = Path(__file__).resolve().parents[1]


def cmd_validate(args):
    manifest = mf.load(args.root)
    print(f"manifest OK: {len(manifest.cases)} cases, {len(manifest.providers)} providers, "
          f"conditions: {', '.join(manifest.conditions)}")
    if args.no_git:
        return 0
    problems = mf.check_freeze(args.root) + mf.verify_against_git(manifest)
    absent = [rel for rel in mf.withheld_files(args.root) if not (args.root / rel).exists()]
    if absent:
        print(f"{len(absent)} file(s) withheld until the measured reviews finish; their hashes are "
              "committed in experiment/withheld.json")
    for p in problems:
        print(f"PROBLEM {p}")
    print("git pins OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def cmd_verify_cases(args):
    from . import verify

    results = verify.run(args.root, args.case or None, pipeline=not args.no_pipeline)
    bad = 0
    for r in results:
        pipe = r.get("pipeline")
        print(f"case {r['case']}: base failures {len(r['base_failures'])}, head failures "
              f"{len(r['head_failures'])}" + (f", CI smoke {'pass' if pipe['passed'] else 'FAIL'}" if pipe else "")
              + (" PROBE ERROR" if r["probe_error"] else ""))
        for name in r["head_failures"]:
            print(f"    head: {name}")
        bad += bool(r["probe_error"] or r["base_failures"])
    print("evidence written to evidence/verification/")
    return 1 if bad else 0


def cmd_status(args):
    records = at.Store(args.root).all()
    if not records:
        print("no attempts registered")
        return 0
    for r in sorted(records, key=lambda r: r["attempt_id"]):
        items = load_items(args.root, r["attempt_id"])
        pr = (r.get("pr") or {}).get("url", "")
        flag = "  WINDOW CLOSED: import, then complete or time out" if (
            r["state"] == "in_progress" and at.window_closed(r)) else ""
        print(f"{r['attempt_id']:<58} {r['kind']:<8} {r['state']:<22} raw={len(items):<3} {pr}{flag}")
    return 0


def cmd_register(args):
    record, created = at.register(args.root, args.provider, args.case, args.condition, args.run_id,
                                  kind=args.kind, of=args.of, synthetic=args.synthetic,
                                  state="awaiting_authorization" if args.awaiting_authorization else "pending",
                                  note=args.note or "")
    print(("registered " if created else "already registered (no change) ") + record["attempt_id"])
    return 0


def cmd_transition(args):
    record, changed = at.transition(args.root, args.attempt, args.state, args.reason, pr_url=args.pr_url,
                                    evidence=args.evidence, window_minutes=args.window_minutes,
                                    started_at=args.started_at)
    print(f"{record['attempt_id']}: {record['state']}" + ("" if changed else " (already in this state; no change)"))
    if record.get("window") and args.state == "in_progress" and changed:
        print(f"review window closes at {record['window']['deadline']}")
    return 0


def cmd_import(args):
    record = at.Store(args.root).get(args.attempt)
    if args.adapter == "github" and not args.from_file:
        if not record.get("pr"):
            raise BenchmarkError(f"{args.attempt} has no PR; start it with --pr-url first")
        payload = fetch_github(record["pr"]["repo"], record["pr"]["number"])
    else:
        if not args.from_file:
            raise BenchmarkError("--from-file is required for the manual adapter")
        payload = read_json(args.from_file)
    s = import_payload(args.root, args.attempt, args.adapter, payload)
    print(f"{args.attempt}: {s['new']} new, {s['duplicate']} already stored, {s['edited']} edited versions, "
          f"{s['late']} after the window; source payload saved as {s['payload']}")
    return 0


def cmd_normalize(args):
    if args.check:
        problems = fd.check(args.root, args.attempt)
        for p in problems:
            print(f"PROBLEM {p}")
        print("findings OK" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    print(f"draft written: {fd.draft(args.root, args.attempt)}")
    return 0


def cmd_grade_sheet(args):
    print(f"blind grade sheet written: {rp.write_grade_sheet(args.root)}")
    return 0


def cmd_report(args):
    path = rp.write(args.root, args.out, include_synthetic=args.include_synthetic)
    print(f"report written: {path}")
    if args.print:
        print(path.read_text(encoding="utf-8"))
    return 0


def cmd_score(args):
    data = sc.build_matrix(args.root, include_synthetic=args.include_synthetic)
    for (p, c, cond), cell in sorted(data["cells"].items()):
        if cell.status != "unattempted" or args.all:
            print(json.dumps({"provider": p, "case": c, "condition": cond, "status": cell.status,
                              "counts": cell.counts, "problems": cell.problems}))
    return 0


def cmd_prepare_runs(args):
    from . import runs

    path = runs.prepare(args.root, args.provider, args.condition, args.repo_name, args.out, owner=args.owner)
    print(f"local run repository and plan written: {path}")
    print("nothing was pushed; the plan lists the commands that need authorization")
    return 0


def cmd_check_isolation(args):
    from . import runs

    problems = runs.check_remote(args.plan)
    for p in problems:
        print(f"PROBLEM {p}")
    print("isolation OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


def build_parser():
    parser = argparse.ArgumentParser(prog="python -m benchmark", description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="experiment root (default: this repository)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="validate the case manifest and its git pins")
    p.add_argument("--no-git", action="store_true", help="structural checks only")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("verify-cases", help="probe each case's base and head revision; save evidence")
    p.add_argument("--case", action="append")
    p.add_argument("--no-pipeline", action="store_true", help="skip the local run of the official CI smoke")
    p.set_defaults(func=cmd_verify_cases)

    sub.add_parser("status", help="list attempts and their states").set_defaults(func=cmd_status)

    p = sub.add_parser("register", help="register an attempt (idempotent)")
    p.add_argument("--provider", required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--condition", default="code-only")
    p.add_argument("--run-id", default="r1")
    p.add_argument("--kind", default="measured", choices=at.KINDS)
    p.add_argument("--of", help="attempt id this retry/repeat relates to")
    p.add_argument("--awaiting-authorization", action="store_true")
    p.add_argument("--synthetic", action="store_true", help="test fixtures only")
    p.add_argument("--note")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("transition", help="move an attempt to a new state (idempotent)")
    p.add_argument("attempt")
    p.add_argument("state", choices=at.STATES)
    p.add_argument("--reason", required=True)
    p.add_argument("--pr-url")
    p.add_argument("--evidence", nargs="+", help="raw ids proving completion")
    p.add_argument("--window-minutes", type=int)
    p.add_argument("--started-at", help="ISO-8601 UTC time the PR was opened, if recorded afterwards")
    p.set_defaults(func=cmd_transition)

    p = sub.add_parser("import-review", help="capture original reviewer output into raw evidence")
    p.add_argument("attempt")
    p.add_argument("--adapter", default="github", choices=["github", "manual"])
    p.add_argument("--from-file", type=Path, help="saved payload instead of a live gh api read")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("normalize", help="draft findings for an attempt, or --check them")
    p.add_argument("attempt")
    p.add_argument("--check", action="store_true")
    p.set_defaults(func=cmd_normalize)

    p = sub.add_parser("prepare-runs", help="build a local reviewer-visible run repository (no push)")
    p.add_argument("--provider", required=True)
    p.add_argument("--condition", default="code-only")
    p.add_argument("--repo-name", required=True, help="neutral name, e.g. scheduled-reports-1")
    p.add_argument("--owner", default="OWNER", help="GitHub organization that will own the run repository")
    p.add_argument("--out", type=Path, default=ROOT / "runs")
    p.set_defaults(func=cmd_prepare_runs)

    p = sub.add_parser("check-isolation", help="read-only check of a pushed run repository")
    p.add_argument("plan", type=Path, help="the .plan.json written by prepare-runs")
    p.set_defaults(func=cmd_check_isolation)

    sub.add_parser("grade-sheet", help="write a blind grade sheet to private/").set_defaults(func=cmd_grade_sheet)

    p = sub.add_parser("score", help="print scored cells as JSON lines")
    p.add_argument("--all", action="store_true", help="include unattempted cells")
    p.add_argument("--include-synthetic", action="store_true")
    p.set_defaults(func=cmd_score)

    p = sub.add_parser("report", help="write results/coverage.md and results/summary.json")
    p.add_argument("--out", type=Path)
    p.add_argument("--include-synthetic", action="store_true")
    p.add_argument("--print", action="store_true")
    p.set_defaults(func=cmd_report)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.root = args.root.resolve()
    try:
        return args.func(args)
    except BenchmarkError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
