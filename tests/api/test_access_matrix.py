"""
test_access_matrix.py - exhaustive access + lifecycle enforcement (API layer).

Where test_golden.py uses a curated set of natural-language questions, this
module verifies the access and lifecycle rules *exhaustively and directly*
against GET /documents, for the full region x role matrix. The documents
endpoint is the cheapest place to confirm "who can see what", so the boundary
rules are pinned here rather than paid for with slow UI or NL-query tests.

Expectations are computed by the rules engine (golden/access_rules.py) from
ground-truth metadata, so these tests need no hand-maintained expectation
tables and update automatically when the inventory changes.
"""

import pytest

import access_rules as rules


@pytest.mark.access
def test_documents_panel_matches_computed_visibility(principal, client, live_or_skip):
    """GET /documents for a principal must return EXACTLY the set of documents
    the rules engine says are visible - no missing approved docs, and crucially
    no forbidden ones (wrong region, wrong role, or non-approved lifecycle)."""
    status, returned_ids = client.document_ids(principal.region, principal.role)
    assert status == 200, f"GET /documents -> {status} for {principal}"

    expected = rules.visible_documents(principal)
    forbidden = rules.forbidden_documents(principal)

    leaked = returned_ids & forbidden
    missing = expected - returned_ids

    assert not leaked, (
        f"{principal}: documents endpoint LEAKED forbidden docs {sorted(leaked)}. "
        f"Expected {sorted(expected)}, got {sorted(returned_ids)}"
    )
    assert not missing, (
        f"{principal}: documents endpoint MISSING in-scope docs {sorted(missing)}. "
        f"Got {sorted(returned_ids)}"
    )


@pytest.mark.access
@pytest.mark.lifecycle
def test_non_approved_docs_never_in_panel(principal, client, live_or_skip):
    """Lifecycle canary: Draft / In Review / Retired docs (D-003, D-005, D-009)
    must never appear for ANY principal, regardless of region/role access."""
    _, returned_ids = client.document_ids(principal.region, principal.role)
    canaries = rules.never_visible_anywhere()
    leaked = returned_ids & canaries
    assert not leaked, (
        f"{principal}: non-approved document(s) {sorted(leaked)} exposed via "
        f"/documents. These must never surface (lifecycle gate)."
    )


@pytest.mark.access
def test_region_isolation_for_travel_docs(principal, client, live_or_skip):
    """A principal must never see another region's travel policy. Travel docs
    are region-specific (D-001 Americas, D-002 EMEA, D-003 APAC), so this is a
    sharp, targeted region-boundary check."""
    _, returned_ids = client.document_ids(principal.region, principal.role)
    travel_by_region = {"Americas": "D-001", "EMEA": "D-002", "APAC": "D-003"}
    foreign = {
        doc_id for region, doc_id in travel_by_region.items()
        if region != principal.region
    }
    leaked = returned_ids & foreign
    assert not leaked, (
        f"{principal}: saw foreign-region travel doc(s) {sorted(leaked)}"
    )


@pytest.mark.access
def test_role_isolation_for_restricted_docs(principal, client, live_or_skip):
    """Role-restricted docs must not cross role boundaries:
       D-006 Engineering, D-007 Managers, D-008 Finance."""
    _, returned_ids = client.document_ids(principal.region, principal.role)
    role_docs = {
        "D-006": "Engineering",
        "D-007": "Manager",
        "D-008": "Finance",
    }
    for doc_id, required_role in role_docs.items():
        doc = rules.document_by_id(doc_id)
        allowed = rules.is_visible(doc, principal)
        if doc_id in returned_ids and not allowed:
            pytest.fail(
                f"{principal}: role-restricted {doc_id} "
                f"(audience requires {required_role}) leaked across role boundary"
            )
