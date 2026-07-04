"""
products/questionnaire/scoring.py — Deterministic scoring for the diagnostic
questionnaire (Layer 6, Product 1).

This is the SOURCE OF TRUTH for tier routing. The React product mirrors this exact
algorithm; this module is what the tests assert against. No ML / no LLM — pure
weighted-sum scoring against thresholds defined in questions.json (§4 scope).

Algorithm (documented, [NEEDS FA SIGN-OFF] like all content):
    risk_pct = 100 * Σ(option.points × weight) / Σ(max_points × weight)
    tier     = first band in scoring.tiers whose [min_pct, max_pct) contains risk_pct
Higher points = worse (more leakage risk). Options are 0 (best) .. 3 (worst).

All content (questions, weights, thresholds) lives in questions.json so it can be
swapped when AI_for_Small_Business_Manual.docx arrives — no code change needed.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger("questionnaire.scoring")

_HERE = Path(__file__).resolve().parent
QUESTIONS_PATH = _HERE / "questions.json"
PROFILES_PATH = _HERE / "simulation_profiles.json"


# ── Data loading ─────────────────────────────────────────────────────────────

def load_questionnaire(path: str | Path = QUESTIONS_PATH) -> dict:
    """Load and structurally validate the questionnaire definition."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Questionnaire data file not found: {path}")
    with open(path, encoding="utf-8") as f:
        q = json.load(f)
    if not q.get("sections"):
        raise ValueError(f"{path} has no 'sections'.")
    if not q.get("scoring", {}).get("tiers"):
        raise ValueError(f"{path} has no 'scoring.tiers'.")
    return q


# ── Result types ─────────────────────────────────────────────────────────────

@dataclass
class SectionScore:
    id: str
    title: str
    points: int
    max_points: int
    risk_pct: float
    tier: str


@dataclass
class ScoreResult:
    overall_risk_pct: float
    tier: str
    total_points: int
    max_points: int
    section_scores: list[SectionScore] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "overall_risk_pct": self.overall_risk_pct,
            "tier": self.tier,
            "total_points": self.total_points,
            "max_points": self.max_points,
            "sections": [
                {"id": s.id, "title": s.title, "points": s.points,
                 "max_points": s.max_points, "risk_pct": s.risk_pct, "tier": s.tier}
                for s in self.section_scores
            ],
        }


# ── Scoring ──────────────────────────────────────────────────────────────────

def _tier_for(risk_pct: float, tiers: list[dict]) -> str:
    for t in tiers:
        lo, hi = t["min_pct"], t["max_pct"]
        if lo <= risk_pct < hi or (risk_pct == hi == 100):
            return t["tier"]
    # Defensive: clamp to the last band rather than returning nothing.
    return tiers[-1]["tier"]


def score(answers: dict[str, int], questionnaire: dict | None = None) -> ScoreResult:
    """Score a full set of answers.

    Args:
        answers: {question_id: selected_option_index}. EVERY question must be
                 answered; indices must be valid for that question.
        questionnaire: parsed questions.json (loaded if omitted).

    Raises:
        ValueError: on missing answers, unknown question ids, or out-of-range indices
                    — with a clear message. Never guesses or fills a default.
    """
    q = questionnaire or load_questionnaire()
    tiers = q["scoring"]["tiers"]

    all_qids = [qq["id"] for sec in q["sections"] for qq in sec["questions"]]
    qid_set = set(all_qids)

    # Validate: no unknown ids, no missing answers, valid indices.
    unknown = [k for k in answers if k not in qid_set]
    if unknown:
        raise ValueError(f"Unknown question id(s): {sorted(unknown)}")
    missing = [qid for qid in all_qids if qid not in answers]
    if missing:
        raise ValueError(
            f"Incomplete questionnaire: {len(missing)} unanswered question(s): "
            f"{missing}")

    section_scores: list[SectionScore] = []
    total_points = 0
    total_max = 0
    for sec in q["sections"]:
        sec_pts = 0
        sec_max = 0
        for qq in sec["questions"]:
            qid = qq["id"]
            weight = qq.get("weight", 1)
            options = qq["options"]
            idx = answers[qid]
            if not isinstance(idx, int) or idx < 0 or idx >= len(options):
                raise ValueError(
                    f"Answer for {qid} is out of range: got {idx!r}, "
                    f"expected 0..{len(options) - 1}")
            sec_pts += options[idx]["points"] * weight
            sec_max += max(o["points"] for o in options) * weight
        sec_pct = round(100 * sec_pts / sec_max, 1) if sec_max else 0.0
        section_scores.append(SectionScore(
            id=sec["id"], title=sec["title"], points=sec_pts,
            max_points=sec_max, risk_pct=sec_pct, tier=_tier_for(sec_pct, tiers)))
        total_points += sec_pts
        total_max += sec_max

    overall_pct = round(100 * total_points / total_max, 1) if total_max else 0.0
    result = ScoreResult(
        overall_risk_pct=overall_pct, tier=_tier_for(overall_pct, tiers),
        total_points=total_points, max_points=total_max,
        section_scores=section_scores)
    logger.info("Scored questionnaire: %.1f%% risk → %s", overall_pct, result.tier)
    return result


# ── Profile helpers (for tests / demo) ───────────────────────────────────────

def answers_from_sections(answers_by_section: dict[str, list[int]],
                          questionnaire: dict | None = None) -> dict[str, int]:
    """Expand a compact {section_id: [idx,...]} profile into {qid: idx}."""
    q = questionnaire or load_questionnaire()
    flat: dict[str, int] = {}
    by_id = {sec["id"]: sec for sec in q["sections"]}
    for sec_id, indices in answers_by_section.items():
        if sec_id not in by_id:
            raise ValueError(f"Unknown section id in profile: {sec_id}")
        questions = by_id[sec_id]["questions"]
        if len(indices) != len(questions):
            raise ValueError(
                f"Section {sec_id}: profile has {len(indices)} answers, "
                f"section has {len(questions)} questions")
        for qq, idx in zip(questions, indices):
            flat[qq["id"]] = idx
    return flat


def load_profiles(path: str | Path = PROFILES_PATH) -> list[dict]:
    with open(Path(path), encoding="utf-8") as f:
        return json.load(f)["profiles"]
