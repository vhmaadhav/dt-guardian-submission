"""Money-flow diagram (#181): data integrity, determinism and the committed-SVG check.

Loads ``scripts/gen_money_flows.py`` as a module and renders into a temp dir. No simulation, no network.
The diagram is PROPOSED: the tests check structure and wording, not any amount.
"""

from __future__ import annotations

import html
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "gen_money_flows.py"
COMMITTED_DIR = REPO / "docs" / "submission" / "assets"


@pytest.fixture(scope="module")
def mf():
    spec = importlib.util.spec_from_file_location("gen_money_flows", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def rendered(mf, tmp_path_factory):
    out = tmp_path_factory.mktemp("money_flows")
    mf.render(out)
    return out


def test_render_writes_svg_and_png(rendered):
    assert (rendered / "money-flows.svg").stat().st_size > 0
    assert (rendered / "money-flows.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def test_svg_names_every_actor_and_says_proposed(mf, rendered):
    svg = (rendered / "money-flows.svg").read_text(encoding="utf-8")
    assert svg.lstrip().startswith("<?xml") or "<svg" in svg
    assert "PROPOSED" in svg
    for label, _ in mf.ACTORS.values():
        distinctive = html.escape(label.split("\n")[0], quote=False)
        assert distinctive in svg, distinctive


def test_actor_labels_contain_distinctive_words(mf):
    words = {
        "funder": "RDSS",
        "discom": "DISCOM",
        "integrator": "Software integrator",
        "shg": "SHG",
        "controller": "Edge controller",
        "yard": "yard operator",
        "households": "Households",
        "anchor": "Critical-bus anchor",
        "resilience": "Resilience asset owner",
    }
    assert set(words) == set(mf.ACTORS)
    for key, word in words.items():
        assert word in mf.ACTORS[key][0], key


def test_title_and_footer_say_proposed(mf):
    assert "PROPOSED" in mf.TITLE
    assert "PROPOSED" in mf.FOOTER


def test_two_renders_are_byte_identical(mf, tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    mf.render(a)
    mf.render(b)
    assert (a / "money-flows.svg").read_bytes() == (b / "money-flows.svg").read_bytes()


def test_every_flow_endpoint_is_an_actor(mf):
    for src, dst, _, _ in mf.FLOWS:
        assert src in mf.ACTORS, src
        assert dst in mf.ACTORS, dst


def test_every_kind_is_known(mf):
    assert {kind for *_, kind, _ in mf.FLOWS} <= {"money", "ownership", "data", "energy"}
    assert set(mf.KINDS) == {"money", "ownership", "data", "energy"}


def test_money_flow_rows_all_have_a_label(mf):
    money = [label for _, _, kind, label in mf.FLOWS if kind == "money"]
    assert len(money) == 7
    assert all(label.strip() for label in money)


def test_check_mode_matches_committed_svg(mf):
    # A fresh render must be byte-identical to the committed asset, but only under the matplotlib that
    # rendered it: matplotlib is unpinned and its version is written into the SVG, so another version
    # (e.g. on CI) would differ for reasons unrelated to the diagram. Determinism is tested above anyway.
    import re

    import matplotlib

    svg = (COMMITTED_DIR / mf.SVG_NAME).read_text(encoding="utf-8")
    found = re.search(r"Matplotlib v([0-9][0-9.]*)", svg)
    if found is None or found.group(1) != matplotlib.__version__:
        pytest.skip("committed SVG was rendered with a different matplotlib version")
    assert mf.check(COMMITTED_DIR) == 0


def test_committed_layout_has_no_overlaps(mf):
    import matplotlib.pyplot as plt

    fig = mf.draw()
    try:
        assert mf.find_overlaps(fig) == []
    finally:
        plt.close(fig)
