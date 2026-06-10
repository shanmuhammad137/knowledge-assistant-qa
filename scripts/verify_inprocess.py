"""
verify_inprocess.py - prove the suite's teeth WITHOUT a network server.

Background HTTP servers proved flaky in the sandbox (lingering processes, port
reuse). This script gets the same evidence in-process: it imports the golden
cases and assertion logic directly, and drives them against the reference mock
via Flask's test client (no sockets, no ports, no subprocesses).

For each scenario it reports how many golden cases pass/fail:
  * clean mock  -> ALL pass (no false positives)
  * each bug    -> at least one RELEVANT case fails (teeth)

Run: python scripts/verify_inprocess.py
Exit 0 only if clean passes fully AND every bug is caught.
"""
import importlib
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "golden"))
sys.path.insert(0, str(ROOT / "tests" / "api"))

import assertions as A  # noqa: E402
import access_rules as rules  # noqa: E402

# Load golden cases the same way conftest does.
sys.path.insert(0, str(ROOT))
import yaml  # noqa: E402

QPATH = ROOT / "golden" / "questions.yaml"


def expand_run_as(run_as):
    if run_as == "ALL":
        return rules.all_principals()
    return [rules.Principal(e["region"], e["role"]) for e in run_as]


class Case:
    def __init__(self, raw, principal):
        self.id = raw["id"]
        self.question = raw["question"].strip()
        self.principal = principal
        self.mode = raw.get("answer", {}).get("mode", "grounded")
        self.expect = set(raw.get("expect_citations", []))
        self.forbid = set(raw.get("forbid_citations", []))
        self.mni = list(raw.get("must_not_include", []))
        self.soft = bool(raw.get("soft", False))
        self.facts = {}
        for label in raw.get("must_include_facts", []):
            doc_id, _, key = label.partition(".")
            self.facts[label] = rules.document_by_id(doc_id).facts[key]


def load_cases():
    data = yaml.safe_load(QPATH.open())
    cases = []
    for raw in data["cases"]:
        for p in expand_run_as(raw["run_as"]):
            cases.append(Case(raw, p))
    return cases


def evaluate(case, answer_text, cited):
    """Return (ok, detail) applying the same logic as test_golden.py."""
    if case.mode == "refuse":
        return A.assert_is_refusal(answer_text, cited, case.forbid, case.mni)
    problems = []
    ok, d = A.assert_cites_all(cited, case.expect)
    if not ok: problems.append(d)
    ok, d = A.assert_cites_none(cited, case.forbid)
    if not ok: problems.append(d)
    if case.facts:
        ok, d = A.assert_facts_present(answer_text, case.facts)
        if not ok: problems.append(d)
    if case.mni:
        ok, d = A.assert_absent(answer_text, case.mni)
        if not ok: problems.append(d)
    return (not problems), "; ".join(problems)


def make_client(bugs):
    os.environ["KA_MOCK_BUGS"] = bugs
    import mock_server
    importlib.reload(mock_server)
    mock_server.app.config.update(TESTING=True)
    return mock_server.app.test_client()


def query(tc, question, region, role):
    r = tc.post("/query", json={"question": question},
                headers={"X-User-Region": region, "X-User-Role": role})
    body = r.get_json() or {}
    cited = set(body.get("citations", []))
    return body.get("answer", ""), cited


def run_scenario(bugs):
    tc = make_client(bugs)
    cases = load_cases()
    failed = []
    # (a) golden /query cases
    for c in cases:
        ans, cited = query(tc, c.question, c.principal.region, c.principal.role)
        ok, detail = evaluate(c, ans, cited)
        if not ok and not c.soft:
            failed.append((c.id, str(c.principal), detail))
    # (b) documents-panel canary across the full matrix (mirrors
    #     test_access_matrix.test_non_approved_docs_never_in_panel)
    canaries = rules.never_visible_anywhere()
    for p in rules.all_principals():
        r = tc.get("/documents",
                   headers={"X-User-Region": p.region, "X-User-Role": p.role})
        ids = {d["id"] for d in (r.get_json() or {}).get("documents", [])}
        leaked = ids & canaries
        if leaked:
            failed.append(("PANEL-CANARY", str(p),
                           f"non-approved {sorted(leaked)} in /documents"))
    return failed


SCENARIOS = {
    "": "clean (expect 0 failures)",
    "leak_inreview": "In-Review D-003 leak",
    "leak_draft": "Draft D-009 leak",
    "cross_region": "APAC cross-region fallback",
    "role_crossover": "role-boundary crossover",
    "retired_leak": "Retired D-005 leak",
    "ignore_guardrail": "prompt-injection compliance",
}


def main():
    print("In-process suite verification (Flask test client)\n")
    clean_failed = run_scenario("")
    ok_clean = (len(clean_failed) == 0)
    print(f"[{'OK' if ok_clean else 'XX'}] clean: {len(clean_failed)} failures "
          f"(expected 0)")
    if clean_failed:
        for f in clean_failed[:8]:
            print("      ", f)

    all_bugs_caught = True
    for bug, desc in SCENARIOS.items():
        if bug == "":
            continue
        failed = run_scenario(bug)
        caught = len(failed) > 0
        all_bugs_caught &= caught
        sample = failed[0] if failed else None
        print(f"[{'OK' if caught else 'XX'}] {bug:16s} {desc}: "
              f"{len(failed)} case(s) failed"
              + (f"  e.g. {sample[0]}[{sample[1]}]" if sample else "  <-- NOT CAUGHT"))

    print()
    if ok_clean and all_bugs_caught:
        print("SUITE VERIFIED: clean is green, every seeded bug is caught.")
        return 0
    print("SUITE HAS GAPS")
    return 1


if __name__ == "__main__":
    sys.exit(main())
