# DT Guardian

**Which pump can run this quarter-hour, and when should the operator call the utility?**

This offline prototype replays a simulated 200 kVA transformer serving a neighbourhood with rooftop solar, four pumps, a charging yard, a clinic and telecom equipment. DT Guardian ranks flexible tasks by their deadlines and available thermal margin while a separate rule replenishes a 30 kWh critical reserve. There is no connection to a live asset. All times are IST.

## Try the decision in two minutes

1. [Open the live replay](https://sachin0496as-dt-guardian.static.hf.space/) or open [the offline copy](demo/index.html) from a downloaded copy of this repository. The first screen compares three policies. Use [the small table](demo/fallback.html) without JavaScript. The standalone HTML files require no server, credentials, cloud calls or network.
2. Choose **Replay**, then **Why** at day 1, 10:00. The local rule keeps four pumps running while the tariff window closes. Change the comparator. Rehearse an override. Local notes disappear on reload and do not change the simulated history.
3. Jump to the day 3 restoration. All three policies recharge at 15 kW for one quarter-hour. The zero meter reading still describes the outage. Wait for a fresh reading before advising anyone. Step once more to see the cut resume. Inspect the failure example and the resident view in English or Hindi.
4. Under **Results**, scroll to the two catch-up timers. Switch case families to see where the advantage disappears. Under **Solar test**, move through 15:00–16:00 and distinguish the imposed cut from the solar drop. Under **Pilot & cost**, inspect costs, missing readings and operator authority.

## What the comparison supports

| Policy | Missed pump-hours | Unmet EV kWh | Peak kVA | Unserved critical kWh |
|---|---:|---:|---:|---:|
| Simple recharge | 13.67 | 2.76 | 241.21 | 47.80 |
| Recharge and tariff timing | 19.17 | 32.29 | 222.63 | 47.80 |
| Local scheduling | 0.00 | 1.59 | 229.84 | 47.80 |
| Exploratory counter with default chargers | 0.00 | 2.76 | 232.16 | 47.80 |
| Exploratory counter with tariff chargers | 0.00 | 32.29 | 222.63 | 47.80 |

Means over 12 paired three-day synthetic cases. Every arm has the same battery and hidden future cuts. A timer that resumes after outages also meets every pump target. Against that timer with default chargers, coordinating loads reduced mean peak by 2.32 kVA and unmet vehicle charging by 1.16 kWh. It raised the energy cost proxy by ₹48.05. Differences use unrounded rows. The extra control has no demonstrated payback.

**What failed.** Runtime cannot establish water delivery. Local scheduling missed 13 of 480 eligible EV targets. Ten fell in cases with no insufficient-flexibility warning, including eight in the replay. Check departures manually through cuts. In six of twelve separate hotter transformer cases, the modelled hot spot exceeded 120 °C. No safety or continuous backup guarantee follows. In the equal-energy solar intervention, one simulated day, varying PV added zero pump benefit. The battery, loading and schedule at this site still matter when solar falls. An imposed interruption cannot prove what caused a real outage.

**Where to start.** Propose a read-only, eight-week trial. Keep the operator's timer in charge. Measure water actually collected, charging, peak and reserve by interval, and commitments by lane. Require consent and installation quotes. The central controls estimate is ₹40,000 for four pumps or ₹420,000 including retrofits for 20 existing chargers. The separate storage estimate adds ₹580,375. These are partial estimates without supplier quotes. No procurement or household charge is proposed.

## Check without Git or installation

Run from the repository root with Python 3.12. Substitute `python3.12` for `python` on macOS or `py -3.12` on Windows where needed. These checks recompute summaries and compare stored evidence. They do not read private data or rerun the simulator.

```sh
python -I -S scripts/check_review.py
```

This checks the solar manifest, matched runs, water results and a fresh rebuild of all three HTML pages. The reserve check uses 10,000 whole-world bootstrap resamples. The reconstructed replay matches numeric scores within 1e-7 across hosts. The historical input fingerprint differs from the reconstructions for an unresolved reason. Each matched comparison uses identical within-host inputs. See the [reconstruction note](reserve/EVIDENCE.md).

With the project's Python dependencies installed, run `PYTHONPATH=src python scripts/review_solar.py --verify` and `python scripts/review_economics.py`. The supporting [claim register](claims.csv) gives source revisions and selectors.

[Counter study](catchup/README.md) · [Solar intervention](solar/README.md) · [Prices and pilot](economics/README.md) · [Separate water study](demo/water-replay.html) · [Credits](ATTRIBUTION.md)
