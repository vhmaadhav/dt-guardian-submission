"""The resident view and operator exceptions must agree with the paired simulation."""

import csv
import json

import pytest

from dtg.dashboard.build import build_water_dashboard
from dtg.simulator.water import WaterState, service_config


@pytest.fixture
def study(tmp_path):
    cfg = service_config()
    pairs = []
    with (tmp_path / "decision_log.jsonl").open("w") as log:
        for arm in ("C", "D"):
            state = WaterState(cfg["profiles"]["short"], cfg)
            key = dict(
                week=1, profile="short", solar="actual", allowance=0.8, controller=arm, inputs_sha256="a" * 64
            )
            for slot in range(96):
                start = state.stock.copy()
                on = [0] if slot == 35 else []
                veto = [1] if slot == 36 else []
                short = state.advance(slot, [0.25 if i in on else 0 for i in range(4)])
                tick = dict(
                    **key,
                    timestamp=f"2024-04-01T{slot // 4:02}:{slot % 4 * 15:02}:00+05:30",
                    kva=123.45,
                    grid=True,
                    fixed_infeasible=slot == 0,
                    stock_start=start,
                    stock_end=state.stock,
                    requested=on + veto,
                    on=on,
                    vetoed=veto,
                    short_h=short,
                    due=[i for i, t in enumerate(state.times) if slot in t],
                )
                log.write(json.dumps(tick) + "\n")
            pairs.append(
                dict(**key, status="ok", **state.summary(), peak_kva=123.45, fixed_infeasible_steps=1)
            )
    with (tmp_path / "pairs.csv").open("w") as out:
        writer = csv.DictWriter(out, fieldnames=list(pairs[0]))
        writer.writeheader()
        writer.writerows(pairs)
    return tmp_path


def test_offline_replay(study):
    page = build_water_dashboard(study)
    assert build_water_dashboard(study) == page
    assert "https://" not in page and "http://" not in page
    for label in (
        "गली",
        "17:30",
        "1.75 h short",
        "0.25 / 4 h",
        "09:00",
        "Veto",
        "SMS",
        "123.45 kVA",
        "2024-04-01",
        'id="arm"',
        'id="day"',
        'aria-live="polite"',
    ):
        assert label in page


@pytest.mark.parametrize(
    "filename,old,new",
    [
        ("decision_log.jsonl", "a" * 64, "b" * 64),
        ("decision_log.jsonl", "00:15:00", "00:30:00"),
        ("decision_log.jsonl", '"on": [0]', '"on": []'),
        ("pairs.csv", "123.45", "99.99"),
    ],
)
def test_reject_drift(study, filename, old, new):
    path = study / filename
    path.write_text(path.read_text().replace(old, new, 1))
    with pytest.raises(ValueError):
        build_water_dashboard(study)


def test_midday_breaks_sort_chronologically():
    from dtg.dashboard.water import _ranges

    assert _ranges(set(range(30, 38)) | set(range(70, 74))) == "07:30–09:30, 17:30–18:30"
    assert _ranges({0, 95}) == "00:00–00:15, 23:45–24:00"


def test_day_totals(study):
    page = build_water_dashboard(study)
    assert "0.25 / 16 h" in page and "7.75 h short" in page
    assert "8 h</td></tr></tfoot>" in page


def test_daily_runtime_gap_and_veto_count(study):
    page = build_water_dashboard(study)
    assert "Runtime gap · शेष घंटे" in page and "15.75 h" in page
    assert "Operator vetoes · संचालक की रोक" in page
    assert "1 pump interval" in page


def test_fixed_failure_tampering(study):
    path = study / "decision_log.jsonl"
    data = path.read_text()
    index = data.index('"controller": "D"')
    path.write_text(
        data[:index] + data[index:].replace('"fixed_infeasible": true', '"fixed_infeasible": false', 1)
    )
    with pytest.raises(ValueError):
        build_water_dashboard(study)


