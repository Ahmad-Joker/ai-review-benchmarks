"""Small persistence helpers: canonical JSON, content hashes, atomic and write-once files.

Every file the benchmark writes goes through ``atomic_write_text``: the bytes are written
to a temporary file in the same directory, flushed to disk, then moved over the target
with ``os.replace``. A crash leaves either the old file or the new one, never half of
one. Leftover ``*.tmp`` files are ignored by every reader.
"""

import contextlib
import hashlib
import json
import os
import tempfile
from pathlib import Path


class BenchmarkError(Exception):
    """An error the CLI reports to the operator with exit code 2."""


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize_newlines(text: str) -> str:
    """Hash text files independently of Windows checkouts that convert LF to CRLF."""
    return text.replace("\r\n", "\n")


def sha256_file_text(path: Path) -> str:
    return sha256_text(normalize_newlines(Path(path).read_text(encoding="utf-8")))


def atomic_write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def atomic_write_json(path: Path, value) -> None:
    atomic_write_text(path, json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n")


def read_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise BenchmarkError(f"{path}: not valid JSON ({error})") from error


def write_once_json(path: Path, value) -> bool:
    """Write ``value`` unless the file exists. Returns True if written.

    Writing identical content again is a no-op (idempotent re-import). Writing
    different content to an existing path is refused: raw evidence is never overwritten.
    """
    path = Path(path)
    if path.exists():
        if canonical_json(read_json(path)) == canonical_json(value):
            return False
        raise BenchmarkError(f"refusing to overwrite existing evidence with different content: {path}")
    atomic_write_json(path, value)
    return True


@contextlib.contextmanager
def exclusive(lock_path: Path):
    """Hold a lock file while mutating one attempt, so two commands cannot interleave writes.

    O_CREAT|O_EXCL is atomic on local filesystems. A crash can leave the lock behind; the
    error names the file so the operator can delete it after checking nothing is running.
    """
    lock_path = Path(lock_path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as error:
        raise BenchmarkError(f"another command holds {lock_path}; if no benchmark command is running, "
                             "a crash left it behind and it is safe to delete") from error
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        try:
            os.unlink(lock_path)
        except FileNotFoundError:
            pass


def json_files(directory: Path):
    """Sorted JSON files in a directory, skipping temporary files from interrupted writes."""
    directory = Path(directory)
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.glob("*.json") if not p.name.startswith("."))
