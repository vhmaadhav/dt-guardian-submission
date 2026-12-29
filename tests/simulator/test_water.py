import pytest

from dtg.simulator.water import WaterState, service_config, tank_step


def test_draw_is_before_delivery():
    assert tank_step(1, 3, 2, 0.25) == (0.25, 1, 0)
    assert tank_step(3, 3, 0, 0.25) == (3, 0, 0.25)


@pytest.mark.parametrize("args", [(2, 1, 0, 0), (-1, 2, 0, 0), (0, 2, -1, 0), (0, 2, 0, float("nan"))])
def test_invalid(args):
    with pytest.raises(ValueError):
        tank_step(*args)


@pytest.mark.parametrize(
    "slots,expected", [(range(36, 52), (1, 1)), ([*range(24, 28), *range(48, 60)], (0, 0))]
)
def test_same_run_different_service(slots, expected):
    stock = 1
    missed = spill = 0
    for i in range(96):
        stock, m, s = tank_step(stock, 3, 2 if i in (32, 72) else 0, 0.25 if i in slots else 0)
        missed += m
        spill += s
    assert (missed, spill) == expected
    assert stock == 1


def test_carry_and_miss_not_erased():
    state = WaterState(2, service_config())
    state.advance(32, [0] * 4)
    state.advance(72, [0.25] * 4)
    assert state.misses[1] == 1
    state.advance(0, [0] * 4)
    assert state.stock[1] == 0.25 and state.misses[1] == 1
    assert state.runtime == [0] * 4


def test_runner_only_counts_actual_pumping(tmp_path):
    from dtg.simulator.run import run_scenario

    spec = {
        "name": "water_test",
        "days": {"synthetic": {"n": 1, "tmax": 37, "tmin": 23}},
        "water_profile": "short",
        "import_limit_kva": 0,
        "events": {"overrides": {"disable": ["outages", "meter", "comms", "timeouts"]}},
    }
    result = run_scenario(spec, out_dir=tmp_path)
    assert result.summary["water_service"]["pumped_h"] == 0
    assert result.summary["water_service"]["misses"] == 4
    assert len(result.load_tables["water_by_lane"]) == 384
    assert (tmp_path / "water_by_lane.csv").exists()


@pytest.mark.parametrize("times", [[1, 2, 2], [1.5, 2], [2, 2], [-1, 3]])
def test_invalid_draw_slots(times):
    config = service_config()
    config["collections"][0] = times
    with pytest.raises(ValueError):
        WaterState(2, config)
