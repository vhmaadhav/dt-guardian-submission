"""Unit tests for shared experiment utilities in :mod:`dtg.experiments._common`."""

from __future__ import annotations

import hashlib
import math

from dtg.experiments import _common as C
from dtg.experiments import economics as E
from dtg.experiments import headline as H
from dtg.experiments import montecarlo as MC
from dtg.experiments import sweep as S
from dtg.experiments import tuning as T
from dtg.experiments.version import RESULTS_VERSION


def test_cell_text_formatting():
    assert C.cell_text(True) == "True"
    assert C.cell_text(False) == "False"
    assert C.cell_text(math.nan) == ""
    assert C.cell_text(1.5) == repr(1.5)
    assert C.cell_text(None) == ""
    assert C.cell_text("dt_guardian") == "dt_guardian"


def test_csv_text_uses_lf_line_endings():
    rendered = C.csv_text(["col_a", "col_b", "col_c"], [[True, math.nan, 3.25], ["x", None, 4]])
    assert "\r" not in rendered
    assert rendered == "col_a,col_b,col_c\nTrue,,3.25\nx,,4\n"


def test_text_sha256_and_package_version():
    sample = "hello-dtg"
    assert C.text_sha256(sample) == hashlib.sha256(sample.encode("utf-8")).hexdigest()
    assert C.package_version("pytest") != "not installed"
    assert C.package_version("definitely-not-a-real-dtg-package-xyz") == "not installed"


def test_release_version_from_sources():
    assert C.release_version_from_sources(()) is None
    assert C.release_version_from_sources(({"results_version": RESULTS_VERSION},)) == RESULTS_VERSION
    assert (
        C.release_version_from_sources(
            ({"results_version": RESULTS_VERSION}, {"results_version": "results-v1"})
        )
        is None
    )
    assert C.release_version_from_sources(({}, {"results_version": RESULTS_VERSION})) is None


def test_module_aliases_point_to_shared_helpers():
    assert H.THREAD_ENV is C.THREAD_ENV
    assert H._csv is C.csv_text
    assert H._version is C.package_version
    assert H._text_sha256 is C.text_sha256
    assert S.THREAD_ENV is C.THREAD_ENV
    assert S._csv is C.csv_text
    assert S._text_sha256 is C.text_sha256
    assert MC._csv is C.csv_text
    assert MC._text_sha256 is C.text_sha256
    assert T._version is C.package_version
    assert E.release_version_from_sources is C.release_version_from_sources
    assert E._text_sha256 is C.text_sha256


def test_count_fallback_events_handles_direct_and_escalation():
    class Ev:
        def __init__(self, kind, payload, t=None):
            self.type = kind
            self.payload = payload
            self.t = t

    events = [
        Ev("ACTION", {"load_id": "EV-1"}, t=0),
        Ev("OPTIMISER_FALLBACK", {"reason": "runner"}, t=1),
        Ev("ESCALATION", {"code": "OPTIMISER_FALLBACK", "reason": "solver node budget"}, t=2),
        Ev("ESCALATION", {"code": "INSUFFICIENT_FLEX", "reason": "headroom"}, t=3),
        Ev("ESCALATION", "not-a-mapping", t=4),
    ]
    assert C.count_fallback_events(events) == 2
    assert C.count_fallback_events(()) == 0

    paired_and_ignored = [
        Ev("OPTIMISER_FALLBACK", {"injected": True, "ignored": False}, t=10),
        Ev("ESCALATION", {"code": "OPTIMISER_FALLBACK", "message": "injected"}, t=10),
        Ev("OPTIMISER_FALLBACK", {"injected": True, "ignored": True}, t=11),
        Ev("OPTIMISER_FALLBACK", {"injected": False, "ignored": False}, t=12),
    ]
    assert C.count_fallback_events(paired_and_ignored) == 2
