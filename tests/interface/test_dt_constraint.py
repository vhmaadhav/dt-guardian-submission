"""PROPOSED DT constraint message (B8): exporter output checked against the JSON Schema.

The fixture is a tiny hand-built run directory (synthetic values, four 15-minute steps), not a real run.
jsonschema is not a project dependency, so a small structural checker covers the schema keywords this
schema uses; a full Draft 2020-12 validation runs only when jsonschema happens to be installed.
"""

import copy
import csv
import hashlib
import json
import re

import pytest

from dtg.interface import constraint
from dtg.schema import TIMESERIES_COLUMNS

SCHEMA = json.loads(constraint.SCHEMA_PATH.read_text(encoding="utf-8"))
EXTRA_COLUMNS = ["unserved_kw", "bau_kva", "bau_p_kw", "ev_kw", "flex_kw", "solver_status"]
HEADER = list(TIMESERIES_COLUMNS) + EXTRA_COLUMNS
TYPES = {
    "object": dict,
    "array": list,
    "string": str,
    "boolean": bool,
    "null": type(None),
}


def _is_type(value, name):
    if name == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, TYPES[name])


def structural_errors(value, schema, root=SCHEMA, path="$"):
    """Errors for the keyword subset used by dt-constraint.schema.json (no external refs)."""
    if "$ref" in schema:
        ref = schema["$ref"]
        assert ref.startswith("#/"), f"only local refs are supported: {ref}"
        target = root
        for part in ref[2:].split("/"):
            target = target[part]
        errors = structural_errors(value, target, root, path)
        rest = {k: v for k, v in schema.items() if k != "$ref"}
        return errors + structural_errors(value, rest, root, path)
    errors = []
    if "type" in schema:
        names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
        if not any(_is_type(value, n) for n in names):
            return [f"{path}: {value!r} is not of type {names}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path}: {value!r} != const {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} not in {schema['enum']}")
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            errors.append(f"{path}: shorter than minLength")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: does not match {schema['pattern']}")
    if _is_type(value, "number"):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path}: not above exclusiveMinimum")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing required {key!r}")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in props:
                errors += structural_errors(item, props[key], root, f"{path}.{key}")
            elif extra is False:
                errors.append(f"{path}: unexpected property {key!r}")
            elif isinstance(extra, dict):
                errors += structural_errors(item, extra, root, f"{path}.{key}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{path}: fewer than minItems")
        if "items" in schema:
            for i, item in enumerate(value):
                errors += structural_errors(item, schema["items"], root, f"{path}[{i}]")
    return errors


def _row(t, **values):
    row = dict.fromkeys(HEADER, "")
    row.update(
        timestamp=t,
        ambient_c="38.0",
        dt_kva="150.0",
        top_oil_c="60.5",
        hot_spot_c="80.25",
        fc_p10_kva="140.0",
        fc_p50_kva="150.0",
        fc_p90_kva="165.0",
        supply_available="True",
        heat_alert="False",
        binding_constraint="none",
        solver_status="optimal",
    )
    row.update(values)
    return row


