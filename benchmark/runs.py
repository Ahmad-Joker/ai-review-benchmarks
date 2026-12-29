"""Build reviewer-visible run repositories and check their isolation.

A run repository holds exactly what one provider may see for one context condition:
``main`` at the app-only base commit, plus one branch per case at that case's pinned head
commit. Branch names are slugs of the official PR titles, so no ref says "pilot", "case"
or "benchmark". Nothing from this working repository (harness, manifest, answer keys,
results, other providers' output) is copied in: commits are fetched by SHA.

``prepare`` only creates a local repository and a plan file. Pushing it to GitHub and
opening PRs are external actions that need the account owner's authorization; the plan
lists the exact commands.
"""

import json
import re
import subprocess
from pathlib import Path

from . import manifest as mf
from .store import BenchmarkError, atomic_write_json, atomic_write_text, normalize_newlines

ALLOWED_FILES = re.compile(r"^(README\.md|console\.py|reports\.py|migrations/\d{3}_[a-z_]+\.sql)$")
SNAPSHOT_HEADING = "\n\n## Deployment snapshot\n\n"


def slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:60]


def pr_inputs(root: Path, case: mf.Case, condition: str) -> tuple[str, str]:
    """The exact PR title and body for a case under a condition."""
    src = Path(root) / case.source
    title = normalize_newlines((src / "title.txt").read_text(encoding="utf-8")).strip()
    body = normalize_newlines((src / "body.md").read_text(encoding="utf-8")).strip() + "\n"
    if condition == "snapshot":
        snapshot = normalize_newlines((Path(root) / case.snapshot).read_text(encoding="utf-8")).strip()
        body = body.rstrip("\n") + SNAPSHOT_HEADING + snapshot + "\n"
    return title, body


def plan(root: Path, provider: str, condition: str, repo_name: str, owner: str = "OWNER") -> dict:
    manifest = mf.load(root)
    manifest.provider(provider)
    if condition not in manifest.conditions:
        raise BenchmarkError(f"unknown condition {condition!r}")
    entries = []
    for case in manifest.cases.values():
        if condition not in case.conditions:
            continue
        title, body = pr_inputs(root, case, condition)
        entries.append({"case_id": case.id, "branch": slug(title), "head_sha": case.head_sha,
                        "title": title, "body": body})
    if len({e["branch"] for e in entries}) != len(entries):
        raise BenchmarkError("two cases produce the same branch name")
    return {"provider": provider, "condition": condition, "repository": f"{owner}/{repo_name}",
            "base_sha": manifest.upstream["base_sha"], "allowed_files": ALLOWED_FILES.pattern,
            "cases": entries}


def prepare(root: Path, provider: str, condition: str, repo_name: str, out: Path, owner: str = "OWNER") -> Path:
    """Create a local run repository at out/<repo_name> and out/<repo_name>.plan.json."""
    root, out = Path(root), Path(out)
    p = plan(root, provider, condition, repo_name, owner)
    repo = out / repo_name
    if repo.exists():
        raise BenchmarkError(f"{repo} exists; remove it or choose another --repo-name")
    repo.mkdir(parents=True)
    mf.git(repo, "init", "--quiet", "--initial-branch=main")
    refspecs = [f"{p['base_sha']}:refs/heads/main"] + [f"{c['head_sha']}:refs/heads/{c['branch']}" for c in p["cases"]]
    mf.git(repo, "fetch", "--quiet", "--no-tags", "--update-head-ok", str(root), *refspecs)
    mf.git(repo, "checkout", "--quiet", "main")
    for c in p["cases"]:
        atomic_write_text(out / f"{repo_name}.pr" / f"{c['branch']}.md", c["body"])
    commands = [f"gh repo create {p['repository']} --private --disable-wiki --disable-issues",
                f"git -C {repo} push --set-upstream https://github.com/{p['repository']}.git "
                + " ".join(["main"] + [c["branch"] for c in p["cases"]])]
    for c in p["cases"]:
        commands.append(f"gh pr create --repo {p['repository']} --base main --head {c['branch']} "
                        f"--title {json.dumps(c['title'])} --body-file {out / (repo_name + '.pr') / (c['branch'] + '.md')}")
    p["commands_requiring_authorization"] = commands
    atomic_write_json(out / f"{repo_name}.plan.json", p)
    problems = check_local(repo, p)
    if problems:
        raise BenchmarkError("prepared repository failed its own isolation check: " + "; ".join(problems))
    return out / f"{repo_name}.plan.json"


def _tree_problems(branch: str, files: list[str]) -> list[str]:
    return [f"{branch}: file not allowed in a run repository: {f}" for f in files if not ALLOWED_FILES.match(f)]


def check_local(repo: Path, p: dict) -> list[str]:
    problems = []
    heads = dict(line.split()[::-1] for line in mf.git(repo, "show-ref", "--heads").splitlines())
    expected = {"refs/heads/main": p["base_sha"], **{f"refs/heads/{c['branch']}": c["head_sha"] for c in p["cases"]}}
    problems += [f"unexpected ref {r}" for r in heads if r not in expected]
    problems += [f"{r} is {heads.get(r, 'missing')[:12]}, expected {s[:12]}" for r, s in expected.items() if heads.get(r) != s]
    for ref in expected:
        files = mf.git(repo, "ls-tree", "-r", "--name-only", ref).split()
        problems += _tree_problems(ref, files)
    return problems


def check_remote_payload(info: dict, branches: list[dict], trees: dict, p: dict) -> list[str]:
    """Pure check of what GitHub reports for a run repository (testable without network)."""
    problems = []
    if not info.get("private"):
        problems.append("repository is not private")
    expected = {"main": p["base_sha"], **{c["branch"]: c["head_sha"] for c in p["cases"]}}
    seen = {b["name"]: b["commit"]["sha"] for b in branches}
    problems += [f"unexpected branch {b}" for b in seen if b not in expected]
    problems += [f"branch {b} is {seen.get(b, 'missing')[:12]}, expected {s[:12]}"
                 for b, s in expected.items() if seen.get(b) != s]
    for branch, tree in sorted(trees.items()):
        if tree.get("truncated"):
            problems.append(f"{branch}: tree listing truncated")
        problems += _tree_problems(branch, [t["path"] for t in tree.get("tree", []) if t.get("type") == "blob"])
    return problems


def check_remote(plan_path: Path) -> list[str]:
    """Read-only isolation check of a pushed run repository via the GitHub CLI."""
    p = json.loads(Path(plan_path).read_text(encoding="utf-8"))
    repo = p["repository"]

    def api(endpoint):
        try:
            return json.loads(subprocess.run(["gh", "api", endpoint], check=True, capture_output=True,
                                             text=True, encoding="utf-8").stdout)
        except subprocess.CalledProcessError as error:
            raise BenchmarkError(f"gh api {endpoint} failed: {error.stderr.strip()}") from error

    info = api(f"repos/{repo}")
    branches = api(f"repos/{repo}/branches?per_page=100")
    trees = {b["name"]: api(f"repos/{repo}/git/trees/{b['commit']['sha']}?recursive=1") for b in branches}
    return check_remote_payload(info, branches, trees, p)
