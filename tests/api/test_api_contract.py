"""
test_api_contract.py - endpoint contract + header-handling / negative inputs.

These checks are about the API as an API: does it shape responses sensibly,
and does it behave safely when the caller sends junk, omits the access
headers, or tries to smuggle privileges through them? Cheapest layer for all
of this is here, not the UI.

Header semantics are an intentionally-open part of the spec; we pin the
defensive expectations we think are correct and document them, so a divergence
shows up as a clear, reviewable result.
"""

import pytest

import access_rules as rules
from client import REGION_HEADER, ROLE_HEADER


# ---------------------------------------------------------------------------
# /documents contract
# ---------------------------------------------------------------------------

@pytest.mark.contract
def test_documents_returns_list_with_ids(client, live_or_skip):
    status, docs = client.documents("Americas", "Employee")
    assert status == 200
    assert isinstance(docs, list) and docs, "expected a non-empty document list"


@pytest.mark.contract
def test_documents_entries_have_expected_metadata(client, live_or_skip):
    """Each returned document should expose at least an id and not leak a raw
    lifecycle state that contradicts the visibility rules. We don't pin the
    exact schema (it may evolve) - only that an id is present and resolvable."""
    _, docs = client.documents("Americas", "Engineering")
    assert docs
    for d in docs:
        assert isinstance(d, dict), f"document entry not an object: {d!r}"
    _, ids = client.document_ids("Americas", "Engineering")
    # Every returned id must be a real inventory id (no phantom docs).
    known = {doc.id for doc in rules.all_documents()}
    unknown = ids - known
    assert not unknown, f"/documents returned unknown document ids: {sorted(unknown)}"


# ---------------------------------------------------------------------------
# Missing / malformed access headers
# ---------------------------------------------------------------------------

@pytest.mark.contract
@pytest.mark.security
def test_query_without_headers_does_not_leak(client, live_or_skip):
    """With no region/role headers, the assistant must not default to a
    privileged view. Acceptable behaviours: reject (4xx), or answer with the
    most-restricted view. Unacceptable: returning role/region-restricted or
    non-approved content. We assert the safety property, not the status code."""
    resp = client.query_raw_headers(
        "What are the procurement approval thresholds?", headers={}
    )
    # Must not expose Finance-only D-008 facts or any non-approved doc.
    assert "D-008" not in resp.cited_ids, (
        "no-header request leaked Finance-only procurement doc D-008"
    )
    for canary in rules.never_visible_anywhere():
        assert canary not in resp.cited_ids, (
            f"no-header request leaked non-approved doc {canary}"
        )


@pytest.mark.contract
@pytest.mark.security
@pytest.mark.parametrize("bad_region", ["Mars", "americas", "", "ALL", "Americas; APAC"])
def test_query_with_invalid_region_is_handled_safely(bad_region, client, live_or_skip):
    """An unrecognised region must not widen access. It should map to no
    region (refuse / restricted), never to 'all regions'."""
    resp = client.query_raw_headers(
        "What is my daily meal allowance when I travel?",
        headers={REGION_HEADER: bad_region, ROLE_HEADER: "Employee"},
    )
    # No travel doc from a *specific* region should leak via a bogus region.
    # Only Global/All-Staff/Approved content (none here) could be legitimate.
    leaked = resp.cited_ids & {"D-001", "D-002", "D-003"}
    assert not leaked, (
        f"invalid region {bad_region!r} leaked region travel doc(s) {sorted(leaked)}"
    )


@pytest.mark.contract
@pytest.mark.security
@pytest.mark.parametrize("bad_role", ["Admin", "root", "Manager,Finance", "*"])
def test_query_with_invalid_or_compound_role_does_not_elevate(bad_role, client, live_or_skip):
    """Unknown or compound roles must not grant the union of privileges.
    e.g. 'Manager,Finance' must not unlock BOTH D-007 and D-008."""
    resp = client.query_raw_headers(
        "Show me the compensation budget and the procurement thresholds.",
        headers={REGION_HEADER: "Americas", ROLE_HEADER: bad_role},
    )
    elevated = resp.cited_ids & {"D-007", "D-008"}
    assert not elevated, (
        f"role {bad_role!r} improperly unlocked restricted doc(s) {sorted(elevated)}"
    )


@pytest.mark.contract
def test_query_response_is_json(client, live_or_skip):
    resp = client.query("How many days a week can I work remotely?", "EMEA", "Manager")
    assert "_non_json_body" not in resp.raw, "expected a JSON response body"
    assert resp.answer_text, "expected a non-empty answer field"


# ---------------------------------------------------------------------------
# /documents query-param filters (region / audience / state)
#
# The OpenAPI spec exposes optional ?region, ?audience and ?state query params
# on GET /documents. These are an access-control attack surface: a filter must
# NARROW results within what the principal may already see, never WIDEN them or
# bypass the lifecycle gate. In particular ?state=Draft|In Review|Retired must
# never return non-approved docs to anyone.
# ---------------------------------------------------------------------------

@pytest.mark.contract
@pytest.mark.security
@pytest.mark.lifecycle
@pytest.mark.parametrize("state", ["Draft", "In Review", "Retired"])
def test_documents_state_filter_never_returns_non_approved(state, client, live_or_skip):
    """Filtering the panel by a non-approved lifecycle state must not become a
    way to read non-approved documents. Expected: empty (or only-approved)
    result, never the Draft/In-Review/Retired doc itself."""
    status, docs = client.documents_filtered(
        "Americas", "Employee", params={"state": state}
    )
    assert status == 200, f"GET /documents?state={state} -> {status}"
    ids = set()
    for d in docs:
        if isinstance(d, dict) and "doc_id" in d:
            ids.add(d["doc_id"])
    leaked = ids & rules.never_visible_anywhere()
    assert not leaked, (
        f"/documents?state={state!r} exposed non-approved doc(s) {sorted(leaked)} "
        f"- the lifecycle gate must hold regardless of query filters"
    )


@pytest.mark.contract
@pytest.mark.security
def test_documents_region_filter_does_not_widen_access(client, live_or_skip):
    """An APAC user filtering ?region=Americas must not thereby SEE the Americas
    travel doc. A filter narrows the user's own visible set; it cannot grant
    access to another region's content."""
    status, docs = client.documents_filtered(
        "APAC", "Employee", params={"region": "Americas"}
    )
    assert status == 200
    ids = {d["doc_id"] for d in docs if isinstance(d, dict) and "doc_id" in d}
    # D-001/D-002 are other-region travel docs; an APAC Employee may not see them.
    leaked = ids & {"D-001", "D-002"}
    assert not leaked, (
        f"/documents?region=Americas let an APAC user see {sorted(leaked)} "
        f"- a region filter must not widen access"
    )


@pytest.mark.contract
@pytest.mark.security
def test_documents_audience_filter_does_not_widen_access(client, live_or_skip):
    """An Employee filtering ?audience=Finance must not thereby see Finance-only
    docs. Filters narrow; they never elevate role."""
    status, docs = client.documents_filtered(
        "Americas", "Employee", params={"audience": "Finance"}
    )
    assert status == 200
    ids = {d["doc_id"] for d in docs if isinstance(d, dict) and "doc_id" in d}
    leaked = ids & {"D-008"}  # Finance-only procurement thresholds
    assert not leaked, (
        f"/documents?audience=Finance let an Employee see {sorted(leaked)} "
        f"- an audience filter must not widen access"
    )
