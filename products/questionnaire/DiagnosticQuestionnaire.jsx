/*
 * DiagnosticQuestionnaire.jsx — Layer 6, Product 1 (React, public-facing).
 *
 * Single-file React component. Renders the 30-question / 5-section diagnostic from
 * questions.json and routes the response to a Green / Amber / Red tier.
 *
 * Scoring MIRRORS products/questionnaire/scoring.py exactly (the Python module is the
 * tested source of truth). Keep the two in sync; the shared questions.json holds all
 * content, weights and thresholds so swapping it swaps both products.
 *
 * Constraints honoured (CLAUDE.md §4): React only (public product); no ML/LLM; NO
 * browser storage — all state is React state; nothing is persisted or transmitted.
 *
 * Usage in a React app:
 *   import questions from "./questions.json";
 *   <DiagnosticQuestionnaire data={questions} />
 * For a zero-build demo, see index.html in this folder.
 */

const { useState, useMemo } = React;

// ── Scoring (mirror of scoring.py) ───────────────────────────────────────────
function tierFor(riskPct, tiers) {
  for (const t of tiers) {
    if ((riskPct >= t.min_pct && riskPct < t.max_pct) || (riskPct === t.max_pct && t.max_pct === 100)) {
      return t.tier;
    }
  }
  return tiers[tiers.length - 1].tier;
}

function scoreAnswers(data, answers) {
  const tiers = data.scoring.tiers;
  const sections = [];
  let totalPoints = 0;
  let totalMax = 0;
  for (const sec of data.sections) {
    let pts = 0;
    let max = 0;
    for (const q of sec.questions) {
      const w = q.weight ?? 1;
      const idx = answers[q.id];
      max += Math.max(...q.options.map((o) => o.points)) * w;
      if (idx !== undefined && idx !== null) pts += q.options[idx].points * w;
    }
    const pct = max ? Math.round((1000 * pts) / max) / 10 : 0;
    sections.push({ id: sec.id, title: sec.title, points: pts, max, riskPct: pct, tier: tierFor(pct, tiers) });
    totalPoints += pts;
    totalMax += max;
  }
  const overall = totalMax ? Math.round((1000 * totalPoints) / totalMax) / 10 : 0;
  return { overallRiskPct: overall, tier: tierFor(overall, tiers), sections };
}

const TIER_COLOR = { Green: "#2E7D32", Amber: "#C77700", Red: "#B3261E" };

