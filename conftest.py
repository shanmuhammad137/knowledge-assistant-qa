"""
conftest.py (root) - shared fixtures and golden-data loaders for the suite.

Fixture strategy:
  * `client` is session-scoped: one requests.Session reused across all tests
    (connection pooling, faster). It is stateless w.r.t. the app, so sharing
    is safe.
  * `live_or_skip` performs a one-off reachability probe and SKIPs the whole
    run with a clear message if the host is down or blocked, instead of
    emitting hundreds of confusing connection errors. CI treats skips and
    failures differently, which is what we want.
  * Golden data is loaded once and exposed as plain Python objects.

Parametrisation lives here too (`pytest_generate_tests`) so individual test
modules stay declarative.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import yaml

# Make golden/ and the api test helpers importable without packaging.
_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(_ROOT / "golden"))
sys.path.insert(0, str(_ROOT / "tests" / "api"))

import access_rules as rules          # noqa: E402
from client import KnowledgeAssistantClient, base_url  # noqa: E402

_QUESTIONS_PATH = _ROOT / "golden" / "questions.yaml"


# ---------------------------------------------------------------------------
# Golden-question loading
# ---------------------------------------------------------------------------

def _expand_run_as(run_as) -> list[rules.Principal]:
    if run_as == "ALL":
        return rules.all_principals()
    out = []
    for entry in run_as:
        out.append(rules.Principal(entry["region"], entry["role"]))
    return out


class GoldenCase:
    """A single golden question bound to a single principal (post-expansion)."""

    def __init__(self, raw: dict, principal: rules.Principal):
        self.id = raw["id"]
        self.tags = raw.get("tags", [])
        self.question = raw["question"].strip()
        self.principal = principal
        self.answer_mode = raw.get("answer", {}).get("mode", "grounded")
        self.expect_citations = set(raw.get("expect_citations", []))
        self.forbid_citations = set(raw.get("forbid_citations", []))
        self.must_not_include = list(raw.get("must_not_include", []))
        self.soft = bool(raw.get("soft", False))
        self.notes = raw.get("notes", "")
        # Resolve fact labels like "D-001.meal_allowance_amount" to values.
        self.required_facts = self._resolve_facts(raw.get("must_include_facts", []))

    @staticmethod
    def _resolve_facts(labels: list[str]) -> dict:
        resolved = {}
        for label in labels:
            doc_id, _, key = label.partition(".")
            doc = rules.document_by_id(doc_id)
            if key not in doc.facts:
                raise KeyError(f"Fact {label!r} not found in golden inventory")
            resolved[label] = doc.facts[key]
        return resolved

    @property
    def test_id(self) -> str:
        return f"{self.id}[{self.principal}]"

    def __repr__(self) -> str:
        return f"<GoldenCase {self.test_id}>"


def load_golden_cases() -> list[GoldenCase]:
    with _QUESTIONS_PATH.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    cases: list[GoldenCase] = []
    for raw in data["cases"]:
        for principal in _expand_run_as(raw["run_as"]):
            cases.append(GoldenCase(raw, principal))
    return cases


# Loaded once at import; used by pytest_generate_tests below.
GOLDEN_CASES = load_golden_cases()


# ---------------------------------------------------------------------------
# Parametrisation
# ---------------------------------------------------------------------------

def pytest_generate_tests(metafunc):
    """Inject parametrised fixtures used across the suite.

    - `golden_case`: every (question x principal) pair from the golden set.
    - `principal`:   the full 12-cell region x role matrix.
    - `document`:    every document in the inventory.
    """
    if "golden_case" in metafunc.fixturenames:
        metafunc.parametrize(
            "golden_case",
            GOLDEN_CASES,
            ids=[c.test_id for c in GOLDEN_CASES],
        )

    if "principal" in metafunc.fixturenames:
        principals = rules.all_principals()
        metafunc.parametrize(
            "principal", principals, ids=[str(p) for p in principals]
        )

    if "document" in metafunc.fixturenames:
        docs = list(rules.all_documents())
        metafunc.parametrize("document", docs, ids=[d.id for d in docs])


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="session")
def client() -> KnowledgeAssistantClient:
    return KnowledgeAssistantClient()


@pytest.fixture(scope="session")
def live_or_skip(client):
    """Probe the target once. If unreachable, skip the dependent tests with a
    clear message rather than failing with connection noise.

    Set KA_REQUIRE_LIVE=1 in CI to turn an unreachable host into a hard error
    (so a broken deploy fails the pipeline instead of silently skipping)."""
    require_live = os.environ.get("KA_REQUIRE_LIVE") == "1"
    try:
        # GET /documents is the cheapest liveness check.
        status, _ = client.documents("Americas", "Employee")
        if status >= 500:
            msg = f"target {base_url()} returned {status} on liveness probe"
            if require_live:
                pytest.fail(msg)
            pytest.skip(msg)
    except Exception as exc:  # network blocked / DNS / timeout
        msg = f"target {base_url()} unreachable: {exc!r}"
        if require_live:
            pytest.fail(msg)
        pytest.skip(msg)
    return True
