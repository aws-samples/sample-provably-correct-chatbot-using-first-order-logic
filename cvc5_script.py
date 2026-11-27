# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: MIT-0

"""
Pure, stdlib-only helpers for assembling and interpreting cvc5 scripts.

These used to live inside auto_formalizer.py. They were lifted out so that two
callers share ONE definition of "how a theory (+ optional question fragment) is
turned into a runnable cvc5 script, and how cvc5's output is classified":

  * auto_formalizer.run_cvc5 -- the pipeline's own cvc5 runner, and
  * kiro_tools/cvc5_checker.py -- the command-line checker the kiro-cli
    formalizer agent calls while it iterates on a theory.

Keeping them identical matters: the kiro-cli path accepts a theory only after
the harness re-checks it with run_cvc5, so if the agent's checker assembled the
script differently the agent could converge on a theory the harness rejects.

Nothing here imports boto3/globals/otel, so the agent-side checker starts fast.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Callable, List, Optional, Tuple

NEWLINE = "\n"  # used by doctests below

# Validity labels, matching the names of utils.Sat members.
SAT = "SAT"
UNSAT = "UNSAT"
UNKNOWN = "UNKNOWN"
ERROR = "ERROR"


def cvc5_path() -> str:
    """
    The cvc5 binary to run: CVC5_PATH (the image sets /usr/local/bin/cvc5),
    else ~/bin/cvc5. It is used as argv[0] with no shell, so it must be an
    absolute path to an executable file named cvc5*; anything else raises
    rather than run some other program.
    """
    raw = os.environ.get("CVC5_PATH") or str(Path.home() / "bin" / "cvc5")
    path = Path(raw)
    if not (path.is_absolute() and path.name.startswith("cvc5")
            and path.is_file() and os.access(path, os.X_OK)):
        raise ValueError(f"CVC5_PATH must be an absolute path to the cvc5 "
                         f"executable, got {raw!r}")
    return str(path)


def find_spans(s: str, span_pattern: str) -> List[Tuple[str, Tuple[int, int]]]:
    """
    Finds all occurrences of (set-logic X) and returns X and their spans.

    Args:
        input_string (str): The input string to parse.

    Returns:
        list of tuples: A list where each tuple contains (X, (start, end))
    """
    assert isinstance(s, str), f"{type(s)}: {s}"
    assert isinstance(span_pattern, str), f"{type(span_pattern)}: {span_pattern}"
    results = [(match.group(1), match.span()) for match in re.finditer(span_pattern, s)]
    return results


def find_set_logic_spans(s: str) -> List[Tuple[str, Tuple[int, int]]]:
    """
    Finds all occurrences of (set-logic X) and returns X and their spans.

    >>> find_set_logic_spans(f"(set-logic ALL){NEWLINE}(set-logic QF)")
    [('ALL', (0, 15)), ('QF', (16, 30))]
    """
    assert isinstance(s, str), f"{type(s)}: {s}"
    return find_spans(s, r"\(set-logic\s+(\w+)\)")


def find_set_option_spans(s: str) -> List[Tuple[str, Tuple[int, int]]]:
    """
    Finds all occurrences of (set-option X) and returns X and their spans.

    >>> find_set_option_spans("(set-option :finite-model-find true)(set-option :produce-models true)(set-option :fmf-bound true)")
    [(':finite-model-find true', (0, 36)), (':produce-models true', (36, 69)), (':fmf-bound true', (69, 97))]
    """
    return find_spans(s, r"\(set-option\s+(.+?)\)")


def find_get_value_spans(s: str) -> List[Tuple[str, Tuple[int, int]]]:
    """
    Finds all occurrences of (get-value X) and returns X and their spans.

    >>> find_get_value_spans(f"(get-value (appropriate-mdm-level))")
    [('(appropriate-mdm-level)', (0, 35))]
    """
    return find_spans(s, r"\(get-value\s+(.+)\)")


def remove_spans(s: str, spans: List[Tuple]):
    """
    >>> print(remove_spans(f"(set-logic ALL){NEWLINE}(set-logic QF)", [(0, 15), (16, 30)]))
    <BLANKLINE>
    <BLANKLINE>
    """
    sorted_spans = sorted(spans, key=lambda x: x[0], reverse=True)
    result = s
    for start, end in sorted_spans:
        result = result[:start] + result[end:]
    return result


def find_and_remove_spans(
        theory: str,
        span_finder: Callable[[str], List[tuple]]) -> Tuple[str, List[str]]:
    """
    Return 1/ the new theory, 2/ a list of all the things (e.g. logics) that we removed.
    """
    spans = span_finder(theory)
    new_theory = remove_spans(theory, [span for _theory, span in spans])
    return new_theory, [theory for theory, _span in spans]


def find_and_remove_set_logic_spans(theory: str) -> Tuple[str, List[str]]:
    """
    Return 1/ the new theory, 2/ a list of all the logics (e.g. "ALL") that we removed.

    >>> find_and_remove_set_logic_spans("(set-logic ALL)foo(set-logic HO_ALL)bar")
    ('foobar', ['ALL', 'HO_ALL'])

    """
    assert isinstance(theory, str), f"{type(theory)}: {theory}"
    return find_and_remove_spans(theory, find_set_logic_spans)


def find_and_remove_set_option_spans(theory: str) -> Tuple[str, List[str]]:
    """
    Return 1/ the new theory, 2/ a list of all the logics (e.g. "ALL") that we removed.

    >>> find_and_remove_set_option_spans("foo(set-option :finite-model-find true)baz(set-option :produce-models true)bar(set-option :fmf-bound true)")
    ('foobazbar', [':finite-model-find true', ':produce-models true', ':fmf-bound true'])

    """
    return find_and_remove_spans(theory, find_set_option_spans)


def most_general_logic(logics: List[str]) -> str:
    """
    Given a list of logics, return the one logic that is the most general.

    >>> most_general_logic(["ALL", "QF"])
    'ALL'

    >>> most_general_logic(["UNKNOWN"])
    'ALL'

    """
    # This is a first start, we need to update this because there isn't
    # a linear ordering and the list is incomplete
    all_logics_ordered = ["ALL", "QF_ALL", "QF_BV", "QF_AUFBV"]
    try:
        most_general_idx = sorted([all_logics_ordered.index(logic) for logic in logics])[0]
    except (IndexError, ValueError):
        return "ALL"
    return all_logics_ordered[most_general_idx]


def build_cvc5_script(theory: str, question: Optional[str]) -> str:
    """
    Turn a theory (and optionally a question fragment appended to it) into the
    script cvc5 actually runs: one merged (set-logic ...) and the collected
    (set-option ...)s first, every (check-sat)/(get-model)/(get-value ...)
    stripped from the body, and a single (check-sat)(get-model) plus the
    (get-value ...)s on the end.

    >>> print(build_cvc5_script("(set-logic ALL)(declare-const x Int)(check-sat)", "(assert (> x 1))"))
    (set-logic ALL)
    (declare-const x Int) 
    (assert (> x 1))
    <BLANKLINE>
    (check-sat)
    (get-model)
    """
    augmented_theory, logics = find_and_remove_set_logic_spans(theory)
    augmented_theory, options = find_and_remove_set_option_spans(augmented_theory)
    if question is not None:
        question, q_logics = find_and_remove_set_logic_spans(question)
        logics += q_logics
        question, q_options = find_and_remove_set_option_spans(question)
        options += q_options
        augmented_theory += f"\n{question}\n"
    preamble = f"(set-logic {most_general_logic(logics)})\n"
    for option in options:
        preamble += f"(set-option {option})\n"
    augmented_theory = f"{preamble}{augmented_theory}"
    # remove any (check-sat) and (get-model)s and append them on the end
    augmented_theory = augmented_theory.replace("(check-sat)", " ")
    augmented_theory = augmented_theory.replace("(get-model)", " ")
    get_value_spans = find_get_value_spans(augmented_theory)
    augmented_theory = remove_spans(augmented_theory,
                                    [span for _arg, span in get_value_spans])
    postamble = "\n(check-sat)\n(get-model)"
    for arg, _span in get_value_spans:
        postamble += f"(get-value {arg})\n"
    augmented_theory += postamble
    return augmented_theory


def classify_cvc5_output(stdout: str, stderr: str) -> Tuple[str, Optional[str]]:
    """
    Classify cvc5's output as SAT / UNSAT / UNKNOWN / ERROR (the names of the
    utils.Sat members) and pull out the (get-model) body, if any.

    >>> classify_cvc5_output("sat\\n(\\n(define-fun x () Int 4)\\n)\\n", "")
    ('SAT', '(define-fun x () Int 4)')
    >>> classify_cvc5_output("unsat\\n", "")
    ('UNSAT', None)
    >>> classify_cvc5_output("", '(error "Parse Error")')
    ('ERROR', None)
    """
    if "(error" in stderr.lower():
        validity = ERROR
    elif re.match(r"^\s*sat\s*\((.*)\)\s*$", stdout.lower(), re.MULTILINE | re.DOTALL):
        validity = SAT
    elif stdout.lower().startswith("unsat"):
        validity = UNSAT
    elif stdout.lower().startswith("unknown"):
        validity = UNKNOWN
    else:
        validity = ERROR
    stdout = stdout.strip()
    m = re.search(r"sat\s*\n\((.*)\)\s*$", stdout, re.MULTILINE | re.DOTALL)
    get_model_output = m.group(1).strip() if m else None
    return validity, get_model_output


# --- Yes/no questions -------------------------------------------------------
# A yes/no question is translated into one Boolean definition,
#     (define-fun yes-no-answer () Bool <true exactly when the answer is yes>)
# and answered by proof: "yes" when the theory plus (assert (not
# yes-no-answer)) is unsatisfiable while (assert yes-no-answer) is
# satisfiable, "no" the other way round. A bare satisfiability check cannot
# answer "no": its only evidence would be an UNSAT, which a mistranslated
# question produces too.

YES_NO_SYMBOL = "yes-no-answer"
_YES_NO_RE = re.compile(r"\(\s*define-fun\s+" + re.escape(YES_NO_SYMBOL) + r"\s+\(\s*\)\s+Bool\b")
# Forms a yes/no fragment may contain: definitions only. An assert or a new
# constant would change the theory the answer is proved from.
_YES_NO_ALLOWED_HEADS = {"define-fun", "define-funs-rec", "define-fun-rec",
                         "check-sat", "get-model", "get-value",
                         "set-logic", "set-option"}


_YES_NO_OPENERS = {"is", "are", "was", "were", "am", "has", "have", "had",
                   "do", "does", "did", "can", "could", "will", "would",
                   "should", "shall", "may", "might", "must"}


def is_yes_no_question(question: str) -> bool:
    """
    Whether the question itself asks for yes or no: it opens with an
    auxiliary verb. Decided from the question, not from the translation, so
    a translator that turns "Summarize ..." into "does any record exist?"
    cannot answer it "Yes".

    >>> is_yes_no_question("Has his blood pressure ever been over 110?")
    True
    >>> is_yes_no_question("  Is the patient allergic to penicillin?")
    True
    >>> is_yes_no_question("Summarize this patient's medical history")
    False
    >>> is_yes_no_question("What was his highest blood pressure reading?")
    False
    """
    words = re.findall(r"[A-Za-z']+", question or "")
    return bool(words) and words[0].lower() in _YES_NO_OPENERS


def is_yes_no_form(fragment: Optional[str]) -> bool:
    """
    Whether a question's logical form is the yes/no shape.

    >>> is_yes_no_form("(define-fun yes-no-answer () Bool (> 3 2))")
    True
    >>> is_yes_no_form("(declare-const answer Int)(assert (= answer 3))")
    False
    """
    return bool(fragment) and bool(_YES_NO_RE.search(fragment))


def _without_comments(text: str) -> str:
    """Drop ; comments, leaving string literals alone."""
    out, in_string = [], False
    i = 0
    while i < len(text):
        c = text[i]
        if c == '"':
            in_string = not in_string
        elif c == ";" and not in_string:
            while i < len(text) and text[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def top_level_heads(fragment: str) -> List[str]:
    """
    The command name of each top-level s-expression, in order.

    >>> top_level_heads('(define-fun a () Bool true) ; x\\n(assert a) (check-sat)')
    ['define-fun', 'assert', 'check-sat']
    >>> top_level_heads('(define-fun s () String ")(")')
    ['define-fun']
    """
    text = _without_comments(fragment)
    heads: List[str] = []
    depth, in_string, start = 0, False, None
    for i, c in enumerate(text):
        if c == '"':
            in_string = not in_string
        elif in_string:
            continue
        elif c == "(":
            if depth == 0:
                start = i + 1
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0 and start is not None:
                body = text[start:i].split()
                heads.append(body[0] if body else "")
                start = None
    return heads


def yes_no_form_problem(fragment: str, theory: str) -> Optional[str]:
    """
    Why a yes/no fragment cannot be answered by proof, or None if it can.
    Its forms must be definitions only, it must define yes-no-answer, and
    every string value it mentions must occur in the theory (a value the
    theory never uses, say "Systolic BP" for "Systolic Blood Pressure",
    makes yes-no-answer false for no reason and would prove a wrong "no").

    >>> th = '(define-fun obs ((m String) (v Real)) Bool (and (= m "Systolic Blood Pressure") (= v 109.0)))'
    >>> ok = '(define-fun yes-no-answer () Bool (exists ((v Real)) (and (obs "Systolic Blood Pressure" v) (> v 110.0))))'
    >>> yes_no_form_problem(ok, th) is None
    True
    >>> yes_no_form_problem(ok.replace("Systolic Blood Pressure", "Systolic BP"), th)
    'the question uses a value the theory never mentions: "Systolic BP"'
    >>> yes_no_form_problem(ok + " (assert false)", th)
    'a yes/no question may only define yes-no-answer, not assert'
    """
    if not is_yes_no_form(fragment):
        return f"no (define-fun {YES_NO_SYMBOL} () Bool ...)"
    for head in top_level_heads(fragment):
        if head not in _YES_NO_ALLOWED_HEADS:
            return f"a yes/no question may only define {YES_NO_SYMBOL}, not {head}"
    for value in re.findall(r'"((?:[^"]|"")*)"', _without_comments(fragment)):
        if f'"{value}"' not in theory:
            return f'the question uses a value the theory never mentions: "{value}"'
    return None
