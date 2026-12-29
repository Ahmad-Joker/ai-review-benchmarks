"""Load and validate experiment/manifest.json: pinned cases, context conditions and providers.

The manifest is the reviewer-independent definition of *what* is reviewed. It holds no
expected findings (those live in private/expected.json), so it is safe to show anyone,
but it is still never pushed into a repository a reviewer can read.
"""

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .store import BenchmarkError, canonical_json, read_json, sha256_file_text, sha256_text

SHA_RE = re.compile(r"[0-9a-f]{40}")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,40}")
ORIGINS = {"official", "held-out"}


@dataclass(frozen=True)
class Case:
    id: str
    origin: str
    source: str
    title_sha256: str
    body_sha256: str
    base_ref: str
    base_sha: str
    head_ref: str
    head_sha: str
    changed_files: tuple
    diff_sha256: str
    conditions: tuple
    snapshot: str | None = None
    snapshot_sha256: str | None = None

    @property
    def revision(self) -> str:
        """Case revision identity: the pinned head commit."""
        return self.head_sha


@dataclass(frozen=True)
class Manifest:
    root: Path
    upstream: dict
    conditions: dict
    providers: dict
    cases: dict = field(default_factory=dict)
    review_window_minutes: int = 120

    def case(self, case_id: str) -> Case:
        if case_id not in self.cases:
            raise BenchmarkError(f"unknown case {case_id!r}; known: {', '.join(self.cases)}")
        return self.cases[case_id]

    def provider(self, name: str) -> dict:
        if name not in self.providers:
            raise BenchmarkError(f"unknown provider {name!r}; add it to experiment/manifest.json first "
                                 f"(known: {', '.join(self.providers)})")
        return self.providers[name]

    def check_condition(self, case: Case, condition: str) -> None:
        if condition not in self.conditions:
            raise BenchmarkError(f"unknown context condition {condition!r}; known: {', '.join(self.conditions)}")
        if condition not in case.conditions:
            raise BenchmarkError(f"case {case.id} is not defined for condition {condition!r} "
                                 f"(allowed: {', '.join(case.conditions)})")


def manifest_path(root: Path) -> Path:
    return Path(root) / "experiment" / "manifest.json"


def _require(obj, key, where, kind=str):
    if key not in obj or obj[key] in (None, ""):
        raise BenchmarkError(f"{where}: missing required field {key!r}")
    if not isinstance(obj[key], kind):
        raise BenchmarkError(f"{where}: field {key!r} must be {kind.__name__}")
    return obj[key]


def parse(data: dict, root: Path) -> Manifest:
    """Structural validation only: no git or filesystem access beyond what is passed in."""
    if data.get("schema") != 1:
        raise BenchmarkError("manifest: unsupported or missing schema (expected 1)")
    upstream = _require(data, "upstream", "manifest", dict)
    base_sha = _require(upstream, "base_sha", "manifest.upstream")
    if not SHA_RE.fullmatch(base_sha):
        raise BenchmarkError("manifest.upstream.base_sha must be a full 40-character commit SHA")
    conditions = _require(data, "conditions", "manifest", dict)
    providers = _require(data, "providers", "manifest", dict)
    for name, provider in providers.items():
        if not ID_RE.fullmatch(name):
            raise BenchmarkError(f"provider name {name!r} must be a short identifier")
        if not isinstance(provider.get("github_logins", []), list):
            raise BenchmarkError(f"provider {name}: github_logins must be a list")
    cases = {}
    for i, raw in enumerate(_require(data, "cases", "manifest", list)):
        where = f"manifest.cases[{i}]"
        case_id = _require(raw, "id", where)
        where = f"case {case_id}"
        if case_id in cases:
            raise BenchmarkError(f"duplicate case id {case_id!r}")
        for key in ("base_sha", "head_sha"):
            if not SHA_RE.fullmatch(_require(raw, key, where)):
                raise BenchmarkError(f"{where}: {key} must be a full 40-character commit SHA")
        if raw["base_sha"] == raw["head_sha"]:
            raise BenchmarkError(f"{where}: base_sha and head_sha are identical")
        if raw["base_sha"] != base_sha:
            raise BenchmarkError(f"{where}: base_sha differs from manifest.upstream.base_sha; "
                                 "all cases must share one baseline")
        if raw.get("origin") not in ORIGINS:
            raise BenchmarkError(f"{where}: origin must be one of {sorted(ORIGINS)}")
        conds = _require(raw, "conditions", where, list)
        if not conds:
            raise BenchmarkError(f"{where}: at least one context condition is required")
        for cond in conds:
            if cond not in conditions:
                raise BenchmarkError(f"{where}: unknown condition {cond!r}")
            if conditions[cond].get("requires_snapshot") and not raw.get("snapshot"):
                raise BenchmarkError(f"{where}: condition {cond!r} requires a snapshot but the case has none")
        if bool(raw.get("snapshot")) != bool(raw.get("snapshot_sha256")):
            raise BenchmarkError(f"{where}: snapshot and snapshot_sha256 must be given together")
        cases[case_id] = Case(
            id=case_id, origin=raw["origin"], source=_require(raw, "source", where),
            title_sha256=_require(raw, "title_sha256", where), body_sha256=_require(raw, "body_sha256", where),
            base_ref=_require(raw, "base_ref", where), base_sha=raw["base_sha"],
            head_ref=_require(raw, "head_ref", where), head_sha=raw["head_sha"],
            changed_files=tuple(_require(raw, "changed_files", where, list)),
            diff_sha256=_require(raw, "diff_sha256", where), conditions=tuple(conds),
            snapshot=raw.get("snapshot"), snapshot_sha256=raw.get("snapshot_sha256"),
        )
    window = data.get("review_window_minutes", 120)
    if not isinstance(window, int) or window <= 0:
        raise BenchmarkError("manifest: review_window_minutes must be a positive integer")
    return Manifest(Path(root), upstream, conditions, providers, cases, window)


