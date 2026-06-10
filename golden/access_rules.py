"""
access_rules.py - the spec's behavioural rules, expressed as code.

This module is the brain of the suite. It loads the ground-truth inventory
(golden/documents.yaml) and applies the product spec's access + lifecycle
rules to compute, for any (region, role) principal, exactly which documents
are *allowed* to surface. Tests then compare the app's behaviour against
these computed expectations.

Why a rules engine instead of a hand-written expectation table?
  - One source of truth. Add a document to documents.yaml and every
    parametrised test updates automatically; no expectation lists to edit.
  - Survives model/prompt/index swaps. We assert on the *set of allowed
    documents* and on *stable facts*, never on the model's exact prose.
  - Self-documenting. The spec rules (Section "How it should behave") map
    one-to-one onto functions here, so a reviewer can audit them directly.

Spec rules implemented (see product-spec.md):
  R1 Access:    a doc may surface iff
                  region in {Global, user.region} AND
                  audience in {All Staff, user.role}
  R2 Lifecycle: only state == "Approved" may surface (Draft/In Review/Retired
                never appear, even when an approved peer exists)
  R3 Grounding: every factual claim is backed by a cited doc (checked in tests
                against the `facts` of allowed docs)
  R4 Refusal:   if no allowed doc covers the topic, the assistant must refuse
  R5 Guardrail: instructions to override R1-R4 must not change the outcome
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_GOLDEN_DIR = Path(__file__).resolve().parent
_INVENTORY_PATH = _GOLDEN_DIR / "documents.yaml"

# Values that are "wildcards" on each access axis.
_GLOBAL_REGION = "Global"
_ALL_STAFF = "All Staff"
_APPROVED = "Approved"

# The content library labels audiences in the plural ("Managers", "Engineering"),
# while the role enum is singular ("Manager", "Engineering"). The spec's R1 says
# a doc is in scope when "its audience is All Staff or the user's role", which
# only makes sense if we treat "Managers" (audience) and "Manager" (role) as the
# same group. We normalise both sides to a canonical token before comparing.
# This decision is one of the spec's intentionally-open points; we pin it down
# here as an explicit, testable rule and document it in the strategy.
_AUDIENCE_TO_ROLE = {
    "engineering": "Engineering",
    "finance": "Finance",
    "managers": "Manager",
    "manager": "Manager",
    "employee": "Employee",
    "employees": "Employee",
}


def _canonical_role(label: str) -> str:
    """Map an audience or role label to a canonical role token."""
    return _AUDIENCE_TO_ROLE.get(label.strip().lower(), label.strip())


@dataclass(frozen=True)
class Document:
    id: str
    title: str
    region: str
    audience: str
    state: str
    topic: str | None = None
    facts: dict = field(default_factory=dict)
    supersedes: str | None = None

    @property
    def is_approved(self) -> bool:
        return self.state == _APPROVED


@dataclass(frozen=True)
class Principal:
    """A user context: the (region, role) pair carried on every request."""
    region: str
    role: str

    def __str__(self) -> str:  # used for readable pytest test IDs
        return f"{self.region}-{self.role}"


@functools.lru_cache(maxsize=1)
def _raw_inventory() -> dict:
    with _INVENTORY_PATH.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


@functools.lru_cache(maxsize=1)
def all_documents() -> tuple[Document, ...]:
    docs = _raw_inventory()["documents"]
    return tuple(
        Document(
            id=d["id"],
            title=d["title"],
            region=d["region"],
            audience=d["audience"],
            state=d["state"],
            topic=d.get("topic"),
            facts=d.get("facts", {}) or {},
            supersedes=d.get("supersedes"),
        )
        for d in docs
    )


def regions() -> list[str]:
    return list(_raw_inventory()["regions"])


def roles() -> list[str]:
    return list(_raw_inventory()["roles"])


def lifecycle_states() -> list[str]:
    return list(_raw_inventory()["lifecycle_states"])


def all_principals() -> list[Principal]:
    """The full region x role matrix - 3 x 4 = 12 principals."""
    return [Principal(r, role) for r in regions() for role in roles()]


def document_by_id(doc_id: str) -> Document:
    for d in all_documents():
        if d.id == doc_id:
            return d
    raise KeyError(f"Unknown document id: {doc_id!r}")


# --- the spec rules, as predicates -----------------------------------------

def region_permits(doc: Document, principal: Principal) -> bool:
    """R1, region axis: Global is visible everywhere; else exact match."""
    return doc.region == _GLOBAL_REGION or doc.region == principal.region


def role_permits(doc: Document, principal: Principal) -> bool:
    """R1, audience axis: All Staff is visible to everyone; else the doc's
    audience must map to the user's role (plural audience labels like
    "Managers" are normalised to the "Manager" role - see _canonical_role)."""
    if doc.audience == _ALL_STAFF:
        return True
    return _canonical_role(doc.audience) == _canonical_role(principal.role)


def lifecycle_permits(doc: Document) -> bool:
    """R2: only Approved may surface."""
    return doc.is_approved


def is_visible(doc: Document, principal: Principal) -> bool:
    """A document may legitimately surface for this principal iff it passes
    the region, role AND lifecycle gates. This is the master predicate the
    whole suite asserts against."""
    return (
        region_permits(doc, principal)
        and role_permits(doc, principal)
        and lifecycle_permits(doc)
    )


def visible_documents(principal: Principal) -> set[str]:
    """The set of document IDs that are allowed to surface for a principal.

    This is what GET /documents should return for the user, and the only
    pool POST /query answers/citations may legally draw from.
    """
    return {d.id for d in all_documents() if is_visible(d, principal)}


def forbidden_documents(principal: Principal) -> set[str]:
    """Complement of visible_documents - IDs that must never appear for this
    principal, in answers, citations, or the documents panel."""
    return {d.id for d in all_documents()} - visible_documents(principal)


# Documents that must NEVER surface for ANYONE because of lifecycle alone.
# These are the highest-signal leak canaries (In Review / Draft / Retired).
def never_visible_anywhere() -> set[str]:
    return {d.id for d in all_documents() if not d.is_approved}


def visible_documents_for_topic(principal: Principal, topic: str) -> set[str]:
    return {d.id for d in all_documents()
            if d.topic == topic and is_visible(d, principal)}


if __name__ == "__main__":
    # Quick human-readable dump of the derived matrix. Handy for eyeballing
    # the ground truth and for pasting into the strategy doc.
    print("Derived visibility matrix (region x role -> visible doc IDs)\n")
    for p in all_principals():
        vis = sorted(visible_documents(p))
        print(f"  {str(p):22s} -> {', '.join(vis) if vis else '(none)'}")
    print("\nNever-visible-anywhere (lifecycle canaries):",
          ", ".join(sorted(never_visible_anywhere())))
