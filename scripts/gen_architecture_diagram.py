#!/usr/bin/env python3
"""Generate a crisp 16:9 Schneider-aligned architecture SVG and PNG (YouNoodle Field 4).

Replaces the cramped horizontal Graphviz strip with a clean three-tier diagram:
  1. Utility Integration Layer (Proposed Open Interface: IEEE 2030.5 / CSIP-AUS, OCPP 2.0.1, OpenADR 3)
  2. Offline Edge Controller (Implemented deterministic simulation & dispatch loop + static replay)
  3. Neighbourhood Plant & Control Tiers (Simulated 200 kVA IS 1180 DT + conceptual critical bus)

Outputs:
  - docs/submission/assets/architecture.svg
  - docs/submission/assets/architecture.png (via headless Chrome when available)
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_SVG = ROOT / "docs" / "submission" / "assets" / "architecture.svg"
OUT_PNG = ROOT / "docs" / "submission" / "assets" / "architecture.png"

CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
)


def build_svg() -> str:
    """Return a deterministic 1600x900 SVG diagram."""
    return """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900" width="1600" height="900">
  <defs>
    <style>
      .bg { fill: #f8fafc; }
      .title { font: 700 26px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; fill: #0f172a; }
      .sub { font: 500 14.5px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; fill: #475569; }
      .tier-lbl {
        font: 700 13px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
        letter-spacing: .06em; text-transform: uppercase;
      }
      .box-title { font: 700 15px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; fill: #0f172a; }
      .box-body { font: 400 12.5px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; fill: #334155; }
      .box-mono { font: 600 11.5px ui-monospace, Menlo, monospace; fill: #1e3a8a; }
      .pill { font: 700 11px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; }
      .edge-lbl { font: 600 11.5px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; fill: #475569; }
      .foot { font: 500 12px system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; fill: #475569; }
    </style>
    <marker id="arrow" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#475569"/>
    </marker>
    <marker id="arrow-teal" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#0f766e"/>
    </marker>
    <marker id="arrow-amber" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#b45309"/>
    </marker>
    <marker id="arrow-blue" viewBox="0 0 10 10" refX="8.5" refY="5"
            markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M 0 1.5 L 8.5 5 L 0 8.5 z" fill="#1d4ed8"/>
    </marker>
  </defs>

  <rect width="1600" height="900" class="bg"/>

  <!-- Header -->
  <text x="56" y="48" class="title">DT Guardian · Two-Layer Offline Edge Architecture</text>
  <text x="56" y="74" class="sub">
    Last-mile execution inside one DT thermal envelope beneath utility DERMS — offline-first, deterministic
  </text>

  <!-- Legend pills top-right -->
  <rect x="1065" y="30" width="155" height="28" rx="14"
        fill="#dcfce7" stroke="#16a34a" stroke-width="1.2"/>
  <text x="1142" y="48" text-anchor="middle" class="pill" fill="#166534">IMPLEMENTED IN CODE</text>
  <rect x="1235" y="30" width="160" height="28" rx="14"
        fill="#e0f2fe" stroke="#0284c7" stroke-width="1.2" stroke-dasharray="5 3"/>
  <text x="1315" y="48" text-anchor="middle" class="pill" fill="#075985">PROPOSED INTERFACE</text>
  <rect x="1410" y="30" width="136" height="28" rx="14"
        fill="#fef3c7" stroke="#d97706" stroke-width="1.2"/>
  <text x="1478" y="48" text-anchor="middle" class="pill" fill="#92400e">SIMULATED PLANT</text>

  <!-- ================= TIER 1: UTILITY INTEGRATION ================= -->
  <rect x="56" y="102" width="1488" height="148" rx="14"
        fill="#f0f9ff" stroke="#7dd3fc" stroke-width="1.5" stroke-dasharray="7 4"/>
  <text x="78" y="128" class="tier-lbl" fill="#0369a1">
    Tier 1 · Utility &amp; Aggregator Layer (Proposed Interface — Never Required for Edge Control)
  </text>

  <rect x="80" y="144" width="380" height="86" rx="10"
        fill="#ffffff" stroke="#0284c7" stroke-width="1.4" stroke-dasharray="5 3"/>
  <text x="100" y="170" class="box-title">DISCOM / Utility DERMS &amp; ADMS</text>
  <text x="100" y="192" class="box-body">e.g. EcoStruxure DERMS / One Digital Grid</text>
  <text x="100" y="212" class="box-body">Consumes per-DT headroom &amp; reinforcement alerts</text>

  <rect x="505" y="144" width="540" height="86" rx="10"
        fill="#ffffff" stroke="#0284c7" stroke-width="1.6"/>
  <text x="525" y="170" class="box-title">Proposed Per-DT Constraint Contract (v0.1 JSON Schema)</text>
  <text x="525" y="192" class="box-mono">src/dtg/interface/dt-constraint.schema.json</text>
  <text x="525" y="212" class="box-body">
    15-min kva_cap · forecast p10/p50/p90 · binding_constraint · INSUFFICIENT_FLEX
  </text>

  <rect x="1090" y="144" width="430" height="86" rx="10"
        fill="#ffffff" stroke="#0284c7" stroke-width="1.4" stroke-dasharray="5 3"/>
  <text x="1110" y="170" class="box-title">Proposed Protocol Mapping (Public Schemas)</text>
  <text x="1110" y="192" class="box-body">• IEEE 2030.5 + CSIP-AUS (opModImpLimW)</text>
  <text x="1110" y="212" class="box-body">• OCPP 2.0.1 (SetChargingProfile) · OpenADR 3 (KVA)</text>

  <line x1="505" y1="187" x2="464" y2="187" stroke="#1d4ed8" stroke-width="2"
        marker-end="url(#arrow-blue)"/>
  <line x1="1045" y1="187" x2="1086" y2="187" stroke="#1d4ed8" stroke-width="2"
        marker-end="url(#arrow-blue)"/>

  <!-- ================= TIER 2: OFFLINE EDGE CONTROLLER ================= -->
  <rect x="56" y="276" width="1488" height="328" rx="14"
        fill="#ecfdf5" stroke="#6ee7b7" stroke-width="1.8"/>
  <text x="78" y="303" class="tier-lbl" fill="#047857">
    Tier 2 · Offline Edge Controller — Implemented 15-Min Deterministic Closed Loop (No Cloud Dependency)
  </text>

  <!-- Observe -->
  <rect x="80" y="328" width="215" height="122" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
  <text x="98" y="354" class="box-title">1 · Observe</text>
  <text x="98" y="376" class="box-body">• DT meter P, Q, V</text>
  <text x="98" y="396" class="box-body">• Thermal state &amp; ambient</text>
  <text x="98" y="416" class="box-body">• BESS SoC &amp; supply flag</text>
  <text x="98" y="436" class="box-body">• Endpoint consent/online</text>

  <!-- Forecast -->
  <rect x="335" y="320" width="275" height="96" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
  <text x="353" y="346" class="box-title">2a · Forecast + Uncertainty</text>
  <text x="353" y="368" class="box-body">Quantile LightGBM (P10/P50/P90)</text>
  <text x="353" y="388" class="box-body">+ Rolling CQR / opt-in ACI</text>
  <text x="353" y="406" class="box-mono">CQR/ACI calibrated (forecast.md)</text>

  <!-- Thermal Envelope -->
  <rect x="335" y="432" width="275" height="104" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
  <text x="353" y="458" class="box-title">2b · Thermal Envelope</text>
  <text x="353" y="480" class="box-body">IEC 60076-7 / IS 2026-7 twin</text>
  <text x="353" y="500" class="box-body">PSPCL IS 1180 (95 °C / 120 °C)</text>
  <text x="353" y="520" class="box-mono">Annex C validated (thermal-method)</text>

  <!-- Plan (MILP) -->
  <rect x="645" y="322" width="305" height="132" rx="10"
        fill="#d1fae5" stroke="#047857" stroke-width="2"/>
  <text x="665" y="350" class="box-title">3 · Plan (24 h Rolling MILP)</text>
  <text x="665" y="372" class="box-body">HiGHS solver (mip_max_nodes = 1000)</text>
  <text x="665" y="392" class="box-body">• Two-tier VoLL + thermal ageing</text>
  <text x="665" y="412" class="box-body">• Reverse-flow &amp; lumped LV voltage</text>
  <text x="665" y="432" class="box-body">• Heat-alert reserve &amp; 7-day fairness</text>

  <!-- Fail-safe -->
  <rect x="645" y="476" width="305" height="108" rx="10"
        fill="#fffbeb" stroke="#d97706" stroke-width="1.5"/>
  <text x="665" y="502" class="box-title">3b · Deterministic Fail-Safe</text>
  <text x="665" y="524" class="box-body">1. Greedy slack-first priority cascade</text>
  <text x="665" y="544" class="box-body">2. Checked hold plan + 0.9 pu cap</text>
  <text x="665" y="564" class="box-body">3. Raises INSUFFICIENT_FLEX alert</text>

  <!-- Guard -->
  <rect x="995" y="328" width="245" height="122" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
  <text x="1013" y="354" class="box-title">4 · Safety &amp; Rights Guard</text>
  <text x="1013" y="376" class="box-body">• T0 critical bus NEVER cut</text>
  <text x="1013" y="396" class="box-body">• Direct vs opt-in duration caps</text>
  <text x="1013" y="416" class="box-body">• Heat-alert vulnerable cooling</text>
  <text x="1013" y="436" class="box-body">• Re-checked inside plant.step</text>

  <!-- Audit & Replay -->
  <rect x="1280" y="328" width="240" height="248" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.5"/>
  <text x="1298" y="356" class="box-title">5 · Audit &amp; Replay UI</text>
  <text x="1298" y="382" class="box-body">• Per-action WhyRecord JSONL</text>
  <text x="1298" y="404" class="box-body">• Deterministic CSV + SHA-256</text>
  <text x="1298" y="426" class="box-body">• Static offline DISCOM replay</text>
  <text x="1298" y="446" class="box-mono">  (dtg.dashboard.build)</text>
  <text x="1298" y="472" class="box-body">• Exports constraint JSON</text>
  <text x="1298" y="492" class="box-mono">  (dtg.interface.constraint)</text>
  <text x="1298" y="522" class="box-body">No network or cloud required</text>
  <text x="1298" y="542" class="box-body">to plan, dispatch or inspect.</text>

  <!-- Arrows inside Tier 2 -->
  <line x1="295" y1="368" x2="331" y2="368" stroke="#0f766e" stroke-width="1.8"
        marker-end="url(#arrow-teal)"/>
  <line x1="295" y1="420" x2="331" y2="472" stroke="#0f766e" stroke-width="1.8"
        marker-end="url(#arrow-teal)"/>
  <line x1="610" y1="368" x2="641" y2="368" stroke="#0f766e" stroke-width="1.8"
        marker-end="url(#arrow-teal)"/>
  <line x1="610" y1="484" x2="641" y2="424" stroke="#0f766e" stroke-width="1.8"
        marker-end="url(#arrow-teal)"/>
  <line x1="797" y1="454" x2="797" y2="472" stroke="#b45309" stroke-width="1.8"
        marker-end="url(#arrow-amber)"/>
  <text x="807" y="468" class="edge-lbl">on timeout/infeasible</text>
  <line x1="950" y1="386" x2="991" y2="386" stroke="#0f766e" stroke-width="1.8"
        marker-end="url(#arrow-teal)"/>
  <line x1="950" y1="530" x2="1080" y2="454" stroke="#b45309" stroke-width="1.6"
        marker-end="url(#arrow-amber)"/>
  <line x1="1240" y1="386" x2="1276" y2="386" stroke="#0f766e" stroke-width="1.8"
        marker-end="url(#arrow-teal)"/>

  <!-- Publish upward to Tier 1 -->
  <path d="M 1400 328 L 1400 282 L 775 282 L 775 234" fill="none" stroke="#1d4ed8"
        stroke-width="1.8" stroke-dasharray="5 3" marker-end="url(#arrow-blue)"/>
  <text x="1030" y="270" class="edge-lbl" fill="#1e40af">
    publish constraint JSON (read-only / optional downstream)
  </text>

  <!-- ================= TIER 3: NEIGHBOURHOOD PLANT ================= -->
  <rect x="56" y="630" width="1488" height="206" rx="14"
        fill="#fffbeb" stroke="#fcd34d" stroke-width="1.6"/>
  <text x="78" y="657" class="tier-lbl" fill="#92400e">
    Tier 3 · Simulated Neighbourhood &amp; Physical Scope (Real Lucknow Weather + Synthetic Loads)
  </text>

  <rect x="80" y="676" width="300" height="138" rx="10"
        fill="#ffffff" stroke="#d97706" stroke-width="1.4"/>
  <text x="98" y="702" class="box-title">200 kVA DT &amp; Feeder Proxy</text>
  <text x="98" y="724" class="box-body">• 340 connections (eMARC + BEE)</text>
  <text x="98" y="744" class="box-body">• ESMI-calibrated outage draws</text>
  <text x="98" y="764" class="box-body">• Lumped 3-feeder ΔV &amp; PV export</text>
  <text x="98" y="784" class="box-body">  (OpenDSS AC flow: post-hackathon)</text>

  <rect x="396" y="676" width="244" height="138" rx="10"
        fill="#fef2f2" stroke="#dc2626" stroke-width="1.5"/>
  <text x="412" y="702" class="box-title">T0 · Critical Bus (Protected)</text>
  <text x="412" y="724" class="box-body">Clinic, telecom, cooling centre</text>
  <text x="412" y="744" class="box-body">NEVER targeted for curtailment</text>
  <text x="412" y="764" class="box-body">+ Optional BESS (30 kWh / 15 kW)</text>
  <text x="412" y="784" class="box-body">[Conceptual isolation boundary]</text>

  <rect x="656" y="676" width="276" height="138" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.4"/>
  <text x="674" y="702" class="box-title">T1/T2 · Livelihood &amp; Opt-In</text>
  <text x="674" y="724" class="box-body">• T1 Livelihood: shops &amp; lighting</text>
  <text x="674" y="744" class="box-body">  (protected above comfort)</text>
  <text x="674" y="764" class="box-body">• T2 Opt-in: residential ACs</text>
  <text x="674" y="784" class="box-body">  (hard daily cap + 7-day fairness)</text>

  <rect x="948" y="676" width="286" height="138" rx="10"
        fill="#ffffff" stroke="#0f766e" stroke-width="1.4"/>
  <text x="966" y="702" class="box-title">T3 · Time-Flexible Direct</text>
  <text x="966" y="724" class="box-body">• 20 e-rickshaw EVSEs &amp; 4 pumps</text>
  <text x="966" y="744" class="box-body">  (solar-shifted direct setpoints)</text>
  <text x="966" y="764" class="box-body">• Behavioural (control level, not T3):</text>
  <text x="966" y="784" class="box-body">  SMS/WhatsApp advisory; non-firm</text>

  <rect x="1250" y="676" width="270" height="138" rx="10"
        fill="#f1f5f9" stroke="#64748b" stroke-width="1.3" stroke-dasharray="5 3"/>
  <text x="1268" y="702" class="box-title">Next Stage (Gate 0–2)</text>
  <text x="1268" y="724" class="box-body">• Gate 0: RDSS meter shadow</text>
  <text x="1268" y="744" class="box-body">• Field gateway &amp; relays</text>
  <text x="1268" y="764" class="box-body">• Electrical SLD &amp; safety</text>
  <text x="1268" y="784" class="box-body">  approvals (#50)</text>

  <!-- Vertical closed-loop arrows between Tier 2 and Tier 3 -->
  <line x1="188" y1="676" x2="188" y2="454" stroke="#475569" stroke-width="2"
        marker-end="url(#arrow)"/>
  <text x="196" y="618" class="edge-lbl">simulated meter &amp; state</text>

  <line x1="1118" y1="450" x2="1118" y2="616" stroke="#0f766e" stroke-width="2"/>
  <line x1="1118" y1="616" x2="794" y2="616" stroke="#0f766e" stroke-width="2"/>
  <line x1="794" y1="616" x2="794" y2="672" stroke="#0f766e" stroke-width="2"
        marker-end="url(#arrow-teal)"/>
  <line x1="1091" y1="616" x2="1091" y2="672" stroke="#0f766e" stroke-width="2"
        marker-end="url(#arrow-teal)"/>
  <text x="895" y="610" class="edge-lbl" fill="#047857">validated dispatch setpoints</text>

  <!-- Footer -->
  <text x="56" y="870" class="foot">
    Scope note: Deterministic software simulation (real Open-Meteo ERA5 weather; synthetic calibrated loads).
    No Schneider/DISCOM agreement implied.
  </text>
</svg>
"""


def find_chrome() -> str | None:
    for cand in CHROME_CANDIDATES:
        if Path(cand).exists():
            return cand
        found = shutil.which(cand)
        if found:
            return found
    return None


def render_png(svg_path: Path, png_path: Path) -> bool:
    chrome = find_chrome()
    if chrome is None:
        return False
    html_text = (
        "<!DOCTYPE html><html><body style='margin:0;padding:0;background:#f8fafc;'>"
        f"<img src='{svg_path.resolve().as_uri()}' style='width:1600px;height:900px;display:block;'/>"
        "</body></html>"
    )
    with tempfile.TemporaryDirectory() as tmp:
        html_file = Path(tmp) / "arch.html"
        html_file.write_text(html_text, encoding="utf-8")
        proc = subprocess.run(
            [
                chrome,
                "--headless",
                "--disable-gpu",
                "--window-size=1600,900",
                f"--screenshot={png_path}",
                html_file.as_uri(),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        return proc.returncode == 0 and png_path.exists()


def main() -> int:
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(build_svg(), encoding="utf-8")
    ok = render_png(OUT_SVG, OUT_PNG)
    print(f"wrote {OUT_SVG} ({OUT_SVG.stat().st_size} bytes)")
    if ok:
        print(f"wrote {OUT_PNG} ({OUT_PNG.stat().st_size} bytes)")
    else:
        print("warning: Chrome not found or PNG render failed; SVG written cleanly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
