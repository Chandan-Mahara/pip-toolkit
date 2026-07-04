"""
DPDP / §4 regression guard: no client PII (party names, GSTINs) in logs.

Covers common.pii.mask_pii and asserts the extractor's dedup / DQ-4 log path emits
masked identifiers, never the readable party name.
"""

import logging

import pytest

from common.pii import mask_pii
from extractor import data_extractor as dx


class TestMaskPii:
    def test_masks_name_keeps_shape(self):
        m = mask_pii("Tata Steel")
        assert "Tata Steel" not in m
        assert m.startswith("T") and m.endswith(")") and "len 10" in m

    def test_none_and_blank(self):
        assert mask_pii(None) == "<none>"
        assert mask_pii("   ") == "<blank>"

    def test_short_value(self):
        assert mask_pii("AB").startswith("A")
        assert "AB" not in mask_pii("AB")

    def test_non_string(self):
        # Amounts / numbers coerced and masked, never emitted whole.
        assert "1234567" not in mask_pii(1234567)


class TestExtractorDoesNotLogRawNames:
    def test_dedup_logs_are_masked(self, caplog):
        ledger_names = ["Tata Steel"]
        raw_names = {"TATA STEEL LTD", "Tata Steel Industries"}
        with caplog.at_level(logging.INFO, logger="pip.extractor"):
            name_map, _ = dx.build_canonical_name_map(ledger_names, raw_names)
        # The merge must have happened (business behaviour unchanged)...
        assert name_map  # at least one variant mapped to canonical
        # ...but the readable raw names must NOT appear in the log stream.
        assert "TATA STEEL LTD" not in caplog.text
        assert "Tata Steel Industries" not in caplog.text
        # A masked marker should be present instead.
        assert "len " in caplog.text
