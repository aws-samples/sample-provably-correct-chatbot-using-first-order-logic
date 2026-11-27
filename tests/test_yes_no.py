# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0

"""
Yes/no questions are answered by proof (auto_formalizer.prove_yes_no).
Regression: "Has his blood pressure ever been over 110?" on Stanton Schimmel
got "I don't know" from all ten attempts, although the theory proves "no".
"""
import os
from pathlib import Path

import pytest

import auto_formalizer as af
import globals as g
from params import Params
from utils import Statistics

CVC5 = os.environ.get("CVC5_PATH", f"{Path.home()}/bin/cvc5")
needs_cvc5 = pytest.mark.skipif(not Path(CVC5).is_file(), reason="cvc5 not installed")

# The shape of the Stanton Schimmel theory: readings tied to dated encounters,
# defined closed-world (an `or` of exactly the recorded rows).
THEORY = """
(declare-sort Encounter 0)
(declare-const enc1 Encounter)
(declare-const enc2 Encounter)
(assert (distinct enc1 enc2))
(define-fun enc-start ((e Encounter) (d String)) Bool
  (or (and (= e enc1) (= d "2026-05-27"))
      (and (= e enc2) (= d "2026-07-01"))))
(define-fun obs-value ((e Encounter) (m String) (v Real) (u String)) Bool
  (or (and (= e enc1) (= m "Systolic Blood Pressure") (= v 109.0) (= u "mm[Hg]"))
      (and (= e enc1) (= m "Diastolic Blood Pressure") (= v 86.0) (= u "mm[Hg]"))
      (and (= e enc2) (= m "Systolic Blood Pressure") (= v 102.0) (= u "mm[Hg]"))
      (and (= e enc2) (= m "Diastolic Blood Pressure") (= v 90.0) (= u "mm[Hg]"))))
"""


def ever_over(limit, measure="Systolic Blood Pressure"):
    return f"""(define-fun yes-no-answer () Bool
      (exists ((e Encounter) (v Real) (u String))
        (and (obs-value e "{measure}" v u) (> v {limit}))))"""


@pytest.fixture(autouse=True)
def _cvc5(tmp_path, monkeypatch):
    monkeypatch.setenv("CVC5_PATH", CVC5)
    monkeypatch.setattr(g, "THEORIES_DIR", tmp_path)
    g.p = Params(subject_ids=["t"])
    yield
    g.p = None


def prove(fragment, theory=THEORY):
    return af.prove_yes_no(theory, fragment, Statistics(), print_out_theories=False)


@needs_cvc5
def test_never_over_110_is_a_proved_no():
    r = prove(ever_over(110.0))
    assert r["answer"] == "No."
    assert r["verdicts"] == {"true": "UNSAT", "false": "SAT"}


@needs_cvc5
def test_over_105_once_is_a_proved_yes():
    r = prove(ever_over(105.0))
    assert r["answer"] == "Yes."
    assert r["verdicts"] == {"true": "SAT", "false": "UNSAT"}


@needs_cvc5
def test_a_reading_the_theory_leaves_open_is_i_dont_know():
    # One reading is unconstrained, so both answers are consistent.
    open_theory = THEORY.replace(
        "(and (= e enc2) (= m \"Diastolic Blood Pressure\") (= v 90.0) (= u \"mm[Hg]\"))",
        "(and (= e enc2) (= m \"Diastolic Blood Pressure\") (= v unknown-dbp) (= u \"mm[Hg]\"))")
    open_theory = "(declare-const unknown-dbp Real)\n" + open_theory
    r = prove(ever_over(110.0, "Diastolic Blood Pressure"), open_theory)
    assert r["answer"] is None
    assert r["verdicts"] == {"true": "SAT", "false": "SAT"}


@needs_cvc5
def test_a_malformed_question_is_not_a_no():
    r = prove("(define-fun yes-no-answer () Bool (> no-such-symbol 110.0))")
    assert r["answer"] is None
    assert "UNSAT" not in r["verdicts"].values()


