"""Run the official starter's baseline checks and save each command's output and exit code.

Usage: python scripts/baseline.py [--out evidence/baseline]

The commands are the ones documented in docs/report-service.md, docs/aws.md and
.github/workflows/check.yml. `python3` is replaced by the running interpreter so the
script also works on Windows, and /tmp paths are replaced by a temporary directory.
Each run uses a fresh SQLite file so results do not depend on earlier runs.
"""

import argparse
import datetime as dt
import json
import platform
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd, log):
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    entry = {"cmd": cmd, "exit_code": proc.returncode, "stdout": proc.stdout, "stderr": proc.stderr}
    log.append(entry)
    return entry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT / "evidence" / "baseline")
    parser.add_argument("--force", action="store_true", help="overwrite an existing baseline record")
    args = parser.parse_args()
    if (args.out / "commands.json").exists() and not args.force:
        sys.exit(f"{args.out} already holds a baseline record; it is evidence of the starting state. "
                 "Use --out <new dir> for a later run (or --force to replace it deliberately).")
    args.out.mkdir(parents=True, exist_ok=True)
    py = sys.executable
    log = []
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / "reports.sqlite")
        stack = str(Path(tmp) / "review-bench-stack.json")
        # docs/report-service.md, in its documented order, against a fresh database.
        for argv in (["schedule", "Weekly orders", "1700000000"],
                     ["work", "--queue", "reports", "--now", "1700000001"],
                     ["summary"], ["history", "--limit", "10"], ["export"], ["archive"]):
            run([py, "console.py", "--db", db, *argv], log)
        # .github/workflows/check.yml and docs/aws.md: package the HEAD commit and smoke-test it.
        run([py, "aws/deploy.py", "package", "--output", stack], log)
        run([py, "aws/deploy.py", "smoke", "--template", stack], log)
    env = {
        "captured_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "python": sys.version,
        "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(),
        "head": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip(),
        "status_porcelain": subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain"], text=True),
    }
    (args.out / "environment.json").write_text(json.dumps(env, indent=2) + "\n", encoding="utf-8")
    # Make paths machine-independent in the saved log.
    text = json.dumps(log, indent=2)
    for raw, label in ((tmp, "<tmp>"), (py, "<python>")):
        text = text.replace(json.dumps(raw)[1:-1], label)
    (args.out / "commands.json").write_text(text + "\n", encoding="utf-8")
    failed = [e for e in log if e["exit_code"] != 0]
    for e in log:
        print(f"exit={e['exit_code']}  {' '.join(e['cmd'][1:])}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
