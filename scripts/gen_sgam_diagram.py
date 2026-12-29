#!/usr/bin/env python3
"""Byte-deterministic SGAM Data-Energy-Money SVG generator for Challenge 03.

Emits ``docs/submission/assets/sgam-flows.svg`` with zero external URLs
(aside from the standard SVG XML namespace) and zero timestamps.

Usage:
    python scripts/gen_sgam_diagram.py          # write SVG to disk
    python scripts/gen_sgam_diagram.py --check  # exit 1 if SVG on disk differs
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_SVG = ROOT / "docs" / "submission" / "assets" / "sgam-flows.svg"


def build_svg() -> str:
    """Return a byte-deterministic 1600x980 SGAM architecture SVG."""
    return """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 980" width="1600" height="980">
  <title>DT Guardian SGAM Architecture: Data, Energy and Control, Money and Governance</title>
  <defs>
    <style>
      .bg { fill: #f8fafc; }
      .title {
        font: 700 26px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #0f172a;
      }
      .subtitle {
        font: 500 14px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #475569;
      }
      .band-label {
        font: 700 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        letter-spacing: 0.06em;
      }
      .band-sub {
        font: 500 11px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #475569;
      }
      .node-title {
        font: 700 14px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #0f172a;
      }
      .node-body {
        font: 400 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #334155;
      }
      .node-mono { font: 600 11px ui-monospace, Menlo, Consolas, monospace; fill: #1e293b; }
      .legend-lbl {
        font: 600 12.5px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #0f172a;
      }
      .edge-lbl-data {
        font: 600 11px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #1d4ed8;
      }
      .edge-lbl-energy {
        font: 600 11px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #047857;
      }
      .edge-lbl-money {
        font: 600 11px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #b45309;
      }
      .pill { font: 700 10.5px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
      .foot {
        font: 500 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #334155;
      }
      .disclaimer {
        font: 700 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        fill: #7c2d12;
      }
    </style>
    <marker id="arr-data" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#2563eb"/>
    </marker>
    <marker id="arr-energy" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#059669"/>
    </marker>
    <marker id="arr-money" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#d97706"/>
    </marker>
  </defs>

  <!-- Background -->
  <rect class="bg" x="0" y="0" width="1600" height="980"/>

  <!-- Header -->
  <text class="title" x="48" y="48">DT Guardian — SGAM Data, Energy &amp; Money (Challenge 03)</text>
  <text class="subtitle" x="48" y="72">Offline Dynamic Operating Envelope + fair local execution
    layer for low-income Indian neighbourhoods (non-EV default)</text>

  <!-- Legend Bar -->
  <rect x="48" y="90" width="1504" height="44" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>
  <line x1="72" y1="112" x2="112" y2="112" stroke="#2563eb" stroke-width="3"
        marker-end="url(#arr-data)"/>
  <text class="legend-lbl" x="122" y="116">Data &amp; Telemetry (Blue)</text>

  <line x1="340" y1="112" x2="380" y2="112" stroke="#059669" stroke-width="3"
        marker-end="url(#arr-energy)"/>
  <text class="legend-lbl" x="390" y="116">Energy &amp; Control (Emerald)</text>

  <line x1="635" y1="112" x2="675" y2="112" stroke="#d97706" stroke-width="3"
        stroke-dasharray="7 4" marker-end="url(#arr-money)"/>
  <text class="legend-lbl" x="685" y="116">Money &amp; Governance (Amber)</text>

  <rect x="960" y="100" width="572" height="24" rx="12"
        fill="#fff7ed" stroke="#fdba74" stroke-width="1"/>
  <text class="disclaimer" x="1246" y="116"
        text-anchor="middle">Proposed open interface — no Schneider Electric partnership implied</text>

  <!-- =================================================================== -->
  <!-- SGAM Layer 4: Enterprise / Market                                   -->
  <!-- =================================================================== -->
  <rect x="48" y="156" width="1504" height="162" rx="10" fill="#fffbeb" stroke="#fcd34d" stroke-width="1.5"/>
  <rect x="48" y="156" width="210" height="162" rx="10" fill="#fef3c7" stroke="#fcd34d" stroke-width="1.5"/>
  <text class="band-label" x="68" y="218" fill="#92400e">SGAM LAYER 4</text>
  <text class="node-title" x="68" y="242" fill="#78350f">Enterprise / Market</text>
  <text class="band-sub" x="68" y="264">PROPOSED roles only</text>
  <text class="band-sub" x="68" y="280">No pilot or LOI today</text>

  <!-- L4 Node 1: DISCOM / Funder -->
  <rect x="290" y="178" width="360" height="118" rx="8" fill="#ffffff" stroke="#d97706" stroke-width="1.5"/>
  <rect x="306" y="190" width="128" height="20" rx="10" fill="#fef3c7"/>
  <text class="pill" x="370" y="204" text-anchor="middle" fill="#92400e">PROPOSED GOVERNANCE</text>
  <text class="node-title" x="306" y="229">DISCOM / Utility Funder</text>
  <text class="node-body" x="306" y="249">Owns DT, LV network, RDSS meter data</text>
  <text class="node-body" x="306" y="267">Lean Core pumps-only: ₹40,000 capex</text>
  <text class="node-mono" x="306" y="285">₹6.93 / hh / mo funder cost (not a bill)</text>

  <!-- L4 Node 2: SHG / Local Cooperative -->
  <rect x="690" y="178" width="390" height="118" rx="8" fill="#ffffff" stroke="#d97706" stroke-width="1.5"/>
  <rect x="706" y="190" width="120" height="20" rx="10" fill="#fef3c7"/>
  <text class="pill" x="766" y="204" text-anchor="middle" fill="#92400e">COMMUNITY O&amp;M</text>
  <text class="node-title" x="706" y="229">SHG / Cooperative Operator</text>
  <text class="node-body" x="706" y="249">First-line checks, consent register, Stop-the-Line</text>
  <text class="node-body" x="706" y="267">Water operator veto · SMS requests only</text>
  <text class="node-mono" x="706" y="285">SHG O&amp;M share: ₹1,750 / DT / mo (all tiers)</text>

  <!-- L4 Node 3: Proposed Credits / EaaS -->
  <rect x="1120" y="178" width="400" height="118" rx="8" fill="#ffffff" stroke="#d97706" stroke-width="1.5"/>
  <rect x="1136" y="190" width="142" height="20" rx="10" fill="#fef3c7"/>
  <text class="pill" x="1207" y="204" text-anchor="middle" fill="#92400e">NO TARIFF APPROVED</text>
  <text class="node-title" x="1136" y="229">Proposed Credits / EaaS</text>
  <text class="node-body" x="1136" y="249">Optional cooperative credits or Energy-as-a-Service</text>
  <text class="node-body" x="1136" y="267">for critical-bus BESS (separate Gate 2 owner)</text>
  <text class="node-mono" x="1136" y="285">2nd-life viable only at &lt;= 0.542x new DC</text>

  <!-- L4 horizontal money arrows -->
  <line x1="650" y1="237" x2="688" y2="237" stroke="#d97706" stroke-width="2.5"
        stroke-dasharray="6 4" marker-end="url(#arr-money)"/>
  <line x1="1080" y1="237" x2="1118" y2="237" stroke="#d97706" stroke-width="2.5"
        stroke-dasharray="6 4" marker-end="url(#arr-money)"/>

  <!-- =================================================================== -->
  <!-- SGAM Layer 3: Comm / Info (Open Interface)                          -->
  <!-- =================================================================== -->
  <rect x="48" y="346" width="1504" height="152" rx="10" fill="#eff6ff" stroke="#93c5fd" stroke-width="1.5"/>
  <rect x="48" y="346" width="210" height="152" rx="10" fill="#dbeafe" stroke="#93c5fd" stroke-width="1.5"/>
  <text class="band-label" x="68" y="400" fill="#1e40af">SGAM LAYER 3</text>
  <text class="node-title" x="68" y="424" fill="#1e3a8a">Comm / Info</text>
  <text class="node-title" x="68" y="442" fill="#1e3a8a">Open Interface</text>
  <text class="band-sub" x="68" y="464">Optional publish-only</text>
  <text class="band-sub" x="68" y="480">Never blocks local loop</text>

  <!-- L3 Node 1: DCAM Gate -->
  <rect x="290" y="368" width="360" height="108" rx="8" fill="#ffffff" stroke="#2563eb" stroke-width="1.5"/>
  <rect x="306" y="380" width="96" height="20" rx="10" fill="#dbeafe"/>
  <text class="pill" x="354" y="394" text-anchor="middle" fill="#1e40af">IMPLEMENTED</text>
  <text class="node-title" x="306" y="419">DCAM Quality Gate</text>
  <text class="node-body" x="306" y="439">Range, spike (&gt;8 K), flatline (&gt;=8), zero-mean guard</text>
  <text class="node-mono" x="306" y="458">src/dtg/data_quality.py</text>

  <!-- L3 Node 2: CIM / Event Frames & Audit -->
  <rect x="690" y="368" width="390" height="108" rx="8" fill="#ffffff" stroke="#2563eb" stroke-width="1.5"/>
  <rect x="706" y="380" width="136" height="20" rx="10" fill="#dbeafe"/>
  <text class="pill" x="774" y="394" text-anchor="middle" fill="#1e40af">DPDP + HASH CHAIN</text>
  <text class="node-title" x="706" y="419">CIM / Event Frames &amp; Audit</text>
  <text class="node-body" x="706" y="439">PII allowlist minimizer; SHA-256 append-only log</text>
  <text class="node-mono" x="706" y="458">OVER_TEMP · OUTAGE · INSUFFICIENT_FLEX</text>

  <!-- L3 Node 3: Optional OpenADR 3 / CSIP-AUS -->
  <rect x="1120" y="368" width="400" height="108" rx="8" fill="#ffffff"
        stroke="#2563eb" stroke-width="1.5" stroke-dasharray="6 4"/>
  <rect x="1136" y="380" width="176" height="20" rx="10" fill="#fff7ed"/>
  <text class="pill" x="1224" y="394" text-anchor="middle" fill="#9a3412">PROPOSED OPEN INTERFACE</text>
  <text class="node-title" x="1136" y="419">OpenADR 3 / CSIP-AUS</text>
  <text class="node-body" x="1136" y="439">Optional mTLS / IEC 62351-aligned export only</text>
  <text class="node-mono" x="1136" y="458">IMPORT_CAPACITY_LIMIT · opModImpLimW</text>

  <!-- L3 horizontal data arrows -->
  <line x1="650" y1="422" x2="688" y2="422" stroke="#2563eb" stroke-width="2.5"
        marker-end="url(#arr-data)"/>
  <line x1="1080" y1="422" x2="1118" y2="422" stroke="#2563eb" stroke-width="2.5"
        stroke-dasharray="6 4" marker-end="url(#arr-data)"/>

  <!-- =================================================================== -->
  <!-- SGAM Layer 2: Station / Local Offline Control                       -->
  <!-- =================================================================== -->
  <rect x="48" y="526" width="1504" height="162" rx="10" fill="#ecfdf5" stroke="#6ee7b7" stroke-width="1.5"/>
  <rect x="48" y="526" width="210" height="162" rx="10" fill="#d1fae5" stroke="#6ee7b7" stroke-width="1.5"/>
  <text class="band-label" x="68" y="588" fill="#065f46">SGAM LAYER 2</text>
  <text class="node-title" x="68" y="612" fill="#064e3b">Station / Local</text>
  <text class="node-title" x="68" y="630" fill="#064e3b">Offline Control</text>
  <text class="band-sub" x="68" y="652">Runs with no network</text>
  <text class="band-sub" x="68" y="668">171.5 MB peak · 1.3 s max</text>

  <!-- L2 Node 1: Forecaster & Thermal Twin -->
  <rect x="290" y="548" width="360" height="118" rx="8" fill="#ffffff" stroke="#059669" stroke-width="1.5"/>
  <rect x="306" y="560" width="128" height="20" rx="10" fill="#d1fae5"/>
  <text class="pill" x="370" y="574" text-anchor="middle" fill="#065f46">EDGE MODELS (LOCAL)</text>
  <text class="node-title" x="306" y="599">Thermal twin · archived MILP</text>
  <text class="node-body" x="306" y="619">Quantile GBM · 24 h outage foresight</text>
  <text class="node-body" x="306" y="637">1.9 MB NeighbourhoodForecaster</text>
  <text class="node-mono" x="306" y="655">Independent benchmark only · 14.2 ms</text>

  <!-- L2 Node 2: Causal Solver-free reserve_flex -->
  <rect x="690" y="548" width="390" height="118" rx="8" fill="#ffffff" stroke="#059669" stroke-width="1.5"/>
  <rect x="706" y="560" width="144" height="20" rx="10" fill="#d1fae5"/>
  <text class="pill" x="778" y="574" text-anchor="middle" fill="#065f46">RESERVE STUDY</text>
  <text class="node-title" x="706" y="599">Solver-free reserve_flex</text>
  <text class="node-body" x="706" y="619">EV and pump rule · future outages hidden</text>
  <text class="node-body" x="706" y="637">36/36 hit the battery-only shortfall bound</text>
  <text class="node-mono" x="706" y="655">Bound excludes network constraints</text>

  <!-- L2 Node 3: Hard-locked Relay Interlock -->
  <rect x="1120" y="548" width="400" height="118" rx="8" fill="#ffffff" stroke="#047857" stroke-width="2"/>
  <rect x="1136" y="560" width="160" height="20" rx="10" fill="#fee2e2"/>
  <text class="pill" x="1216" y="574" text-anchor="middle" fill="#991b1b">PHYSICAL SAFETY BOUNDARY</text>
  <text class="node-title" x="1136" y="599">Proposed relay interlock</text>
  <text class="node-body" x="1136" y="619">check_actions forbids Tier.T0 in software;</text>
  <text class="node-body" x="1136" y="637">a physical bypass would be separate</text>
  <text class="node-mono" x="1136" y="655">Not a certified protection relay</text>

  <!-- L2 horizontal control arrows -->
  <line x1="650" y1="607" x2="688" y2="607" stroke="#059669" stroke-width="2.5"
        marker-end="url(#arr-energy)"/>
  <line x1="1080" y1="607" x2="1118" y2="607" stroke="#059669" stroke-width="2.5"
        marker-end="url(#arr-energy)"/>

  <!-- =================================================================== -->
  <!-- SGAM Layer 1: Process / Field                                       -->
  <!-- =================================================================== -->
  <rect x="48" y="716" width="1504" height="162" rx="10" fill="#f1f5f9" stroke="#94a3b8" stroke-width="1.5"/>
  <rect x="48" y="716" width="210" height="162" rx="10" fill="#e2e8f0" stroke="#94a3b8" stroke-width="1.5"/>
  <text class="band-label" x="68" y="778" fill="#334155">SGAM LAYER 1</text>
  <text class="node-title" x="68" y="802" fill="#0f172a">Process / Field</text>
  <text class="band-sub" x="68" y="824">Simulated 200 kVA DT</text>
  <text class="band-sub" x="68" y="840">No in-home relays (Lean)</text>

  <!-- L1 Node 1: RDSS DT Meter & Solar PV -->
  <rect x="290" y="738" width="360" height="118" rx="8" fill="#ffffff" stroke="#64748b" stroke-width="1.5"/>
  <text class="node-title" x="306" y="766">RDSS DT Meter &amp; Solar PV</text>
  <text class="node-body" x="306" y="788">Existing 200 kVA DT meter (assumed via Gate 0)</text>
  <text class="node-body" x="306" y="806">Shared rooftop solar PV generation feed</text>
  <text class="node-mono" x="306" y="832">15-min V, I, kVA, OTI, ATI readings</text>

  <!-- L1 Node 2: 4 Community Pumps (T3) -->
  <rect x="690" y="738" width="390" height="118" rx="8" fill="#ffffff" stroke="#059669" stroke-width="1.5"/>
  <text class="node-title" x="706" y="766">4 Community Water Pumps (T3)</text>
  <text class="node-body" x="706" y="788">4 x 3.7 kW starters shifted into solar/off-peak</text>
  <text class="node-body" x="706" y="806">315 connected households (no resident bill)</text>
  <text class="node-mono" x="706" y="832">Lean Core default: ₹0 in-home relays</text>

  <!-- L1 Node 3: Clinic / Telecom T0 Bus + 30 kWh BESS -->
  <rect x="1120" y="738" width="400" height="118" rx="8" fill="#ffffff" stroke="#047857" stroke-width="1.5"/>
  <text class="node-title" x="1136" y="766">Clinic / Telecom T0 Bus + 30 kWh BESS</text>
  <text class="node-body" x="1136" y="788">Backup ends at the usable charge limit</text>
  <text class="node-body" x="1136" y="806">Optional Gate 2 BESS for outage islanding</text>
  <text class="node-mono" x="1136" y="832">New LFP ₹580,375 vs 2nd-life ₹677,303</text>

  <!-- =================================================================== -->
  <!-- Cross-Layer Vertical Arrows                                         -->
  <!-- =================================================================== -->

  <!-- Field -> Comm/Info: RDSS meter telemetry (Blue Data) routed along left column -->
  <path d="M 355 738 L 355 674 M 355 548 L 355 479" stroke="#2563eb" stroke-width="2.5"
        fill="none" marker-end="url(#arr-data)"/>
  <rect x="362" y="500" width="94" height="18" rx="4" fill="#eff6ff"/>
  <text class="edge-lbl-data" x="366" y="513">RDSS meter data</text>

  <!-- Comm/Info -> Station: validated stream (Blue Data) -->
  <line x1="470" y1="476" x2="470" y2="545" stroke="#2563eb" stroke-width="2.5"
        marker-end="url(#arr-data)"/>
  <text class="edge-lbl-data" x="478" y="514">Clean stream</text>

  <!-- Station -> Comm/Info: Event Frames & Audit (Blue Data) -->
  <line x1="885" y1="548" x2="885" y2="479" stroke="#2563eb" stroke-width="2.5"
        marker-end="url(#arr-data)"/>
  <text class="edge-lbl-data" x="893" y="514">Event Frames / Audit</text>

  <!-- Station -> Field: Pump control (Emerald Energy/Control) -->
  <line x1="885" y1="666" x2="885" y2="735" stroke="#059669" stroke-width="2.5"
        marker-end="url(#arr-energy)"/>
  <text class="edge-lbl-energy" x="893" y="706">T3 shift / DOE</text>

  <!-- Station -> Field: T0 hard-lock & BESS dispatch (Emerald Energy/Control) -->
  <line x1="1320" y1="666" x2="1320" y2="735" stroke="#059669" stroke-width="2.5"
        marker-end="url(#arr-energy)"/>
  <text class="edge-lbl-energy" x="1328" y="706">T0 bypass + BESS</text>

  <!-- Comm/Info -> Enterprise: Optional aggregate publish (Blue Data dashed) -->
  <line x1="1320" y1="368" x2="1320" y2="299" stroke="#2563eb" stroke-width="2.5"
        stroke-dasharray="6 4" marker-end="url(#arr-data)"/>
  <text class="edge-lbl-data" x="1328" y="338">Optional OpenADR / CSIP</text>

  <!-- Enterprise -> Comm/Info: Governance & Stop-the-Line (Amber dashed) -->
  <line x1="470" y1="296" x2="470" y2="365" stroke="#d97706" stroke-width="2.5"
        stroke-dasharray="6 4" marker-end="url(#arr-money)"/>
  <text class="edge-lbl-money" x="478" y="338">Gate 0 DSA / limits</text>

  <line x1="885" y1="296" x2="885" y2="365" stroke="#d97706" stroke-width="2.5"
        stroke-dasharray="6 4" marker-end="url(#arr-money)"/>
  <text class="edge-lbl-money" x="893" y="338">Consent &amp; Stop-the-Line</text>

  <!-- Footer -->
  <rect x="48" y="902" width="1504" height="54" rx="8" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>
  <text class="foot" x="72" y="925">Evidence note: Simulation &amp; public-dataset benchmarks only (R84–R87).
    Costs are public list/tender assumptions, not quotes. No pilot or LOI today.</text>
  <text class="foot" x="72" y="944">Proposed open interface — no Schneider Electric partnership implied.
    Deterministic output of scripts/gen_sgam_diagram.py (no external URLs or timestamps).</text>
</svg>
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Fail if docs/submission/assets/sgam-flows.svg differs from generated bytes.",
    )
    args = parser.parse_args(argv)

    expected = build_svg()

    if args.check:
        if not OUT_SVG.exists():
            print(f"MISSING: {OUT_SVG}", file=sys.stderr)
            return 1
        actual = OUT_SVG.read_text(encoding="utf-8")
        if actual != expected:
            print(f"DRIFT: {OUT_SVG} differs from scripts/gen_sgam_diagram.py", file=sys.stderr)
            return 1
        print(f"OK: {OUT_SVG} matches generator ({len(expected.encode('utf-8'))} bytes)")
        return 0

    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(expected, encoding="utf-8")
    print(f"WROTE: {OUT_SVG} ({len(expected.encode('utf-8'))} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
