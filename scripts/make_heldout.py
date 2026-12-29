"""Recreate the held-out case commit from experiment/heldout/H1/change.patch.

The commit uses the same fixture identity and date as the official pilot commits, so the
resulting SHA is reproducible and must equal the one pinned in experiment/manifest.json.
Usage: python scripts/make_heldout.py   (creates or checks local branch heldout/H1)
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = {"GIT_AUTHOR_NAME": "Report Service", "GIT_AUTHOR_EMAIL": "app@example.invalid",
            "GIT_COMMITTER_NAME": "Report Service", "GIT_COMMITTER_EMAIL": "app@example.invalid",
            "GIT_AUTHOR_DATE": "Sun Nov 1 12:00:00 2026 +0000",
            "GIT_COMMITTER_DATE": "Sun Nov 1 12:00:00 2026 +0000"}


def git(*args, cwd=ROOT, env=None):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def main():
    manifest = json.loads((ROOT / "experiment" / "manifest.json").read_text(encoding="utf-8"))
    case = next(c for c in manifest["cases"] if c["id"] == "H1")
    title = (ROOT / case["source"] / "title.txt").read_text(encoding="utf-8").strip()
    with tempfile.TemporaryDirectory() as tmp:
        wt = Path(tmp) / "wt"
        git("worktree", "add", "--quiet", "--detach", str(wt), case["base_sha"])
        try:
            git("apply", str(ROOT / case["source"] / "change.patch"), cwd=wt)
            env = dict(os.environ, **IDENTITY)
            git("commit", "--quiet", "-am", title, "--no-verify", cwd=wt, env=env)
            sha = git("rev-parse", "HEAD", cwd=wt)
        finally:
            git("worktree", "remove", "--force", str(wt))
    if sha != case["head_sha"]:
        sys.exit(f"recreated H1 is {sha}, manifest pins {case['head_sha']}")
    git("branch", "--force", "heldout/H1", sha)
    print(f"heldout/H1 = {sha} (matches manifest)")


if __name__ == "__main__":
    main()
