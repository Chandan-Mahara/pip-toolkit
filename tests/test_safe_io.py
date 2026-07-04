"""
Tests for common/safe_io.py — the self-healing verified writers.

These guard against the repeated write-corruption incidents (truncated JSON, NUL
bytes) by verifying every write reads back valid, retrying on failure, and raising
if a valid file can never be produced.
"""

import json

import pandas as pd
import pytest

from common import safe_io
from common.safe_io import (
    write_json_verified, write_csv_verified, write_text_verified,
    WriteVerificationError, _verify_json_bytes, _verify_xml_bytes,
)


class TestVerifyHelpers:
    def test_json_rejects_nul(self):
        ok, reason = _verify_json_bytes(b'{"a": 1}\x00')
        assert not ok and "NUL" in reason

    def test_json_rejects_truncated(self):
        ok, reason = _verify_json_bytes(b'{"a": 1, "b":')  # truncated mid-value
        assert not ok and "JSON" in reason

    def test_json_rejects_empty(self):
        ok, reason = _verify_json_bytes(b"   ")
        assert not ok and "empty" in reason

    def test_json_accepts_valid(self):
        ok, _ = _verify_json_bytes(b'{"a": [1, 2, 3]}')
        assert ok

    def test_xml_rejects_malformed(self):
        ok, reason = _verify_xml_bytes(b"<root><a></root>")
        assert not ok and "XML" in reason

    def test_xml_accepts_valid(self):
        ok, _ = _verify_xml_bytes(b"<root><a>1</a></root>")
        assert ok


class TestWriteJsonVerified:
    def test_writes_and_parses(self, tmp_path):
        obj = {"x": 1, "y": [1, 2, {"z": "₹"}]}
        out = tmp_path / "sub" / "data.json"
        write_json_verified(obj, out)
        assert json.loads(out.read_text(encoding="utf-8")) == obj

    def test_no_leftover_tmp_files(self, tmp_path):
        write_json_verified({"a": 1}, tmp_path / "f.json")
        assert list(tmp_path.glob(".*tmp*")) == []

    def test_overwrites_existing(self, tmp_path):
        out = tmp_path / "f.json"
        write_json_verified({"v": 1}, out)
        write_json_verified({"v": 2}, out)
        assert json.loads(out.read_text())["v"] == 2


class TestWriteCsvVerified:
    def test_writes_and_rereads(self, tmp_path):
        df = pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]})
        out = tmp_path / "d.csv"
        write_csv_verified(df, out)
        back = pd.read_csv(out)
        assert len(back) == 3
        assert list(back.columns) == ["a", "b"]

    def test_empty_dataframe_header_only(self, tmp_path):
        df = pd.DataFrame(columns=["a", "b", "c"])
        out = tmp_path / "empty.csv"
        write_csv_verified(df, out)
        back = pd.read_csv(out)
        assert len(back) == 0
        assert list(back.columns) == ["a", "b", "c"]


class TestWriteTextVerified:
    def test_xml_validation(self, tmp_path):
        out = tmp_path / "f.xml"
        write_text_verified("<root><a>1</a></root>", out, validate_xml=True)
        assert out.read_text().startswith("<root>")

    def test_xml_validation_rejects_then_raises(self, tmp_path):
        with pytest.raises(WriteVerificationError):
            write_text_verified("<root><a></root>", tmp_path / "bad.xml",
                                validate_xml=True, retries=1)


class TestSelfHealing:
    def test_retries_then_succeeds(self, tmp_path, monkeypatch):
        """First verify attempt fails, second succeeds → file ends up valid."""
        calls = {"n": 0}
        real = safe_io._verify_json_bytes

        def flaky(raw):
            calls["n"] += 1
            if calls["n"] == 1:
                return False, "injected transient failure"
            return real(raw)

        monkeypatch.setattr(safe_io, "_verify_json_bytes", flaky)
        out = tmp_path / "heal.json"
        write_json_verified({"ok": True}, out, retries=2)
        assert calls["n"] >= 2                     # retried
        assert json.loads(out.read_text())["ok"]   # valid on disk

    def test_raises_after_exhausting_retries(self, tmp_path, monkeypatch):
        monkeypatch.setattr(safe_io, "_verify_json_bytes",
                            lambda raw: (False, "always fails"))
        with pytest.raises(WriteVerificationError):
            write_json_verified({"a": 1}, tmp_path / "never.json", retries=2)
        # No corrupt file and no leftover temp files left behind.
        assert not (tmp_path / "never.json").exists()
        assert list(tmp_path.glob(".*tmp*")) == []
