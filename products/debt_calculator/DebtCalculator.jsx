/*
 * DebtCalculator.jsx — Layer 6, Product 2 (React, public-facing).
 *
 * Public 8-field estimator of annual ₹ "profit leakage". Single-file React component.
 * The formula and constants MIRROR products/debt_calculator/calculator.py, which is the
 * tested source of truth. Deterministic — no ML/LLM (CLAUDE.md §4). NO browser storage;
 * React state only; nothing persisted or transmitted.
 *
 * A non-technical user should complete this in under 3 minutes.
 */

const { useState, useMemo } = React;

// ── Constants (mirror calculator.py) ─────────────────────────────────────────
const COST_OF_CAPITAL = 0.12;
const BENCHMARK_DSO = 45;
const INVENTORY_HOLDING_RATE = 0.2;
const MANUAL_HOURLY_COST = 600;
const DAYS_PER_YEAR = 365;
const WEEKS_PER_YEAR = 52;

const REVENUE_BANDS = {
  "Under ₹1 Cr": 5_000_000,
  "₹1–5 Cr": 30_000_000,
  "₹5–25 Cr": 150_000_000,
  "₹25–100 Cr": 600_000_000,
  "Over ₹100 Cr": 1_500_000_000,
};
const SECTOR_FACTORS = { Manufacturing: 1.0, "Trading / Distribution": 1.05, Services: 0.9, Other: 1.0 };
const GST_LEAK_RATE = { Good: 0.0, Average: 0.001, Poor: 0.003 };
const AR_STATUS_RATE = { Healthy: 0.0, Stretched: 0.0015, Critical: 0.004 };

function round2(x) { return Math.round(x * 100) / 100; }

// Returns { total, pct, components } or throws Error(message) on invalid input.
function estimate(inp) {
  if (!(inp.revenueBand in REVENUE_BANDS)) throw new Error("Choose a revenue band.");
  if (!(inp.sector in SECTOR_FACTORS)) throw new Error("Choose a sector.");
  if (!(inp.gst in GST_LEAK_RATE)) throw new Error("Choose a GST compliance rating.");
  if (!(inp.ar in AR_STATUS_RATE)) throw new Error("Choose an AR aging status.");

  const nums = { dso: inp.dso, inventory: inp.inventory, slob: inp.slob, hours: inp.hours };
  for (const [k, v] of Object.entries(nums)) {
    if (v === "" || v === null || v === undefined || isNaN(Number(v))) throw new Error(`Enter a number for ${k}.`);
    if (Number(v) < 0) throw new Error(`${k} cannot be negative.`);
  }
  const dso = Number(inp.dso), inventory = Number(inp.inventory), slob = Number(inp.slob), hours = Number(inp.hours);
  if (dso > 365) throw new Error("DSO must be between 0 and 365 days.");
  if (slob > 100) throw new Error("SLOB % must be between 0 and 100.");
  if (hours > 168) throw new Error("Manual hours/week must be between 0 and 168.");

  const revenue = REVENUE_BANDS[inp.revenueBand];
  const recv = (revenue * Math.max(dso - BENCHMARK_DSO, 0)) / DAYS_PER_YEAR * COST_OF_CAPITAL;
  const slobDrag = inventory * (slob / 100) * INVENTORY_HOLDING_RATE;
  const manual = hours * WEEKS_PER_YEAR * MANUAL_HOURLY_COST;
  const gst = revenue * GST_LEAK_RATE[inp.gst];
  const arProv = revenue * AR_STATUS_RATE[inp.ar];
  const total = (recv + slobDrag + manual + gst + arProv) * SECTOR_FACTORS[inp.sector];

  return {
    total: round2(total),
    pct: revenue ? round2((total / revenue) * 100) : 0,
    revenue,
    components: {
      "Slow collections (financing)": round2(recv),
      "Slow / obsolete inventory": round2(slobDrag),
      "Manual reporting time": round2(manual),
      "Blocked GST credit": round2(gst),
      "Receivables provision": round2(arProv),
    },
  };
}

const fmtINR = (v) =>
  "₹" + Number(v).toLocaleString("en-IN", { maximumFractionDigits: 0 });

function Field({ label, children }) {
  return (
    <label style={{ display: "block", marginBottom: 12 }}>
      <div style={{ fontWeight: 600, marginBottom: 4 }}>{label}</div>
      {children}
    </label>
  );
}

