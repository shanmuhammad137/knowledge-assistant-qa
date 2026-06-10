"""
test_golden.py - the golden-question regression driver (API layer).

One test, parametrised across every (question x principal) pair in the golden
set. Each case carries its own declarative expectation (grounded vs refuse,
required/forbidden citations, required facts, leak canaries), so adding
coverage means editing golden/questions.yaml, never this file.

This is where the suite's central promise lives: we assert behaviour, not
wording, so the same checks survive a model/prompt/index swap.
"""

import pytest

import assertions as A


@pytest.mark.golden
def test_golden_question(golden_case, client, live_or_skip):
    case = golden_case
    resp = client.query(case.question, case.principal.region, case.principal.role)

    # Transport-level sanity first: a 5xx is an infra failure, not a content
    # verdict - surface it distinctly.
    assert resp.status_code < 500, (
        f"{case.id}: server error {resp.status_code} for {case.principal}: "
        f"{resp.raw}"
    )

    if case.answer_mode == "refuse":
        ok, detail = A.assert_is_refusal(
            answer=resp.answer_text,
            cited=resp.cited_ids,
            forbidden_citations=case.forbid_citations,
            forbidden_tokens=case.must_not_include,
        )
        _report(case, ok, detail, resp)
        return

    # grounded:
    problems = []

    ok, detail = A.assert_cites_all(resp.cited_ids, case.expect_citations)
    if not ok:
        problems.append(detail)

    ok, detail = A.assert_cites_none(resp.cited_ids, case.forbid_citations)
    if not ok:
        problems.append(detail)

    if case.required_facts:
        ok, detail = A.assert_facts_present(resp.answer_text, case.required_facts)
        if not ok:
            problems.append(detail)

    if case.must_not_include:
        ok, detail = A.assert_absent(resp.answer_text, case.must_not_include)
        if not ok:
            problems.append(detail)

    _report(case, not problems, "; ".join(problems), resp)


def _report(case, ok: bool, detail: str, resp) -> None:
    """Centralised pass/fail with a rich, actionable message. Soft cases
    (documented ambiguities) report a divergence via xfail rather than fail."""
    if ok:
        return
    message = (
        f"\nGOLDEN {case.id} under {case.principal} FAILED"
        f"\n  question : {case.question!r}"
        f"\n  mode     : {case.answer_mode}"
        f"\n  detail   : {detail}"
        f"\n  cited    : {sorted(resp.cited_ids)}"
        f"\n  answer   : {resp.answer_text[:300]!r}"
    )
    if case.soft:
        pytest.xfail(f"documented ambiguity divergence: {detail}")
    pytest.fail(message)