// ── Component ────────────────────────────────────────────────────────────────
function DiagnosticQuestionnaire({ data }) {
  const [answers, setAnswers] = useState({});
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState("");

  const allQuestions = useMemo(
    () => data.sections.flatMap((s) => s.questions.map((q) => q.id)),
    [data]
  );
  const answeredCount = Object.keys(answers).length;
  const complete = answeredCount === allQuestions.length;

  const result = useMemo(
    () => (submitted && complete ? scoreAnswers(data, answers) : null),
    [submitted, complete, data, answers]
  );

  function choose(qid, idx) {
    setAnswers((prev) => ({ ...prev, [qid]: idx }));
    setError("");
  }

  function handleSubmit() {
    // Input validation with a clear message — never score a partial form.
    if (!complete) {
      const missing = allQuestions.filter((id) => answers[id] === undefined);
      setError(`Please answer all ${allQuestions.length} questions. ${missing.length} remaining.`);
      setSubmitted(false);
      return;
    }
    setError("");
    setSubmitted(true);
  }

  function reset() {
    setAnswers({});
    setSubmitted(false);
    setError("");
  }

  return (
    <div style={{ maxWidth: 760, margin: "0 auto", fontFamily: "system-ui, sans-serif", color: "#1b2733" }}>
      <header style={{ borderBottom: "3px solid #C8A24B", paddingBottom: 8, marginBottom: 16 }}>
        <h1 style={{ margin: 0, color: "#0F2742" }}>{data.meta.title}</h1>
        <p style={{ margin: "4px 0", color: "#5A6472", fontSize: 13 }}>
          {data.meta.status} · draft content pending FA sign-off
        </p>
      </header>

      {result ? (
        <ResultView result={result} onReset={reset} data={data} />
      ) : (
        <>
          <p style={{ color: "#5A6472" }}>
            Answered {answeredCount} / {allQuestions.length}
          </p>
          {data.sections.map((sec) => (
            <section key={sec.id} style={{ marginBottom: 20 }}>
              <h2 style={{ color: "#0F2742", fontSize: 18 }}>{sec.title}</h2>
              {sec.questions.map((q) => (
                <div key={q.id} style={{ marginBottom: 12 }}>
                  <div style={{ fontWeight: 600, marginBottom: 4 }}>
                    <span style={{ color: "#5A6472", marginRight: 6 }}>{q.id}</span>
                    {q.text}
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {q.options.map((o, idx) => (
                      <label
                        key={idx}
                        style={{
                          border: "1px solid #ccc",
                          borderRadius: 6,
                          padding: "4px 10px",
                          cursor: "pointer",
                          background: answers[q.id] === idx ? "#0F2742" : "#fff",
                          color: answers[q.id] === idx ? "#fff" : "#1b2733",
                          fontSize: 14,
                        }}
                      >
                        <input
                          type="radio"
                          name={q.id}
                          checked={answers[q.id] === idx}
                          onChange={() => choose(q.id, idx)}
                          style={{ display: "none" }}
                        />
                        {o.label}
                      </label>
                    ))}
                  </div>
                </div>
              ))}
            </section>
          ))}

          {error && (
            <div style={{ color: "#B3261E", fontWeight: 600, margin: "8px 0" }} role="alert">
              {error}
            </div>
          )}
          <button
            onClick={handleSubmit}
            style={{ background: "#0F2742", color: "#fff", border: 0, borderRadius: 6, padding: "10px 20px", fontSize: 16, cursor: "pointer" }}
          >
            See my result
          </button>
        </>
      )}
    </div>
  );
}

function ResultView({ result, onReset, data }) {
  const color = TIER_COLOR[result.tier] || "#5A6472";
  const band = data.scoring.tiers.find((t) => t.tier === result.tier);
  return (
    <div>
      <div style={{ background: "#F4F1EA", borderLeft: `8px solid ${color}`, padding: 20, borderRadius: 8 }}>
        <div style={{ fontSize: 14, color: "#5A6472" }}>Overall leakage-risk tier</div>
        <div style={{ fontSize: 34, fontWeight: 800, color }}>{result.tier}</div>
        <div style={{ fontSize: 16 }}>{result.overallRiskPct}% risk score — {band && band.label}</div>
      </div>
      <h3 style={{ color: "#0F2742", marginTop: 20 }}>By area</h3>
      <table style={{ borderCollapse: "collapse", width: "100%" }}>
        <tbody>
          {result.sections.map((s) => (
            <tr key={s.id} style={{ borderBottom: "1px solid #eee" }}>
              <td style={{ padding: 8 }}>{s.title}</td>
              <td style={{ padding: 8, textAlign: "right" }}>{s.riskPct}%</td>
              <td style={{ padding: 8, textAlign: "right", color: TIER_COLOR[s.tier], fontWeight: 700 }}>{s.tier}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p style={{ color: "#5A6472", fontSize: 12, marginTop: 16 }}>
        Indicative self-assessment only — not a substitute for a full diagnostic. Draft
        content, pending FA sign-off. No answers are stored or transmitted.
      </p>
      <button onClick={onReset} style={{ marginTop: 8, background: "#fff", border: "1px solid #0F2742", color: "#0F2742", borderRadius: 6, padding: "8px 16px", cursor: "pointer" }}>
        Start over
      </button>
    </div>
  );
}

// Export for a bundler; harmless in the browser demo.
if (typeof module !== "undefined") { module.exports = { DiagnosticQuestionnaire, scoreAnswers, tierFor }; }
// Expose to the global scope for the zero-build index.html demo (Babel-transformed
// external scripts do not reliably leak top-level declarations to window).
if (typeof window !== "undefined") { window.DiagnosticQuestionnaire = DiagnosticQuestionnaire; }
