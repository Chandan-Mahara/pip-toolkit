"""
common/safe_io.py — Self-healing, verified file writers.

We have had repeated write-corruption incidents (truncated JSON, NUL bytes) where a
file looked written but was silently invalid — a landmine that only surfaces when a
downstream tool fails to parse it. These helpers make writes safe by:

  1. Writing to a temporary file in the same directory, flushing + fsync'ing it.
  2. Reading the bytes back and VERIFYING them:
       - no NUL bytes (the classic truncation/corruption signature),
       - JSON actually parses / CSV actually re-reads with the expected row count.
  3. Only on success, atomically replacing the target (os.replace).
  4. Retrying the whole cycle if verification fails; raising if it never succeeds.

So a corrupt write self-heals (retry) instead of leaving an invalid file on disk.

All writers in the toolkit should go through write_json_verified / write_csv_verified
rather than calling json.dump / DataFrame.to_csv directly.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

logger = logging.getLogger("safe_io")

DEFAULT_RETRIES = 2


class WriteVerificationError(IOError):
    """Raised when a file cannot be written and verified after all retries."""


def _verify_json_bytes(raw: bytes) -> tuple[bool, str]:
    if b"\x00" in raw:
        return False, "contains NUL byte(s)"
    if not raw.strip():
        return False, "file is empty"
    try:
        json.loads(raw.decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return False, f"does not parse as JSON ({type(exc).__name__}: {exc})"
    return True, ""


def _tmp_path(path: Path) -> Path:
    return path.with_name(f".{path.name}.tmp{os.getpid()}")


def write_json_verified(obj, path: str | Path, *, retries: int = DEFAULT_RETRIES,
                        **dump_kwargs) -> Path:
    """Write obj as JSON, verify it parses with no NUL bytes, atomically replace.

    Retries the full write+verify cycle on failure; raises WriteVerificationError
    if it never produces a valid file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    dump_kwargs.setdefault("indent", 2)
    dump_kwargs.setdefault("default", str)

    last_reason = "unknown"
    for attempt in range(1, retries + 2):
        tmp = _tmp_path(path)
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(obj, f, **dump_kwargs)
                f.flush()
                os.fsync(f.fileno())
            ok, reason = _verify_json_bytes(tmp.read_bytes())
            if not ok:
                last_reason = reason
                logger.warning("JSON write verify failed for %s (attempt %d/%d): %s",
                               path, attempt, retries + 1, reason)
                tmp.unlink(missing_ok=True)
                continue
            os.replace(tmp, path)
            # Re-verify the final file after the atomic replace.
            ok2, reason2 = _verify_json_bytes(path.read_bytes())
            if ok2:
                return path
            last_reason = f"post-replace: {reason2}"
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    raise WriteVerificationError(
        f"Failed to write valid JSON to {path} after {retries + 1} attempts "
        f"(last reason: {last_reason})"
    )


def _verify_xml_bytes(raw: bytes) -> tuple[bool, str]:
    if b"\x00" in raw:
        return False, "contains NUL byte(s)"
    if not raw.strip():
        return False, "file is empty"
    import xml.etree.ElementTree as ET
    try:
        ET.fromstring(raw)
    except Exception as exc:  # noqa: BLE001
        return False, f"is not well-formed XML ({type(exc).__name__}: {exc})"
    return True, ""


def write_text_verified(text: str, path: str | Path, *, retries: int = DEFAULT_RETRIES,
                        encoding: str = "utf-8", validate_xml: bool = False,
                        min_bytes: int = 1) -> Path:
    """Write text, verify (no NUL bytes, non-empty, optionally well-formed XML),
    atomically replace. Retries on failure; raises on permanent failure.

    Use validate_xml=True for .xml files so a truncated XML self-heals.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)

    last_reason = "unknown"
    for attempt in range(1, retries + 2):
        tmp = _tmp_path(path)
        try:
            with open(tmp, "w", encoding=encoding) as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            raw = tmp.read_bytes()
            if validate_xml:
                ok, reason = _verify_xml_bytes(raw)
            elif b"\x00" in raw:
                ok, reason = False, "contains NUL byte(s)"
            elif len(raw) < min_bytes:
                ok, reason = False, f"too small ({len(raw)} < {min_bytes} bytes)"
            else:
                ok, reason = True, ""
            if not ok:
                last_reason = reason
                logger.warning("Text write verify failed for %s (attempt %d/%d): %s",
                               path, attempt, retries + 1, reason)
                tmp.unlink(missing_ok=True)
                continue
            os.replace(tmp, path)
            if b"\x00" in path.read_bytes():
                last_reason = "post-replace: NUL byte(s)"
                continue
            return path
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    raise WriteVerificationError(
        f"Failed to write valid text to {path} after {retries + 1} attempts "
        f"(last reason: {last_reason})"
    )


def write_csv_verified(df, path: str | Path, *, retries: int = DEFAULT_RETRIES,
                       **to_csv_kwargs) -> Path:
    """Write a DataFrame to CSV, verify it re-reads with no NUL bytes and the right
    row count, atomically replace. Retries on failure; raises on permanent failure.
    """
    import pandas as pd

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    to_csv_kwargs.setdefault("index", False)
    expected_rows = len(df)

    last_reason = "unknown"
    for attempt in range(1, retries + 2):
        tmp = _tmp_path(path)
        try:
            df.to_csv(tmp, **to_csv_kwargs)
            raw = tmp.read_bytes()
            if b"\x00" in raw:
                last_reason = "contains NUL byte(s)"
            elif not raw.strip():
                last_reason = "file is empty"
            else:
                try:
                    back = pd.read_csv(tmp)
                    if len(back) != expected_rows:
                        last_reason = (f"row count mismatch "
                                       f"(wrote {expected_rows}, read {len(back)})")
                    else:
                        os.replace(tmp, path)
                        # Re-verify after replace.
                        if b"\x00" in path.read_bytes():
                            last_reason = "post-replace: NUL byte(s)"
                        else:
                            return path
                except Exception as exc:  # noqa: BLE001
                    last_reason = f"does not re-read as CSV ({type(exc).__name__}: {exc})"
            logger.warning("CSV write verify failed for %s (attempt %d/%d): %s",
                           path, attempt, retries + 1, last_reason)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
    raise WriteVerificationError(
        f"Failed to write valid CSV to {path} after {retries + 1} attempts "
        f"(last reason: {last_reason})"
    )
