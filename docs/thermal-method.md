# Thermal method (IEC 60076-7 difference equations)

Status: VERIFIED against IS 2026 (Part 7):2009 = IEC 60076-7:2005; 2018-edition differences not checked

Issue #16 (part of). This page describes the thermal twin implemented in
[`src/dtg/thermal/model.py`](../src/dtg/thermal/model.py) (#28, #29): the difference equations, the
asset profiles, the loading limits and the numerical scheme. The asset profiles are in
[`config/assumptions.yaml`](../config/assumptions.yaml) under `thermal_profiles`. The default profile is set by
`transformer.thermal_profile`. The Source column of each leaf names where its value comes from. The default
profile is the Indian 200 kVA distribution transformer (IS 1180 EEL-2, PSPCL 2025 specification). The IEC
60076-7 Annex E example is kept as a sensitivity case (see Asset profiles). The Annex C worked example of the
standard is reproduced (see Reference example).

## Method

The transformer is treated as two thermal stores. The oil in the tank warms and cools slowly, with a
time constant of about three hours for a distribution unit. The winding is a small, fast store on top
of the oil, with a time constant of a few minutes. The hot-spot temperature is the top-oil temperature
plus the winding's rise above the oil.

Both stores are advanced in small time steps from the load and ambient temperature. The load is taken as
a ratio K of the rated kVA. Within one 15-minute dispatch step, the load and ambient are held constant.
The model reports top-oil and hot-spot temperatures, the relative ageing rate of the insulation at the
hot spot, and the accumulated loss of life in hours.

Loss of life is the time-integral of a relative ageing rate V that doubles for every 6 K above 98 °C
(non-thermally upgraded paper). For thermally upgraded paper, V follows an Arrhenius-type form with a
110 °C reference. One hour at V = 1 is one hour of rated-life consumption.

## Equations

Notation: $K$ is load over rated kVA, $\theta_a$ ambient, $\theta_o$ top-oil, $\theta_h$ hot-spot,
$\Delta t$ the sub-step in minutes.

Ultimate values at load $K$ (steady state for that load):

$$
\Delta\theta_{o,u} = \Delta\theta_{or}\left(\frac{1 + K^2 R}{1 + R}\right)^{x}
\qquad
\Delta\theta_{h,u} = \Delta\theta_{hr}\,K^{y}
$$

Top-oil rise, first-order response to the ultimate rise with time constant $k_{11}\tau_o$:

$$
\Delta\theta_o(t+\Delta t) = \Delta\theta_o(t) + \frac{\Delta t}{k_{11}\,\tau_o}\Big[\Delta\theta_{o,u} - \big(\theta_o(t) - \theta_a\big)\Big]
$$

Hot-spot rise is split into two difference-equation terms, each with its own time constant:

$$
\Delta\theta_{h1}(t+\Delta t) = \Delta\theta_{h1}(t) + \frac{\Delta t}{k_{22}\,\tau_w}\Big[k_{21}\,\Delta\theta_{hr}K^{y} - \Delta\theta_{h1}(t)\Big]
$$

$$
\Delta\theta_{h2}(t+\Delta t) = \Delta\theta_{h2}(t) + \frac{\Delta t}{\tau_o/k_{22}}\Big[(k_{21}-1)\,\Delta\theta_{hr}K^{y} - \Delta\theta_{h2}(t)\Big]
$$

Hot-spot temperature:

$$
\Delta\theta_h = \Delta\theta_{h1} - \Delta\theta_{h2}, \qquad \theta_h = \theta_o + \Delta\theta_h
$$

With the default constants $k_{21} = 1$, the second term is zero, so $\theta_h = \theta_o + \Delta\theta_{h1}$.

The rated hot-spot gradient $\Delta\theta_{hr}$ is one parameter, `delta_theta_hr_k`. The standard writes it as
$H\cdot g_r$ (hot-spot factor times winding-to-oil gradient). The model takes the product directly.
`hot_spot_factor_h` ($H = 1.1$) stays in the register as documentation only, because $g_r$ is not in the
register and $H\cdot g_r$ is not recomputed.

Relative ageing rate $V$ at hot-spot temperature $\theta_h$:

Non-thermally upgraded paper (default):

$$
V = 2^{(\theta_h - 98)/6}
$$

Thermally upgraded paper:

$$
V = \exp\!\left(\frac{15000}{110 + 273} - \frac{15000}{\theta_h + 273}\right)
$$

Loss of life, accumulated over the run:

$$
L = \sum_i V_i\,\frac{\Delta t}{60}\quad\text{(hours)}
$$

Steady state (every derivative zero) at load $K$ and ambient $\theta_a$: $\theta_o = \theta_a + \Delta\theta_{o,u}$,
$\Delta\theta_{h1} = k_{21}\Delta\theta_{hr}K^y$, $\Delta\theta_{h2} = (k_{21}-1)\Delta\theta_{hr}K^y$.
At $K = 1$ the rated hot spot is $\theta_h = \theta_a + \Delta\theta_{or} + \Delta\theta_{hr}$. This gives 95 °C at
40 °C for the default profile, and 98 °C at 20 °C for the IEC example profile.

## Asset profiles

A profile is one set of asset-specific thermal values under `thermal_profiles`. `ThermalParams.from_config(cfg, profile)`
reads one profile; with no argument it reads `transformer.thermal_profile`. Both profiles carry the same
required leaves. `from_config` checks that the rated hot spot equals $\theta_{a,ref} + \Delta\theta_{or} + \Delta\theta_{hr}$
(to 0.01 K) and raises if it does not.

| Profile | Role | Rated hot spot | Source of the rises and R | Tier |
|---|---|---|---|---|
| `is1180_eel2_200kva` | **Default.** 200 kVA, 11/0.433 kV ONAN DT, IS 1180 EEL-2 (PSPCL 2025 specification) | 95 °C at 40 °C | PSPCL spec cl. 5 and 3(j): $\Delta\theta_{or}$ 35 K, $\Delta\theta_{hr}$ 20 K; R from the loss caps | A, R is A-derived |
| `iec_example_onan` | Sensitivity. IEC 60076-7 Annex E example characteristics (the earlier default) | 98 °C at 20 °C | Annex E Table E.1 example: 55 K, 23 K, R 5 | A (example, not design data) |

Sources:
- **PSPCL 200 kVA DT specification, 2025 (IS 1180-1:2014, EEL-2).** https://docs.pspcl.in/docs/cemm20250714220725340.pdf,
  31 pp., read and extracted in [`docs/research/primary-extracts.md`](research/primary-extracts.md), section 1.
  Top-oil rise 35 K (cl. 5(i)); hot-spot limit 95 °C over the annual weighted ambient of 40 °C (cl. 5(iii));
  hot-spot gradient 20 K (cl. 3(j)); ONAN (cl. 4); impedance 4.5 % at 75 °C (cl. 6.2); total losses at most
  670 W at 50 % load and 2100 W at 100 % load, at 75 °C (cl. 6.1).
- **IS 2026 (Part 7):2009 Table 5** supplies the distribution ONAN dynamics for both profiles: $x$ 0.8, $y$ 1.6,
  $k_{11}$ 1.0, $k_{21}$ 1.0, $k_{22}$ 2.0, $\tau_o$ 180 min, $\tau_w$ 4 min. The PSPCL spec does not give these.

Why the Indian profile is the default:
- It is the procurement specification for the same rating (200 kVA, ONAN, 11/0.433 kV) as the reference DT. The
  95 °C hot-spot basis and the 40 °C annual weighted ambient come from the same document.
- The IEC Annex E values are the standard's worked example. They are not the design data of any 200 kVA unit.

**Derived R (`r_loss_ratio` = 9.862, range 5 to 12, tier A-derived).** The spec gives total losses at two loads. If both
caps bind and load loss scales with the square of the load, $P_0 + P_k = 2100$ W and $P_0 + 0.25\,P_k = 670$ W give
$P_k = 1906.7$ W, $P_0 = 193.3$ W, and $R = 9.862$. This is a proxy from the caps, not a normative IS value. The spec
gives no no-load/load split. Sensitivity at 1.225 pu and 36 °C (steady state): hot spot 109.9 °C at R = 5, 110.9 °C at
R = 9.862, 111.1 °C at R = 12. The effect of R is about 1 K, so it is not the main uncertainty.

**Paper type (`paper`, both profiles `non_upgraded`).** The paper class of Indian distribution transformers is not
established. Non-upgraded paper is the conservative choice: at the same hot spot, its ageing rate is higher than for
thermally upgraded paper. The ageing reference of 98 °C is fixed in the model for non-upgraded paper, whichever
profile is used.

**Not used by the model.** `impedance_pct` (4.5 %, default profile) and `hot_spot_factor_h` (H = 1.1, IEC profile,
clause 8.1.4 for impedance up to 8 %) are kept as documentation. The model uses $\Delta\theta_{hr}$ directly.

**Dynamic values not in the spec.** The spec gives no thermal time constants. The $\tau$ and $k$ values are the IEC
distribution values, so the transient response is an IEC-based approximation for the Indian unit.

### Contrast (steady state, same load and ambient, no ageing budget)

These are the key project numbers. They come from `test_profile_contrast_at_1p225_pu_and_36c` in
`tests/thermal/test_model.py`, which prints them. The evidence is in
[`docs/research/evidence-2026-10-21.md`](research/evidence-2026-10-21.md).

| Case | IS 1180 EEL-2 200 kVA (default) | IEC example ONAN (sensitivity) |
|---|---|---|
| 1.0 pu, 40 °C | top oil 75.0 °C, hot spot **95.0 °C**; V = 0.71 | top oil 95.0 °C, hot spot 118.0 °C; V = 10.1 |
| **1.225 pu, 36 °C** | top oil 83.2 °C, hot spot **110.9 °C**; V = 4.4 | top oil 108.7 °C, hot spot **140.5 °C**; V = 136 |
| 1.22 pu, 36 °C, 4 h from 0.7 pu steady | hot spot 103.7 °C; loss of life 3.9 h in 4 h | hot spot 130.2 °C; loss of life 66.9 h in 4 h |

Reading. At 1.225 pu and 36 °C the default profile stays under the 120 °C normal hot-spot limit (110.9 °C), but its
ageing rate there is about 4.4. A 24 h ageing budget with a mean V of 1.0 would be used up after about 5.4 h
(24 / 4.4) at this load, with no allowance for the rest of the day. So under the default profile the ageing budget is
the likely binding constraint, not the 120 °C limit. Under the IEC example the same load exceeds 120 °C and the 140 °C
long-time emergency limit as well. The default is the Indian profile because it is the asset's own specification. The
contrast shows why the choice matters.

**Operating criterion vs procurement rating (Audit #2, locked 2026-11-24).** The PSPCL specification's `95 °C`
hot-spot figure (`40 °C` ambient + `35 K` top-oil rise + `20 K` hot-spot gradient) is the transformer's *continuous
steady-state rated* limit at `1.0 pu` load. The controller's `normal_hot_spot_max_c = 120 °C` is the IEC 60076-7 /
IS 2026-7 *normal cyclic loading* operating limit enforced across transient peaks, paired with the 24 h rolling
ageing budget (`V <= 1.0`) so short cyclic excursions never violate daily insulation life.

## Parameters

Per-leaf values for both profiles. The Source column names the standard table or spec clause. Full leaf sources and
tiers are in [`config/assumptions.yaml`](../config/assumptions.yaml).

| Parameter | Symbol | IS 1180 EEL-2 200 kVA (default) | IEC example ONAN | Unit | Meaning | Source |
|---|---|---|---|---|---|---|
| `delta_theta_or_k` | $\Delta\theta_{or}$ | 35 | 55 | K | Top-oil rise over ambient at rated losses | Default: PSPCL cl. 5(i). Example: Annex E Table E.1 |
| `delta_theta_hr_k` | $\Delta\theta_{hr}$ | 20 | 23 | K | Hot-spot to top-oil rise at rated ($H\cdot g_r$) | Default: PSPCL cl. 3(j). Example: Annex E Table E.1 |
| `r_loss_ratio` | $R$ | 9.862 (range 5 to 12) | 5 | — | Load loss over no-load loss at rated | Default: A-derived from PSPCL loss caps. Example: Annex E |
| `reference_ambient_c` | $\theta_{a,ref}$ | 40 | 20 | °C | Ambient for the rated hot spot | Default: PSPCL cl. 5(iii). Example: Annex E reference |
| `rated_hot_spot_c` | $\theta_{h,rated}$ | 95 | 98 | °C | $\theta_{a,ref} + \Delta\theta_{or} + \Delta\theta_{hr}$ (checked when loaded) | Default: PSPCL cl. 5(iii). Example: derived |
| `x` | $x$ | 0.8 | 0.8 | — | Oil exponent | IS 2026-7 Table 5 (distribution ONAN), verified |
| `y` | $y$ | 1.6 | 1.6 | — | Winding exponent | IS 2026-7 Table 5, verified. 1.3 is the medium and large value |
| `k11` | $k_{11}$ | 1.0 | 1.0 | — | Oil step-response factor | IS 2026-7 Table 5, verified |
| `k21` | $k_{21}$ | 1.0 | 1.0 | — | Winding step-response factor, first term | IS 2026-7 Table 5, verified |
| `k22` | $k_{22}$ | 2.0 | 2.0 | — | Winding step-response factor, second term | IS 2026-7 Table 5, verified |
| `tau_o` | $\tau_o$ | 180 | 180 | min | Oil time constant | IS 2026-7 Table 5, verified |
| `tau_w` | $\tau_w$ | 4 | 4 | min | Winding time constant | IS 2026-7 Table 5, verified |
| `paper` | — | non_upgraded | non_upgraded | — | Paper class for ageing (98 °C reference for non-upgraded) | Conservative choice; not established for Indian DTs |
| `cooling` | — | ONAN | ONAN | — | Cooling class (only ONAN is modelled) | Default: PSPCL cl. 4 |
| `impedance_pct` | — | 4.5 | — | % | Short-circuit impedance at 75 °C (documentation only) | PSPCL cl. 6.2 |
| `hot_spot_factor_h` | $H$ | — | 1.1 | — | Hot-spot factor (documentation only) | IS 2026-7 cl. 8.1.4 (impedance up to 8 %), verified |

Methods note. The model uses $\Delta\theta_{hr}$ directly, so $H \cdot g_r$ is not recomputed.

## Limits

The operating criterion is asset-specific and configurable. It is not a universal limit (see the
decision log). Values are in [`config/assumptions.yaml`](../config/assumptions.yaml) (`thermal_criterion`)
and in [`technical-contract.md`](technical-contract.md).

| Mode | Hot-spot max | Top-oil max | Current max | Ageing |
|---|---|---|---|---|
| Normal cyclic loading | 120 °C | 105 °C | 1.5 pu | rolling 24 h mean relative ageing ≤ 1.0 |
| Long-time emergency (protect T0/T1 only; logged and escalated) | 140 °C | 115 °C | 1.8 pu | as above |

Source: IS 2026 (Part 7):2009 Table 4, distribution transformers, verified. The hot-spot limits are the
cellulosic winding row (120 °C normal, 140 °C long-time emergency). The metallic-part rows (140 and 160 °C) are
not used, so the criterion is the stricter row. The short-time emergency row (2.0 pu, no temperature limit under
clause 7.2.1) is not modelled. The 24 h ageing budget of 1.0 is a repo choice, not a Table 4 value.

Headroom is computed from these limits in the section below.

## Headroom

Issue #30. Implemented in [`src/dtg/thermal/headroom.py`](../src/dtg/thermal/headroom.py). `headroom` is also
importable from `dtg.thermal.model`.

Headroom is the largest constant load the transformer can carry in each future 15-minute step without
breaking the limits above. It is a sequence of kVA values, one per step.

**Per-step headroom.** For step $k$ of the horizon:

1. Predict the thermal state at the start of step $k$. Simulate the expected load `base_kva[:k]` from the
   current state, with the forecast ambient `ambient_fc_c[:k]`. `base_kva` is required. It is the load the
   caller expects, for example the forecast quantile chosen by the risk policy.
2. Find the largest constant load $L$ in $[0,\ I_{max}\,S_r]$ such that holding $L$ for `hold_steps`
   steps (default 4, that is 1 h; `dispatch.headroom_hold_steps`) keeps the hot spot at or below
   `hot_spot_max_c` and the top oil at or below `top_oil_max_c` at every step end. The hold uses
   `ambient_fc_c[k:k+hold_steps]`, padded with the last value.
3. `headroom[k] = L`, found by bisection to within `tol_kva` (0.5 kVA by default). If even $L = 0$ breaks a
   limit, the headroom is 0.

The current limit caps the result at $I_{max}\,S_r$. The cap binds when the thermal limits would allow more
load than the current limit does. For a cold transformer at 0.3 pu and 20 °C, `headroom[0]` is exactly
$1.5\,S_r = 300$ kVA. The 1 h hold does not reach the 105 °C top-oil limit in that case.

**Ageing is not in the per-step headroom.** The ageing budget is a rolling 24 h mean, not a per-step limit.
It is enforced by `check_profile` on a whole planned profile in the dispatcher's verify-and-tighten loop
(#41). `check_profile` returns `AGEING_BUDGET` when the window mean exceeds `ageing_budget`. The window is
the profile plus `past_mean_ageing` for the rest of the 24 h. Without `past_mean_ageing`, the window mean is
the profile mean alone.

**Other functions** (same module):

| Function | Purpose |
|---|---|
| `check_profile(state, kva, ambient_c, params, criterion, dt_min, past_mean_ageing)` | Simulates a planned profile. Returns `ok`, `first_violation_step`, `violations` (codes `HOT_SPOT`, `TOP_OIL`, `CURRENT`, `AGEING_BUDGET`), the maxima, `mean_ageing` and the trajectory. Hot spot and top oil are checked at step ends only. |
| `time_to_limit(state, kva, ambient_fc_c, params, criterion, dt_min)` | Minutes until a limit is exceeded if `kva` is held over the forecast. Reported at 3-min sub-step resolution. `None` if no limit is exceeded in the horizon. |
| `readout(state, kva_now, ambient_fc_c, base_kva, params, criterion, dt_min=DT_MIN)` | Dictionary for the UI: current load, hot spot, top oil, `headroom_now_kva` (`headroom[0] - kva_now`, negative when overloaded), `sustainable_min`, `predicted_max_hot_spot_c`, and the mode. |

**Sub-step and cost.** Every calculation in this module uses an explicit 3-min sub-step. It is checked
against the stability cap, which is half the smallest time constant (4 min at the defaults). Because all
functions share the sub-step, `headroom[0]` and `check_profile` on the same state agree exactly. The 96-step
headroom runs in about 0.03 s on the development machine. The timing test (`pytest -m slow`) has a 2 s bound.

**Monotonicity.** Higher load or higher ambient gives higher temperatures at every step, so the feasible
loads form an interval starting at 0. Bisection is exact to `tol_kva`. Hotter ambient or a hotter starting
state never raises the headroom.

**Limit of the method.** The hot spot and top oil are checked at 15-min step ends. An excursion inside a step
is not checked, so the headroom can slightly overstate what is safe within a step. The limit values are verified against IS 2026 Table 4. The rated rises and R of the default profile come from the PSPCL
specification (see Asset profiles).

## Numerical scheme

- The equations are advanced with explicit (forward Euler) sub-steps. The default internal sub-step is
  1 min inside the 15-min dispatch step. Load and ambient are constant within the 15-min step.
- Stability: the sub-step is capped at half the smallest time constant,
  $\min(k_{22}\tau_w,\ \tau_o/k_{22},\ k_{11}\tau_o)/2$. With the defaults the smallest constant is
  $k_{22}\tau_w = 8$ min, so the cap is 4 min and the 1-min default applies.
- Loss of life uses the hot-spot temperature at the end of each sub-step, so $L$ is a right-point integral of
  $V$. This is IEC 60076-7 eq. C.13. Each sub-step's ageing uses the hot spot that sub-step reaches.
- `simulate` returns one row per 15-min step, describing the state at the end of that step. The
  default initial state is the steady state at the first sample.
- Monotonicity: with a stable sub-step and $k_{21} = 1$, the discrete update is linear in the inputs with
  non-negative coefficients, so higher load or ambient gives a higher hot spot at every step.
- The standard's Annex C example takes one explicit step of 3 min per interval (`substep_min = 3`), with the
  load and ambient of the row that ends the interval. The test in `test_iec_annex_c.py` uses that scheme.
  The default 1 min sub-step gives a different answer on the same example (up to 3.1 K). See Reference example.

## Validation tests implemented

Implemented in [`tests/thermal/test_model.py`](../tests/thermal/test_model.py) (`make test`):

1. Steady state at $K = 1$, $\theta_a = 20$ °C, IEC example profile: hot spot 98 °C (±0.01), top-oil 75 °C, $V = 1$.
   Default profile at $K = 1$, $\theta_a = 40$ °C: hot spot 95 °C (±0.01), top-oil 75 °C.
2. `step` from steady state with constant inputs stays put over 24 h.
3. Step load 0.5 to 1.0 pu: hot spot rises gradually (no one-minute jump above 2.5 K); top-oil reaches
   $1 - 1/e$ of its change within 180 min ±15 %.
4. Monotonicity: higher load or higher ambient gives a higher hot spot at every step.
5. $V$ doubles per +6 K (non-upgraded); $V(110\,^\circ\text{C}) = 1$ for upgraded paper.
6. 24 h at rated and 20 °C: loss of life 24 h (±1 %).
7. Result independent of sub-step size within 0.5 K (1 min against 0.5 min).
8. Overload sanity, IEC example profile: 1.22 pu at 36 °C, held 4 h from a steady 0.7 pu at 36 °C. The implemented run
   gives a hot spot of about 130.2 °C. The test asserts above 110 °C.
8a. Profile contrast: 1.225 pu at 36 °C, steady state. The default profile gives 110.9 °C and the test asserts below
   120 °C. The IEC example gives 140.5 °C and the test asserts above 130 °C. Both values are printed.
9. Annex C worked example (`tests/thermal/test_iec_annex_c.py`): hot spot at every step within 0.1 K, loss of life
   at every step within 1 min, and final loss of life within 5 %. See Reference example.

Tests 1 to 8 check the implementation against the equations above. Test 9 checks it against the standard's
worked example. The reference DT's parameter values are not checked by these tests (see Open items).

## Reference example

Annex C of IS 2026 (Part 7):2009 (= IEC 60076-7:2005) is reproduced by `tests/thermal/test_iec_annex_c.py`.
Tables C.1 and C.2 are transcribed in `tests/thermal/fixtures/iec_annex_c.csv` (see its README).

Setup, from Annex C clauses 1 to 3: thermally upgraded paper; $\Delta\theta_{or} = 45$ K, $\Delta\theta_{hr} = 35$ K,
$\tau_o = 150$ min, $\tau_w = 7$ min, $R = 8$, $x = 0.8$, $y = 1.3$, $k_{11} = 0.5$, $k_{21} = k_{22} = 2.0$. The rated
hot spot is 110 °C at 30 °C ambient. Time step 3 min, 40 steps. Initial state: steady state at step 0 (top oil
63.9 °C, $\Delta\theta_{h1} = 53.2$ K, $\Delta\theta_{h2} = 26.6$ K, hot spot 90.5 °C), loss of life zero.

| Check | Reproduced | Tolerance in the test |
|---|---|---|
| Hot spot, steps 1 to 40 (max abs error) | 0.050 K | 0.1 K |
| Loss of life, steps 1 to 40 (max abs error) | 0.47 min | 1 min (table rounding is 0.5 min) |
| Final loss of life | 8850.7 min (table 8851 min, 0.004 %) | 5 % |

The 0.050 K maximum is half the 0.1 K rounding of Table C.2. The mean signed hot-spot error is 0.003 K.

**Why the test uses a 3 min sub-step.** The printed Table C.2 is the result of the standard's own scheme: one
explicit (forward Euler) step of 3 min per interval, with the load and ambient of the row that ends the interval.
The test runs that scheme (`substep_min = 3`). The repo default is a 1 min sub-step, which is a finer
approximation to the continuous solution of the same difference equations. Forward Euler is first order in the
sub-step, so the 3 min result carries the largest discretisation error. That error is the difference
between the printed table and the finer runs below. The default stays at 1 min. The test documents the
standard's scheme, and the tolerances are unchanged.

Sensitivity (scratch runs, not committed):

| Variant | Max hot-spot error | Max loss-of-life error | Final loss of life |
|---|---|---|---|
| Standard scheme, 3 min step (the test) | 0.05 K | 0.47 min | 8850.7 min |
| 1 min sub-step (repo default) | 2.53 K (step 13) | 955 min (step 22) | 8163.8 min (-7.8 %) |
| 0.5 min sub-step | 3.11 K (step 13) | 1171 min (step 22) | 8012.0 min (-9.5 %) |
| Load and ambient applied one step late (row n-1 for the interval ending at n) | 16.95 K | not run | not run |

- The printed table is reproduced to rounding only with the standard's 3 min step. Finer sub-steps depart from it by
  up to 3 K in hot spot, and by about 1000 min in cumulative loss of life by step 22.
- Loss of life integrates the hot spot at the end of each sub-step (eq. C.13), as the table does. The model
  previously used the start of each sub-step, which lagged the table during the 1.7 pu ramp (step 12: 39 min against
  109 min). That is now fixed. Per-step loss of life matches Table C.2 to 0.47 min, the rounding of the table.

## Sources

**Primary (verified).** IS 2026 (Part 7):2009, the BIS adoption of IEC 60076-7:2005, read in full: Table 4 (limits),
Table 5 (thermal characteristics), clause 8.1.4 (H), Table E.1 (Annex E) and Annex C (worked example). Open copy:
<https://law.resource.org/pub/in/bis/S05/is.2026.7.2009.pdf>.

**Asset specification (verified, default profile).** PSPCL 200 kVA 11/0.433 kV DT technical specification, 2025
(IS 1180-1:2014, EEL-2/Star-2), 31 pages: <https://docs.pspcl.in/docs/cemm20250714220725340.pdf>. Clauses 3, 4, 5, 6.1
and 6.2 give the rises, the 40 °C ambient basis, the 95 °C hot-spot limit, ONAN cooling, the loss caps and the impedance.
Quotes and page references are in [`docs/research/primary-extracts.md`](research/primary-extracts.md), section 1.

**Secondary (cross-checks, not verification).** Three openly accessible sources were also read. Each restates the
difference equations, the ageing references, or the parameter set. None is the standard itself.

1. Staszewski, L. "Quantifying Overload Risk: A Parametric Comparison of IEC 60076-7 and IEEE C57.91
   Standards for Power Transformers." *Energies* 18(24), 6469 (2025). CC BY 4.0.
   <https://www.mdpi.com/1996-1073/18/24/6469>. Restates the IEC difference equations and the 98 °C (NTU)
   and 110 °C (TU) ageing references. Uses $\tau_o = 180$ min for ONAN. Gives $y = 1.3$ as the ONAN default
   for distribution transformers (see Discrepancies). It does not state $k_{11}$, $k_{21}$ or $k_{22}$ values.
2. Rashid, N. "Short-time Overloading of Power Transformers." Master thesis, KTH, Stockholm, 2011 (DiVA
   record `diva2:511551`). <https://www.diva-portal.org/smash/get/diva2:511551/fulltext01>. Restates the
   difference equations, the symbol list ($H$, $g_r$, $k_{11}, k_{21}, k_{22}$, $\tau_o$, $\tau_w$), the
   V formulas with 98 °C and 110 °C references, and the IEC short-time limits table (see Discrepancies).
   It does not give a numeric table of ONAN constants in the text extracted.
3. Godina, R., Rodrigues, E. M. G., Matias, J. C. O., Catalão, J. P. S. "Weekend Charging Impact of EVs on a
   Residential Distribution Transformer in a Portuguese Island." IEEE conference paper, 2016 (author copy).
   <https://pages.up.pt/~up568353/Full_Paper_115_Final.pdf>. Restates the top-oil and hot-spot difference
   equations and the thermally upgraded ageing formula. The 630 kVA ONAN unit in the paper is not the
   reference DT, and its numeric constants are not in the text extracted.

Not used: the TU/e thesis (Dreverman, Eindhoven) and the 500 kVA ONAN hot-spot paper (Ramadan et al.), both
unreachable from the research tools used. The 2018 edition (IEC 60076-7:2018) is not read.
See `docs/sources.md` for the project's source list.

### Discrepancies

Resolved against IS 2026 (Part 7):2009. No default was changed by this resolution.

| Parameter | Repo default | Source says | Source | Resolution |
|---|---|---|---|---|
| $y$ (winding exponent), ONAN | 1.6 | 1.3 for ONAN distribution transformers | Staszewski 2025, §2.1.2 | Resolved. 1.6 is the distribution value in Table 5. 1.3 is the medium and large power value. Kept 1.6. |
| $\tau_w$ (winding time constant) | 4 min | about 7 min in the paper's ONAN example | Staszewski 2025, §3.1.3 | Resolved. 4 min is the distribution value in Table 5. 7 min is the medium and large power value. Kept 4. |
| Emergency hot-spot and load limits | 140 °C, 1.8 pu | IEC short-time table: hot spot 160 °C | Rashid 2011, Table 3 | Resolved. 160 °C is the short-time emergency value for medium and large power transformers (Table 4). The repo row (140 °C, 1.8 pu, top oil 115 °C) is the long-time emergency row for distribution transformers (Table 4). Kept. |
| $x$ (oil exponent), ONAN | 0.8 | "n = 0.9" for IEC static ONAN | Staszewski 2025, §4 | Resolved. Table 5 gives 0.8 for the ONAN columns, and 0.9 does not appear there. Kept 0.8. |

### Open items

1. **2018 edition.** The verification above is against IS 2026 (Part 7):2009 = IEC 60076-7:2005. Changes in
   IEC 60076-7:2018 are not checked.
2. **Rated rises and loss ratio.** Resolved for the default profile. $\Delta\theta_{or} = 35$ K, $\Delta\theta_{hr} = 20$ K
   and the 40 °C reference come from the PSPCL 200 kVA specification (tier A). $R = 9.862$ is derived from its loss
   caps (tier A-derived, range 5 to 12). Still open: the spec gives no no-load/load split, and the reference DT's
   own test certificate is not available. The IEC Annex E values (55 K, 23 K, R 5, 20 °C) are the sensitivity profile
   and are not design data.
3. **H = 1.1 condition.** Clause 8.1.4 gives 1.1 for distribution transformers with short-circuit impedance up to
   8 %. The reference DT's impedance is not in the register.
4. **Sub-step.** Decided: the default sub-step stays at 1 min. The Annex C test runs the standard's 3 min step, and
   the Reference example explains the difference from finer steps.
5. **Loss-of-life integration order.** Resolved. Loss of life now integrates the end-of-sub-step hot spot
   (eq. C.13), as the standard does. Per-step loss of life matches Table C.2 within 0.47 min.
6. **Short-time emergency.** The 2.0 pu case with no fixed temperature limit (clause 7.2.1) is not modelled.
7. **Paper class.** The Annex C example uses thermally upgraded paper. Both profiles use non-upgraded paper, which is
   conservative. The paper type of Indian distribution transformers is not established.
8. **Dynamic constants for the Indian unit.** $\tau_o$, $\tau_w$ and $k_{11}$, $k_{21}$, $k_{22}$ are the IEC distribution
   values. The PSPCL spec does not give thermal time constants.

## Notes on the defaults

- $H = 1.1$ is stored in the register but not used by the model (see Equations). Source: IS 2026 clause 8.1.4, for
  distribution transformers with short-circuit impedance up to 8 % (Open items).
- The reference ambient is 40 °C for the default profile (annual weighted average, PSPCL cl. 5(iii)) and 20 °C for the
  IEC example profile (Annex E). Neither is the site ambient. The site's design hot day is 44 °C
  (`neighbourhood.design_ambient_max_c`), and that value is a placeholder with no validated source.
