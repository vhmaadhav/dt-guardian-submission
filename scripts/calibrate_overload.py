"""Generate the overloaded scenario scale by bisection; synthetic calibration only."""

from pathlib import Path

import yaml

from dtg.simulator.loads import daily_peak_kva
from dtg.simulator.renewable import pv_kw
from dtg.simulator.run import resolve, scenario_weather


def main():
    path = Path("scenarios/overloaded_1p5.yaml")
    spec, cfg, _ = resolve(path)
    met = scenario_weather(spec, cfg)
    pv = pv_kw(met.shortwave_wm2, None, met.temperature_c, cfg=cfg)
    lo, hi = 0.0, 2.0
    for _ in range(30):
        mid = (lo + hi) / 2
        cfg["neighbourhood"]["household_scale"]["value"] = mid
        peak = daily_peak_kva(cfg, "DT-REF", met.index, met.temperature_c, pv, spec["seed"]).mean()
        if peak < 300:
            lo = mid
        else:
            hi = mid
    spec["overrides"] = {"neighbourhood.household_scale": (lo + hi) / 2}
    path.write_text(yaml.safe_dump(spec, sort_keys=False))
    print(f"scale={(lo + hi) / 2:.10f}; mean design-hot peak={peak:.6f} kVA")


if __name__ == "__main__":
    main()