@pytest.fixture
def run_dir(tmp_path):
    """Four synthetic steps: two with a cap, one heat-alert step, one NaN-headroom outage step."""
    root = tmp_path / "20261106-000000-deadbeef"
    root.mkdir()
    rows = [
        _row("2025-05-15 18:00:00+05:30", headroom_kva="190.5", headroom_kva_applied="190.5"),
        _row(
            "2025-05-15 18:15:00+05:30",
            headroom_kva="185.0",
            headroom_kva_applied="166.5",
            heat_alert="True",
            binding_constraint="thermal",
            dt_kva="170.0",
        ),
        _row("2025-05-15 18:30:00+05:30", headroom_kva="nan", headroom_kva_applied=""),
        _row("2025-05-15 18:45:00+05:30", supply_available="False", top_oil_c="", hot_spot_c=""),
    ]
    with (root / "timeseries.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=HEADER)
        writer.writeheader()
        writer.writerows(rows)
    events = [
        {"t": "2025-05-15T18:00:00+05:30", "type": "BLOCK_START", "payload": {"synthetic_loads": True}},
        {"t": "2025-05-15T18:00:00+05:30", "type": "FORECAST", "payload": {"name": "oracle"}},
        {
            "t": "2025-05-15T18:15:00+05:30",
            "type": "HEAT_ALERT",
            "payload": {"level": "orange", "source": "manual", "headroom_factor": 0.9},
        },
        {
            "t": "2025-05-15T18:15:00+05:30",
            "type": "ESCALATION",
            "payload": {
                "code": "INSUFFICIENT_FLEX",
                "message": "realised DT kVA exceeds applied headroom",
                "actual_kva": 170.0,
                "headroom_kva": 166.5,
                "basis": "realised",
            },
        },
        {"t": "2025-05-15T18:15:00+05:30", "type": "ACTION", "payload": {"load_id": "EV-01"}},
        {"t": "2025-05-15T18:45:00+05:30", "type": "OUTAGE_START", "payload": {"duration_min": 60}},
        {"t": "2025-05-15T19:45:00+05:30", "type": "OUTAGE_END", "payload": {}},
    ]
    (root / "events.jsonl").write_text(
        "".join(json.dumps(e, sort_keys=True) + "\n" for e in events), encoding="utf-8"
    )
    manifest = {
        "scenario": {"name": "fixture", "variant": "DT-FIX", "forecaster": {"name": "oracle"}},
        "seed": 7,
        "git_sha": "0" * 40,
        "git_dirty": False,
        "config_sha256": "f" * 64,
        "controller": "dt_guardian",
        "resolved_config": {
            "transformer": {
                "id": {"value": "DT-FIX", "unit": "-"},
                "rating_kva": {"value": 200, "unit": "kVA"},
                "hv_kv": {"value": 11, "unit": "kV"},
                "lv_kv": {"value": 0.433, "unit": "kV"},
            }
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    (root / "summary.json").write_text(json.dumps({"synthetic_loads": True}) + "\n", encoding="utf-8")
    return root


def test_message_matches_schema(run_dir):
    message = constraint.build_message(run_dir, generator_git_sha="a" * 40)
    assert structural_errors(message, SCHEMA) == []
    json.dumps(message, allow_nan=False)  # strict JSON: no NaN or infinity


def test_full_validation_when_jsonschema_installed(run_dir):
    jsonschema = pytest.importorskip("jsonschema")
    jsonschema.Draft202012Validator.check_schema(SCHEMA)
    jsonschema.Draft202012Validator(SCHEMA).validate(constraint.build_message(run_dir))


def test_checker_rejects_broken_messages(run_dir):
    message = constraint.build_message(run_dir)
    broken = copy.deepcopy(message)
    del broken["provenance"]["synthetic_loads"]
    broken["steps"][0]["binding_constraint"] = "magic"
    broken["steps"][1]["thermal"]["estimated"] = False
    broken["steps"][2]["kva_cap"] = "190"
    broken["surprise"] = 1
    errors = structural_errors(broken, SCHEMA)
    assert len(errors) == 5, errors


def test_caps_forecast_and_thermal(run_dir):
    steps = constraint.build_message(run_dir)["steps"]
    assert [s["kva_cap"] for s in steps] == [190.5, 166.5, None, None]
    assert [s["kva_cap_thermal"] for s in steps] == [190.5, 185.0, None, None]
    assert steps[0]["forecast_kva"] == {"p10": 140.0, "p50": 150.0, "p90": 165.0}
    assert steps[0]["thermal"] == {"hot_spot_c": 80.25, "top_oil_c": 60.5, "estimated": True}
    assert steps[3]["thermal"]["hot_spot_c"] is None
    assert [s["supply_available"] for s in steps] == [True, True, True, False]
    assert [s["heat_alert"] for s in steps] == [False, True, False, False]
    assert steps[1]["binding_constraint"] == "thermal"
    assert steps[0]["t"] == "2025-05-15T18:00:00+05:30"


def test_events_published_and_excluded(run_dir):
    message = constraint.build_message(run_dir)
    types = [e["type"] for e in message["events"]]
    assert types == ["HEAT_ALERT", "ESCALATION", "OUTAGE_START"]  # OUTAGE_END is after the window
    assert message["excluded_event_counts"] == {"ACTION": 1, "BLOCK_START": 1, "FORECAST": 1}
    escalation = message["events"][1]
    assert escalation["code"] == "INSUFFICIENT_FLEX"
    assert escalation["action_required"] == "reinforcement_review"
    assert "170.0 kVA" in escalation["explanation"] and "166.5 kVA" in escalation["explanation"]
    assert escalation["details"] == {"actual_kva": 170.0, "headroom_kva": 166.5, "basis": "realised"}
    assert message["events"][0]["category"] == "demand_response"


def test_window_selection(run_dir):
    message = constraint.build_message(run_dir, start="2025-05-15T18:15:00+05:30", steps=1)
    assert message["horizon"] == {
        "step_minutes": 15,
        "n_steps": 1,
        "start": "2025-05-15T18:15:00+05:30",
        "end": "2025-05-15T18:30:00+05:30",
        "basis": "rolling_t0",
    }
    assert message["issued_at"] == "2025-05-15T18:15:00+05:30"
    assert [e["type"] for e in message["events"]] == ["HEAT_ALERT", "ESCALATION"]
    with pytest.raises(ValueError, match="no timeseries rows"):
        constraint.build_message(run_dir, start="2026-01-01T00:00:00+05:30")


def test_provenance(run_dir):
    message = constraint.build_message(run_dir, generator_git_sha="b" * 40)
    prov = message["provenance"]
    assert prov["run_manifest_sha256"] == hashlib.sha256((run_dir / "manifest.json").read_bytes()).hexdigest()
    assert prov["synthetic_loads"] is True
    assert prov["generator_git_sha"] == "b" * 40
    assert prov["run_git_sha"] == "0" * 40
    assert prov["run_id"] == run_dir.name
    assert (prov["scenario"], prov["controller"], prov["forecaster"], prov["seed"]) == (
        "fixture",
        "dt_guardian",
        "oracle",
        7,
    )
    assert message["dt"]["id"] == "DT-FIX" and message["dt"]["rating_kva"] == 200.0


def test_synthetic_flag_falls_back_to_block_start_then_refuses(run_dir):
    (run_dir / "summary.json").write_text("{}\n", encoding="utf-8")
    assert constraint.build_message(run_dir)["provenance"]["synthetic_loads"] is True
    lines = (run_dir / "events.jsonl").read_text(encoding="utf-8").splitlines()
    kept = [line for line in lines if '"BLOCK_START"' not in line]
    (run_dir / "events.jsonl").write_text("\n".join(kept) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="synthetic_loads"):
        constraint.build_message(run_dir)


def test_cli_writes_strict_json(run_dir, tmp_path, capsys):
    out = tmp_path / "out" / "dt.json"
    assert constraint.main([str(run_dir), "-o", str(out), "--steps", "2"]) == 0
    message = json.loads(out.read_text(encoding="utf-8"))
    assert message["horizon"]["n_steps"] == 2
    assert structural_errors(message, SCHEMA) == []
    assert "synthetic_loads=True" in capsys.readouterr().out


def test_schema_tracks_run_vocabulary():
    from dtg.simulator.network import BINDING_LABELS

    step = SCHEMA["$defs"]["step"]["properties"]
    assert step["binding_constraint"]["enum"] == list(BINDING_LABELS)
    used = {"headroom_kva", "headroom_kva_applied", "fc_p10_kva", "fc_p50_kva", "fc_p90_kva", "hot_spot_c"}
    used |= {"top_oil_c", "binding_constraint", "supply_available", "heat_alert"}
    assert used <= set(TIMESERIES_COLUMNS)
    assert SCHEMA["properties"]["schema_version"]["const"] == constraint.SCHEMA_VERSION
    assert SCHEMA["$schema"] == "https://json-schema.org/draft/2020-12/schema"
