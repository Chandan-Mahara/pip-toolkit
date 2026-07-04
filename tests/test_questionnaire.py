"""
Tests for the Diagnostic Questionnaire scoring (Layer 6, Product 1).

Core acceptance (sprint Wk 13): all 3 simulation profiles route to the correct
Green / Amber / Red tier. Plus structural checks and input-validation / failure cases.
"""

import pytest

from products.questionnaire import scoring


@pytest.fixture(scope="module")
def q():
    return scoring.load_questionnaire()


# ── Structure (matches CLAUDE.md §2 Layer 6: 30 questions, 5 sections) ────────

class TestStructure:
    def test_five_sections(self, q):
        assert len(q["sections"]) == 5

    def test_thirty_questions(self, q):
        total = sum(len(s["questions"]) for s in q["sections"])
        assert total == 30

    def test_every_option_has_points(self, q):
        for s in q["sections"]:
            for question in s["questions"]:
                assert len(question["options"]) >= 2
                for opt in question["options"]:
                    assert isinstance(opt["points"], int)

    def test_three_tier_bands(self, q):
        tiers = [t["tier"] for t in q["scoring"]["tiers"]]
        assert tiers == ["Green", "Amber", "Red"]


# ── The headline acceptance: 3 profiles route correctly ──────────────────────

class TestProfileRouting:
    def test_all_three_profiles_route_correctly(self, q):
        for profile in scoring.load_profiles():
            answers = scoring.answers_from_sections(profile["answers_by_section"], q)
            result = scoring.score(answers, q)
            assert result.tier == profile["expected_tier"], (
                f"{profile['name']}: got {result.tier} "
                f"({result.overall_risk_pct}%), expected {profile['expected_tier']}")

    def test_green_profile_low_risk(self, q):
        p = next(p for p in scoring.load_profiles() if p["expected_tier"] == "Green")
        r = scoring.score(scoring.answers_from_sections(p["answers_by_section"], q), q)
        assert r.tier == "Green" and r.overall_risk_pct <= 30

    def test_red_profile_high_risk(self, q):
        p = next(p for p in scoring.load_profiles() if p["expected_tier"] == "Red")
        r = scoring.score(scoring.answers_from_sections(p["answers_by_section"], q), q)
        assert r.tier == "Red" and r.overall_risk_pct > 60

    def test_all_best_answers_is_green_zero(self, q):
        answers = {qq["id"]: 0 for s in q["sections"] for qq in s["questions"]}
        r = scoring.score(answers, q)
        assert r.overall_risk_pct == 0.0 and r.tier == "Green"

    def test_all_worst_answers_is_red_hundred(self, q):
        answers = {qq["id"]: len(qq["options"]) - 1
                   for s in q["sections"] for qq in s["questions"]}
        r = scoring.score(answers, q)
        assert r.overall_risk_pct == 100.0 and r.tier == "Red"


# ── Section breakdown ────────────────────────────────────────────────────────

class TestSectionScores:
    def test_section_scores_present(self, q):
        p = scoring.load_profiles()[2]  # Red profile
        r = scoring.score(scoring.answers_from_sections(p["answers_by_section"], q), q)
        assert len(r.section_scores) == 5
        assert all(s.max_points > 0 for s in r.section_scores)


# ── Input validation / graceful failure ──────────────────────────────────────

class TestValidation:
    def _full_answers(self, q):
        return {qq["id"]: 0 for s in q["sections"] for qq in s["questions"]}

    def test_missing_answer_raises(self, q):
        answers = self._full_answers(q)
        answers.pop("WC1")
        with pytest.raises(ValueError, match="Incomplete questionnaire"):
            scoring.score(answers, q)

    def test_unknown_question_id_raises(self, q):
        answers = self._full_answers(q)
        answers["ZZ9"] = 0
        with pytest.raises(ValueError, match="Unknown question id"):
            scoring.score(answers, q)

    def test_out_of_range_index_raises(self, q):
        answers = self._full_answers(q)
        answers["WC1"] = 99
        with pytest.raises(ValueError, match="out of range"):
            scoring.score(answers, q)

    def test_non_integer_index_raises(self, q):
        answers = self._full_answers(q)
        answers["WC1"] = "high"
        with pytest.raises(ValueError, match="out of range"):
            scoring.score(answers, q)

    def test_missing_data_file_raises(self):
        with pytest.raises(FileNotFoundError):
            scoring.load_questionnaire("products/questionnaire/does_not_exist.json")
