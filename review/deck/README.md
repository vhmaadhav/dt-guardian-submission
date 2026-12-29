# DT Guardian presentation

AI-assisted slides, built from the stored evidence. The panels on slide 5 are a conceptual architecture, with no live switching or partner agreement.

Run from the repository root with Python 3.12, project dependencies, Chrome or Chromium and Poppler installed. Set `CHROME_BIN` to a local executable if needed.

```sh
PYTHONPATH=src .venv/bin/python scripts/build_review_deck.py
PYTHONPATH=src .venv/bin/python -m pytest -q tests/submission/test_review_deck.py
```

The builder verifies the reserve, solar and water results and calculates prices from the economics inputs. It checks page geometry in a temporary local browser profile and prints a 16:9 PDF and a standalone diagram. Review the rendered pages and text under `outputs/review/deck-qa`. The PDF, HTML and both architecture formats go directly under `outputs/review`. The tests check the source material and offline HTML without requiring Chrome on CI workers.

## Source map

| Slides | Evidence and limits |
|---|---|
| 1 and 5 | Shield and neighbourhood from the local demo. `src/dtg/dispatch/reserve.py` defines the local rule. `review/economics/README.md` explains proposed owners. |
| 2 | `results/reserve/samples.csv` and `paired.csv`, clustered cases. The local rule is `reserve_flex`. Each in-cell bar uses zero and the column maximum. The denominator is 12 paired three-day cases per rule. |
| 3 and 4 | `review/reserve/trace.json`, day one and day three of clustered_06. Entries 40 and 254 are interval starts. See `review/reserve/EVIDENCE.md` for the unresolved difference between reconstructed and archival hashes. The tariff comparator uses the 05:00–10:00 pump window from `config/assumptions.yaml`. |
| 3, exploratory timer | `review/catchup/unmanaged.csv` adds a four-hour counter with default vehicle charging. The comparator uses the same battery on the same 12 worlds. See `review/catchup/PROTOCOL.md` and `EXTENSION.md` for the separate tariff-charging and default-charging comparisons. |
| 6 and 7 | `review/solar/traces.json` and `summary.json` for the cloud-ramp scenario. State of charge uses interval-end readings. Negative net demand denotes export. See `review/solar/PROTOCOL.md` for smoothing and the primary contrast. The imposed cut is independent of the solar input. |
| 8 | Reserve study by case family. The legacy case has no cuts or battery. Cost is an energy proxy, with different amounts of service delivered. |
| 9 | `results/service_v1/pairs.csv` uses the actual weather input, policies B, C and D. `scores.json` gives the prespecified meter test. |
| 10 | `scripts/review_economics.py` computes low, central and high cost cases and funding gaps. Field quotes are missing. The storage and charger assumptions are specific to this configuration. |
| 11 | `review/reserve/trace.json` contains an alert from clustered_04. The separate clustered_06 example with 80% completion and zero alerts demonstrates a limitation. The offline laptop result comes from `docs/benchmarks/real-claims.md`, section F and `scenarios/demo_hot_day_replay.yaml` for the optimiser identity. |
| 12 | Proposed process in `review/economics/README.md`. An access test is available under `review/economics/access.csv`. |

Weather data by [Open-Meteo.com](https://open-meteo.com/) under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Generated using Copernicus Climate Change Service information. The simulator converts ERA5 reanalysis into estimated solar output. All demand and outage scenarios in these slides are simulations.