def test_operator_decisions_are_local_and_separate_from_resident_sms(study):
    page = build_water_dashboard(study)
    assert 'id="decision"' in page and 'id="resolve" disabled' in page
    assert "Veto next shift" in page and "जाँच" in page
    assert "pending.delete" in page
    assert "Recorded deliveries stay unchanged" in page


def test_show_all_weeks_and_reject_unrelated_score_tampering(study):
    import hashlib

    pairs = study / "pairs.csv"
    checksum = hashlib.sha256(pairs.read_bytes()).hexdigest()
    (study / "manifest.json").write_text(json.dumps({"outputs": {"pairs.csv": checksum}}))
    page = build_water_dashboard(study)
    assert "All weeks" in page and "missed / 8" in page
    pairs.write_bytes(pairs.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="checksum"):
        build_water_dashboard(study)


def _embedded(page):
    return json.loads(page.split('<script type="application/json" id="data">')[1].split("</script>")[0])


def test_recorded_trace_and_filter_payload(study):
    page = build_water_dashboard(study)
    replay = _embedded(page)
    assert "default-src 'none'" in page
    assert replay["evidence"] is None
    assert set(replay["trace"]) == {"C-0", "D-0"}
    for trace in replay["trace"].values():
        assert len(trace["stock"]) == 97
        assert trace["stock"][0] == [2] * 4 and trace["stock"][-1] == [0] * 4
        assert trace["on"][35] == [0] and trace["on"][36] == []
        assert trace["due"][30] == [0] and trace["short"][70] == 1.75
        assert trace["pumped"] == 0.25 and trace["delivered"] == 8.25
    assert replay["cases"][0]["policies"]["D"] == [4, 8, 8]


def test_match_each_policy_within_case_before_filtering(study):
    from dtg.dashboard.water import _comparison

    with (study / "pairs.csv").open() as f:
        rows = list(csv.DictReader(f))
    assert _comparison(rows + [dict(rows[0], solar="smooth")]) == _comparison(rows)
    with pytest.raises(ValueError, match="unmatched"):
        _comparison([rows[0], dict(rows[1], week="2")])
    with pytest.raises(ValueError, match="unmatched policy inputs"):
        _comparison([rows[0], dict(rows[1], inputs_sha256="b" * 64)])
    with pytest.raises(ValueError, match="invalid policy outcome"):
        _comparison([rows[0], dict(rows[1], misses="9")])
    with pytest.raises(ValueError, match="duplicate"):
        _comparison(rows + [rows[1]])
    with pytest.raises(ValueError, match="denominators"):
        _comparison([rows[0], dict(rows[1], windows="9")])


def test_primary_summary_must_be_verified(study):
    import hashlib

    score = study / "scores.json"
    score.write_text(json.dumps({"actual": {"candidate": "D", "rival": "C", "misses": [0, 0]}}))
    manifest = {
        "split": "evaluation",
        "outputs": {score.name: hashlib.sha256(score.read_bytes()).hexdigest()},
    }
    (study / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="differs"):
        build_water_dashboard(study)
    score.write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        build_water_dashboard(study)


def test_evaluation_only_meter_gain():
    from dtg.config import repo_root

    replay = _embedded(build_water_dashboard(repo_root() / "results/service_v1"))
    assert len(replay["trace"]) == 14
    assert len(replay["cases"]) == 104
    assert replay["evidence"]["passed"] is False
    gains = [c for c in replay["cases"] if c["policies"]["D"][0] < c["policies"]["C"][0]]
    assert [(c["week"], c["profile"], c["cap"]) for c in gains] == [(4, "short", "0.9")]
    for arm, misses, depleted in [("B", 540, 32), ("C", 69, 44), ("D", 68, 61)]:
        rows = [c["policies"][arm] for c in replay["cases"]]
        assert sum(r[0] for r in rows) == misses
        assert sum(r[1] for r in rows) == 5824
        assert sum(r[2] > 0 for r in rows) == depleted