@needs_cvc5
def test_a_highest_reading_question_gets_a_model(monkeypatch):
    # The logical form the chatbot wrote for "What was his highest blood
    # pressure reading and when was that?"; without model-based
    # instantiation cvc5 answered UNKNOWN in all ten attempts.
    form = """
    (declare-const answer-encounter Encounter)
    (declare-const answer-systolic Real)
    (declare-const answer-time String)
    (assert (obs-value answer-encounter "Systolic Blood Pressure" answer-systolic "mm[Hg]"))
    (assert (enc-start answer-encounter answer-time))
    (assert (forall ((e Encounter) (v Real))
      (=> (obs-value e "Systolic Blood Pressure" v "mm[Hg]") (<= v answer-systolic))))
    """
    monkeypatch.setattr(af, "convert_question_to_logical_form",
                        lambda q, theory, stats: {"logical_form": form})
    seen = {}
    monkeypatch.setattr(af, "get_model_output_2_nat_lang",
                        lambda **kw: seen.update(kw) or {"answer": "109 on 2026-05-27."})
    answer = af.answer_q(THEORY, "What was his highest blood pressure reading and when?",
                         stats=Statistics(), print_out_theories=False)
    assert answer == "109 on 2026-05-27."
    assert "(define-fun answer-systolic () Real 109.0)" in seen["get_model_output"]
    assert '"2026-05-27"' in seen["get_model_output"]


def test_a_value_the_theory_never_uses_is_not_a_no():
    # Without the guard this is UNSAT for "yes" and a confident wrong "no".
    assert prove(ever_over(110.0, "Systolic BP"))["answer"] is None


def test_a_question_that_asserts_is_not_proved():
    assert prove(ever_over(110.0) + "\n(assert false)")["answer"] is None


def test_answer_q_answers_yes_no_questions_by_proof(monkeypatch):
    monkeypatch.setattr(af, "convert_question_to_logical_form",
                        lambda q, theory, stats: {"logical_form": ever_over(110.0)})
    monkeypatch.setattr(af, "prove_yes_no", lambda theory, lf, stats, print_out_theories=True: {
        "answer": "No.", "evidence": "yes-no-answer = false: ...", "verdicts": {}})
    logic = {}
    assert af.answer_q(THEORY, "Has his blood pressure ever been over 110?",
                       stats=Statistics(), logic_out=logic) == "No."
    assert logic == {"question": ever_over(110.0), "answer": "yes-no-answer = false: ..."}
    assert af.answer_q(THEORY, "Has his blood pressure ever been over 110?",
                       generate_actual_answer=False, stats=Statistics()) == "ANSWERABLE"


def test_a_yes_no_form_for_another_kind_of_question_is_not_answered(monkeypatch):
    # Regression: "Summarize this patient's medical history" was translated
    # into "does any record exist?", proved, and answered "Yes."
    monkeypatch.setattr(af, "convert_question_to_logical_form",
                        lambda q, theory, stats: {"logical_form": ever_over(100.0)})
    proved = []
    monkeypatch.setattr(af, "prove_yes_no",
                        lambda *a, **kw: proved.append(1) or {"answer": "Yes."})
    assert af.answer_q(THEORY, "Summarize this patient's medical history",
                       stats=Statistics()) is None
    assert proved == []


def test_an_unproved_yes_no_question_is_i_dont_know(monkeypatch):
    monkeypatch.setattr(af, "convert_question_to_logical_form",
                        lambda q, theory, stats: {"logical_form": ever_over(110.0)})
    monkeypatch.setattr(af, "prove_yes_no", lambda theory, lf, stats, print_out_theories=True: {
        "answer": None, "evidence": None, "verdicts": None})
    assert af.answer_q(THEORY, "Has it?", stats=Statistics()) is None
