"""Strict JSON and immutable output files for the case interchange format."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

MAX_BYTES = 16 * 1024 * 1024


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for key, value in pairs:
        if key in obj or not key.isascii():
            raise ValueError("duplicate or non-ASCII field name")
        obj[key] = value
    return obj


def bad_number(value: str) -> None:
    raise ValueError("case JSON admits integers only")


def read(path: Path) -> Any:
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("case input exceeds 16 MiB")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object,
                      parse_float=bad_number, parse_constant=bad_number)


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def digest(obj: Any) -> str:
    return "sha256:" + hashlib.sha256(canonical(obj)).hexdigest()


def publish(path: Path, data: bytes) -> None:
    """Atomically publish a new file without replacing an earlier writer's output."""
    if len(data) > MAX_BYTES:
        raise ValueError("output exceeds 16 MiB")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".flightrecord-", delete=False) as out:
        tmp = Path(out.name)
        try:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        except BaseException:
            out.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        if os.name == "nt":
            # Windows rename fails when the destination already exists.
            os.rename(tmp, path)
        else:
            os.link(tmp, path)
    except FileExistsError:
        raise FileExistsError(f"refusing to overwrite existing file: {path}") from None
    finally:
        tmp.unlink(missing_ok=True)
    if os.name == "posix":
        fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def write_json(path: Path, obj: Any) -> None:
    publish(path, canonical(obj) + b"\n")
