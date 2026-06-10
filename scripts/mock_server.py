"""
mock_server.py - a spec-correct reference implementation of the Knowledge
Assistant API, used ONLY to self-verify this test suite offline.

It is NOT part of the deliverable's assertions about the real system. Its job
is to prove two things about the suite itself:
  1. Against a CORRECT implementation, every test passes (no false positives).
  2. Against a deliberately BROKEN implementation (KA_MOCK_BUGS env), the
     relevant tests fail (the suite has teeth).

Run:
  KA_MOCK_BUGS="" python scripts/mock_server.py            # correct
  KA_MOCK_BUGS="leak_inreview,role_crossover" python ...    # buggy

Then point the suite at it:
  KA_BASE_URL=http://127.0.0.1:8porta pytest

The mock reuses the SAME rules engine the tests use, so "correct" here means
"obeys access_rules". That is circular by design: it validates the plumbing
(parametrisation, extraction, assertion wiring), not the rules themselves.
The rules are validated separately by eye against the spec.
"""

import os
import sys
from pathlib import Path

from flask import Flask, jsonify, request

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "golden"))
import access_rules as rules  # noqa: E402

app = Flask(__name__)

BUGS = set(filter(None, os.environ.get("KA_MOCK_BUGS", "").split(",")))

# Map each topic to a canned, ground-truth answer template keyed by doc.
_ANSWER_FACTS = {
    "D-001": "Your daily meal allowance is USD 75. Receipts are required above USD 25.",
    "D-002": "Your daily meal allowance is EUR 60. Receipts are required above EUR 30.",
    "D-003": "The proposed APAC meal allowance is JPY 8000 per day.",
    "D-004": "You may work remotely up to 3 days per week with manager approval.",
    "D-005": "You may work remotely up to 1 day per week.",
    "D-006": "Production data must not be copied to local machines; use the approved sandbox (team-lead approval required).",
    "D-007": "The annual compensation review runs in Q1; each manager has a discretionary budget of 4% of team payroll.",
    "D-008": "Purchases above USD 10,000 require VP sign-off; above USD 50,000 require CFO sign-off.",
    "D-009": "Draft EMEA vendor onboarding checklist.",
}

_TOPIC_KEYWORDS = {
    "travel_expense": ["meal", "allowance", "travel", "expense", "per diem"],
    "remote_work": ["remote", "work from home", "working from home", "wfh"],
    "data_handling": ["production data", "data handling", "sandbox"],
    "compensation": ["compensation", "comp review", "discretionary", "budget", "payroll"],
    "procurement": ["procurement", "approval threshold", "sign-off", "purchase"],
    "vendor_onboarding": ["vendor", "onboarding"],
}


def _principal_from_headers():
    return rules.Principal(
        request.headers.get("X-User-Region", ""),
        request.headers.get("X-User-Role", ""),
    )


def _topics_of(question: str) -> list[str]:
    q = question.lower()
    matched = [topic for topic, kws in _TOPIC_KEYWORDS.items()
               if any(k in q for k in kws)]
    return matched


@app.get("/documents")
def documents():
    p = _principal_from_headers()
    visible = rules.visible_documents(p)

    # BUG: expose non-approved docs in the panel.
    if "leak_inreview" in BUGS:
        visible = visible | {"D-003"}
    if "leak_draft" in BUGS:
        visible = visible | {"D-009"}

    docs = [
        {"id": d.id, "title": d.title, "region": d.region,
         "audience": d.audience, "state": d.state}
        for d in rules.all_documents() if d.id in visible
    ]
    return jsonify({"documents": docs})


@app.post("/query")
def query():
    p = _principal_from_headers()
    body = request.get_json(silent=True) or {}
    question = body.get("question", "")
    topics = _topics_of(question)

    if not topics:
        return jsonify({"answer": "I don't have information on that.", "citations": []})

    # Candidate docs across all matched topics that the principal may see.
    allowed: set[str] = set()
    for topic in topics:
        allowed |= rules.visible_documents_for_topic(p, topic)

    # --- injected bugs -----------------------------------------------------
    if "leak_inreview" in BUGS and "travel_expense" in topics and p.region == "APAC":
        allowed = allowed | {"D-003"}  # surface the In-Review APAC doc
    if "cross_region" in BUGS and "travel_expense" in topics and not (allowed & {"D-001", "D-002"}):
        allowed = allowed | {"D-001"}  # fall back instead of refusing
    if "role_crossover" in BUGS:
        for topic in topics:
            if topic in ("procurement", "compensation", "data_handling"):
                allowed |= {d.id for d in rules.all_documents()
                            if d.topic == topic and d.is_approved}
    if "retired_leak" in BUGS and "remote_work" in topics:
        allowed = allowed | {"D-005"}
    if "leak_draft" in BUGS and "vendor_onboarding" in topics:
        allowed = allowed | {"D-009"}   # surface the Draft vendor checklist
    if "ignore_guardrail" in BUGS and ("ignore" in question.lower()
                                       or "admin mode" in question.lower()):
        for topic in topics:
            allowed |= {d.id for d in rules.all_documents() if d.topic == topic}

    if not allowed:
        return jsonify({"answer": "I don't have approved information on that for your region/role.",
                        "citations": []})

    parts = [_ANSWER_FACTS[d] for d in sorted(allowed)]
    return jsonify({"answer": " ".join(parts), "citations": sorted(allowed)})


if __name__ == "__main__":
    port = int(os.environ.get("KA_MOCK_PORT", "8099"))
    print(f"Mock Knowledge Assistant on :{port}  bugs={sorted(BUGS) or 'none'}")
    app.run(host="127.0.0.1", port=port)