def load(root: Path) -> Manifest:
    path = manifest_path(root)
    if not path.exists():
        raise BenchmarkError(f"manifest not found: {path}")
    return parse(read_json(path), root)


def git(root: Path, *args, env=None) -> str:
    try:
        return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True,
                              text=True, encoding="utf-8", env=env).stdout
    except subprocess.CalledProcessError as error:
        raise BenchmarkError(f"git {' '.join(args)} failed: {error.stderr.strip()}") from error


def diff_fingerprint(root: Path, base: str, head: str) -> tuple[str, list]:
    diff = git(root, "diff", "--no-color", "--no-ext-diff", "--full-index", base, head)
    names = git(root, "diff", "--name-only", base, head).split()
    return sha256_text(diff), sorted(names)


FROZEN_MANIFEST = "experiment/manifest.json"


def frozen_digest(root: Path, rel: str) -> str:
    """Hash of a frozen file. For the manifest, the providers section is excluded: bot logins
    and settings are recorded at installation, which PROTOCOL.md section 6 plans for; the case
    pins, conditions and review window stay frozen."""
    path = Path(root) / rel
    if rel == FROZEN_MANIFEST:
        data = read_json(path)
        data.pop("providers", None)
        return sha256_text(canonical_json(data))
    return sha256_file_text(path)


def withheld_files(root: Path) -> dict:
    """Files left out of the public repository until the measured reviews finish, with the
    SHA-256 published as a commitment (experiment/withheld.json). Absent withheld files are
    not a freeze violation; present ones are checked like any frozen file."""
    path = Path(root) / "experiment" / "withheld.json"
    return read_json(path).get("files", {}) if path.exists() else {}


def check_freeze(root: Path) -> list[str]:
    """Compare frozen inputs with the hashes recorded in experiment/freeze.json."""
    path = Path(root) / "experiment" / "freeze.json"
    if not path.exists():
        return []
    freeze = read_json(path)
    withheld = withheld_files(root)
    problems = []
    for rel, digest in sorted(freeze.get("files", {}).items()):
        f = Path(root) / rel
        if not f.exists():
            if withheld.get(rel) != digest:
                problems.append(f"frozen file missing: {rel}")
        elif frozen_digest(root, rel) != digest:
            problems.append(f"frozen file changed after the freeze: {rel} (record a protocol amendment "
                            "in PROTOCOL.md and update experiment/freeze.json)")
    return problems


def verify_against_git(manifest: Manifest) -> list[str]:
    """Check every pin against the repository. Returns a list of problems (empty = valid)."""
    root, problems = manifest.root, []
    for case in manifest.cases.values():
        where = f"case {case.id}"
        try:
            for sha in (case.base_sha, case.head_sha):
                git(root, "cat-file", "-e", f"{sha}^{{commit}}")
        except BenchmarkError:
            problems.append(f"{where}: pinned commit missing locally (run: git fetch upstream "
                            f"'+refs/heads/pilot/*:refs/remotes/upstream/pilot/*')")
            continue
        parent = git(root, "rev-parse", f"{case.head_sha}^").strip()
        if parent != case.base_sha:
            problems.append(f"{where}: head's parent is {parent[:12]}, expected base {case.base_sha[:12]}")
        digest, names = diff_fingerprint(root, case.base_sha, case.head_sha)
        if digest != case.diff_sha256:
            problems.append(f"{where}: diff fingerprint changed ({digest[:12]} != {case.diff_sha256[:12]})")
        if names != sorted(case.changed_files):
            problems.append(f"{where}: changed files {names} != manifest {list(case.changed_files)}")
        src = root / case.source
        for name, expected in (("title.txt", case.title_sha256), ("body.md", case.body_sha256)):
            if not (src / name).exists():
                problems.append(f"{where}: missing {case.source}/{name}")
            elif sha256_file_text(src / name) != expected:
                problems.append(f"{where}: {case.source}/{name} differs from the pinned hash")
        if case.snapshot:
            snap = root / case.snapshot
            if not snap.exists() or sha256_file_text(snap) != case.snapshot_sha256:
                problems.append(f"{where}: snapshot {case.snapshot} missing or changed")
    return problems
