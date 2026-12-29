"""Raw evidence store: evidence/raw/<attempt_id>/.

Import order, chosen so an interruption at any point can be resumed by re-running the
same command:

1. The source payload is saved first, unmodified, as ``payload-<sha12>.json``. The name is
   the content hash, so saving the same payload twice writes one file.
2. Each item is written atomically as ``<source>-<source_id>.json``. An item that already
   exists with identical content is skipped (duplicate delivery or re-import). If the
   provider later edited the comment, the new text is stored as ``...v2.json`` and marked
   ``supersedes``; the first captured version stays the scored first response.
3. Items created after the attempt's review deadline are stored with ``late: true`` and
   excluded from primary scoring.
"""

from pathlib import Path

from . import attempts as at
from . import manifest as mf
from .adapters import ADAPTERS
from .store import (BenchmarkError, atomic_write_json, canonical_json, exclusive, json_files,
                    read_json, sha256_text)

CONTENT_FIELDS = ("body", "author", "path", "line", "created_at", "state", "url")


def raw_dir(root: Path, aid: str) -> Path:
    return Path(root) / "evidence" / "raw" / aid


def load_items(root: Path, aid: str) -> list[dict]:
    return [read_json(p) for p in json_files(raw_dir(root, aid)) if not p.name.startswith("payload-")]


def raw_ids(root: Path, aid: str) -> set:
    return {item["raw_id"] for item in load_items(root, aid)}


def content_hash(item: dict) -> str:
    return sha256_text(canonical_json({k: item.get(k) for k in CONTENT_FIELDS}))


def import_payload(root: Path, aid: str, adapter_name: str, payload, collected_at: str | None = None) -> dict:
    at.Store(Path(root)).get(aid)
    with exclusive(at.lock_path(root, aid)):
        return _import(Path(root), aid, adapter_name, payload, collected_at)


def _import(root, aid, adapter_name, payload, collected_at):
    record = at.Store(root).get(aid)
    if record["state"] not in ("in_progress", "completed", "timed_out", "failed", "quota_limited"):
        raise BenchmarkError(f"{aid} is {record['state']}; start it (state in_progress) before importing feedback")
    manifest = mf.load(root)
    provider = manifest.provider(record["provider"])
    if adapter_name not in ADAPTERS:
        raise BenchmarkError(f"unknown adapter {adapter_name!r}; known: {', '.join(ADAPTERS)}")
    collected_at = collected_at or at.utcnow()
    directory = raw_dir(root, aid)

    payload_name = f"payload-{sha256_text(canonical_json(payload))[:12]}.json"
    payload_path = directory / payload_name
    if not payload_path.exists():
        atomic_write_json(payload_path, {"adapter": adapter_name, "collected_at": collected_at,
                                         "attempt_id": aid, "synthetic": record["synthetic"], "payload": payload})

    context = {"repo": (record.get("pr") or {}).get("repo"), "pr_number": (record.get("pr") or {}).get("number"),
               "logins": provider.get("github_logins", [])}
    deadline = (record.get("window") or {}).get("deadline")
    existing = {}
    for item in load_items(root, aid):
        existing.setdefault(item["base_id"], []).append(item)

    summary = {"new": 0, "duplicate": 0, "edited": 0, "late": 0, "payload": payload_name}
    for item in ADAPTERS[adapter_name].parse(payload, context):
        base_id = f"{item['source']}-{item['source_id']}"
        item.update(attempt_id=aid, provider=record["provider"], case_id=record["case_id"],
                    case_revision=record["case_revision"], condition=record["condition"],
                    synthetic=record["synthetic"], collected_at=collected_at, payload=payload_name,
                    base_id=base_id)
        item["content_sha256"] = content_hash(item)
        created = item.get("created_at")
        item["late"] = bool(deadline and created and at.parse_time(created) > at.parse_time(deadline))
        versions = sorted(existing.get(base_id, []), key=lambda x: x.get("version", 1))
        if any(v["content_sha256"] == item["content_sha256"] for v in versions):
            summary["duplicate"] += 1
            continue
        version = len(versions) + 1
        item["version"] = version
        item["raw_id"] = base_id if version == 1 else f"{base_id}.v{version}"
        if version > 1:
            item["supersedes"] = versions[-1]["raw_id"]
            summary["edited"] += 1
        else:
            summary["new"] += 1
        summary["late"] += item["late"]
        atomic_write_json(directory / f"{item['raw_id']}.json", item)
        existing.setdefault(base_id, []).append(item)
    return summary


def first_response_items(root: Path, aid: str) -> list[dict]:
    """Version-1, on-time items: the evidence used for primary scoring."""
    return sorted((i for i in load_items(root, aid) if i.get("version", 1) == 1 and not i.get("late")),
                  key=lambda i: (i.get("created_at") or "", i["raw_id"]))