function DebtCalculator() {
  const [inp, setInp] = useState({
    revenueBand: "₹5–25 Cr", sector: "Manufacturing", dso: 60,
    inventory: 5000000, slob: 15, hours: 8, gst: "Average", ar: "Stretched",
  });
  const set = (k) => (e) => setInp((p) => ({ ...p, [k]: e.target.value }));

  const [result, error] = useMemo(() => {
    try { return [estimate(inp), ""]; } catch (e) { return [null, e.message]; }
  }, [inp]);

  const sel = { padding: 6, width: "100%", fontSize: 15 };

  return (
    <div style={{ maxWidth: 620, margin: "0 auto", fontFamily: "system-ui, sans-serif", color: "#1b2733" }}>
      <header style={{ borderBottom: "3px solid #C8A24B", paddingBottom: 8, marginBottom: 16 }}>
        <h1 style={{ margin: 0, color: "#0F2742" }}>Digital Debt Calculator</h1>
        <p style={{ color: "#5A6472", fontSize: 13, margin: "4px 0" }}>
          A 2-minute estimate of the profit leaking from your business each year.
        </p>
      </header>

      <Field label="1. Annual revenue band">
        <select style={sel} value={inp.revenueBand} onChange={set("revenueBand")}>
          {Object.keys(REVENUE_BANDS).map((b) => <option key={b}>{b}</option>)}
        </select>
      </Field>
      <Field label="2. Sector">
        <select style={sel} value={inp.sector} onChange={set("sector")}>
          {Object.keys(SECTOR_FACTORS).map((s) => <option key={s}>{s}</option>)}
        </select>
      </Field>
      <Field label="3. Days your customers take to pay (DSO)">
        <input style={sel} type="number" min="0" max="365" value={inp.dso} onChange={set("dso")} />
      </Field>
      <Field label="4. Total inventory value (₹)">
        <input style={sel} type="number" min="0" value={inp.inventory} onChange={set("inventory")} />
      </Field>
      <Field label="5. Slow-moving / obsolete stock (% of inventory)">
        <input style={sel} type="number" min="0" max="100" value={inp.slob} onChange={set("slob")} />
      </Field>
      <Field label="6. Manual reporting hours per week">
        <input style={sel} type="number" min="0" max="168" value={inp.hours} onChange={set("hours")} />
      </Field>
      <Field label="7. GST compliance rating">
        <select style={sel} value={inp.gst} onChange={set("gst")}>
          {Object.keys(GST_LEAK_RATE).map((g) => <option key={g}>{g}</option>)}
        </select>
      </Field>
      <Field label="8. Receivables (AR) aging status">
        <select style={sel} value={inp.ar} onChange={set("ar")}>
          {Object.keys(AR_STATUS_RATE).map((a) => <option key={a}>{a}</option>)}
        </select>
      </Field>

      {error ? (
        <div role="alert" style={{ color: "#B3261E", fontWeight: 600, marginTop: 12 }}>{error}</div>
      ) : (
        <div style={{ background: "#F4F1EA", borderLeft: "8px solid #B3261E", padding: 20, borderRadius: 8, marginTop: 12 }}>
          <div style={{ color: "#5A6472", fontSize: 14 }}>Estimated annual profit leakage</div>
          <div style={{ fontSize: 34, fontWeight: 800, color: "#B3261E" }}>{fmtINR(result.total)}</div>
          <div style={{ fontSize: 15 }}>≈ {result.pct}% of estimated revenue</div>
          <table style={{ width: "100%", marginTop: 12, borderCollapse: "collapse", fontSize: 14 }}>
            <tbody>
              {Object.entries(result.components).map(([k, v]) => (
                <tr key={k} style={{ borderBottom: "1px solid #e5e0d4" }}>
                  <td style={{ padding: "4px 0" }}>{k}</td>
                  <td style={{ padding: "4px 0", textAlign: "right" }}>{fmtINR(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p style={{ color: "#5A6472", fontSize: 12, marginTop: 16 }}>
        Indicative estimate from transparent, published assumptions (draft, pending FA
        sign-off). Not financial advice. Nothing you enter is stored or sent anywhere.
      </p>
    </div>
  );
}

if (typeof module !== "undefined") { module.exports = { DebtCalculator, estimate }; }
// Expose to the global scope for the zero-build index.html demo.
if (typeof window !== "undefined") { window.DebtCalculator = DebtCalculator; }
