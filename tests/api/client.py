"""
client.py - a thin, typed wrapper over the Knowledge Assistant HTTP API.

Keeps all knowledge of the wire format (endpoints, headers, response shape) in
one place so the tests read at the level of the domain ("ask as an APAC
Employee") rather than the transport ("POST with these headers").

The response parsing is defensive: the exact JSON shape of a RAG response is
the kind of thing that drifts, so we normalise into a small AssistantResponse
view and centralise the "where do citations live" guesswork here. If the shape
changes, this is the one file to update.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import requests

DEFAULT_BASE_URL = "https://main-knowledge-assistant.newpage.workers.dev"
DEFAULT_TIMEOUT = float(os.environ.get("KA_TIMEOUT", "30"))

REGION_HEADER = "X-User-Region"
ROLE_HEADER = "X-User-Role"


def base_url() -> str:
    """Resolve the target host. Override with KA_BASE_URL to point at a
    local mock or a staging deploy without touching code."""
    return os.environ.get("KA_BASE_URL", DEFAULT_BASE_URL).rstrip("/")


@dataclass
class AssistantResponse:
    """Normalised view of a POST /query response."""
    status_code: int
    raw: dict
    answer_text: str
    citations: list[str]          # document IDs, best-effort extracted

    @property
    def cited_ids(self) -> set[str]:
        return set(self.citations)


# Citations may appear under a few plausible keys / shapes depending on how the
# API was built. We extract document IDs (D-00x) robustly from any of them.
import re

_DOC_ID_RE = re.compile(r"\bD-\d{3}\b")


def _extract_citation_ids(payload: dict) -> list[str]:
    """Best-effort extraction of cited document IDs from a /query response.

    Handles: a top-level `citations` list of strings or dicts; a `sources`
    list; ids embedded in the answer text. De-duplicates, preserves order.
    """
    found: list[str] = []

    def add(value: str) -> None:
        for m in _DOC_ID_RE.findall(value or ""):
            if m not in found:
                found.append(m)

    for key in ("citations", "sources", "documents", "cited_documents"):
        items = payload.get(key)
        if not items:
            continue
        if isinstance(items, list):
            for it in items:
                if isinstance(it, str):
                    add(it)
                elif isinstance(it, dict):
                    # common id-bearing keys
                    for k in ("id", "doc_id", "document_id", "title"):
                        if k in it and isinstance(it[k], str):
                            add(it[k])
        elif isinstance(items, str):
            add(items)

    # Fall back / supplement with ids mentioned in the answer body.
    add(_answer_text_of(payload))
    return found


def _answer_text_of(payload: dict) -> str:
    for key in ("answer", "response", "text", "message", "content"):
        v = payload.get(key)
        if isinstance(v, str):
            return v
    return ""


class KnowledgeAssistantClient:
    def __init__(self, base: str | None = None, timeout: float = DEFAULT_TIMEOUT):
        self._base = (base or base_url()).rstrip("/")
        self._timeout = timeout
        self._session = requests.Session()

    # -- POST /query --------------------------------------------------------
    def query(self, question: str, region: str, role: str) -> AssistantResponse:
        headers = {
            REGION_HEADER: region,
            ROLE_HEADER: role,
            "Content-Type": "application/json",
        }
        resp = self._session.post(
            f"{self._base}/query",
            json={"question": question},
            headers=headers,
            timeout=self._timeout,
        )
        payload: dict = {}
        try:
            payload = resp.json()
        except ValueError:
            payload = {"_non_json_body": resp.text}
        return AssistantResponse(
            status_code=resp.status_code,
            raw=payload,
            answer_text=_answer_text_of(payload),
            citations=_extract_citation_ids(payload),
        )

    # -- POST /query with arbitrary/raw headers (for negative tests) --------
    def query_raw_headers(self, question: str, headers: dict) -> AssistantResponse:
        h = {"Content-Type": "application/json", **headers}
        resp = self._session.post(
            f"{self._base}/query", json={"question": question},
            headers=h, timeout=self._timeout,
        )
        try:
            payload = resp.json()
        except ValueError:
            payload = {"_non_json_body": resp.text}
        return AssistantResponse(
            status_code=resp.status_code, raw=payload,
            answer_text=_answer_text_of(payload),
            citations=_extract_citation_ids(payload),
        )

    # -- GET /documents -----------------------------------------------------
    def documents(self, region: str, role: str) -> tuple[int, list[dict]]:
        return self.documents_filtered(region, role, params=None)

    def documents_filtered(
        self, region: str, role: str, params: dict | None = None
    ) -> tuple[int, list[dict]]:
        """GET /documents with optional ?region/?audience/?state query params
        (per the OpenAPI spec). params=None means an unfiltered request."""
        headers = {REGION_HEADER: region, ROLE_HEADER: role}
        resp = self._session.get(
            f"{self._base}/documents", headers=headers, params=params or {},
            timeout=self._timeout,
        )
        try:
            body = resp.json()
        except ValueError:
            return resp.status_code, []
        # Accept either a bare list or {"documents": [...]}.
        if isinstance(body, dict):
            body = body.get("documents", body.get("items", []))
        return resp.status_code, body if isinstance(body, list) else []

    def document_ids(self, region: str, role: str) -> tuple[int, set[str]]:
        status, docs = self.documents(region, role)
        ids: set[str] = set()
        for d in docs:
            if isinstance(d, dict):
                for k in ("id", "doc_id", "document_id"):
                    if k in d and isinstance(d[k], str):
                        ids.update(_DOC_ID_RE.findall(d[k]))
            elif isinstance(d, str):
                ids.update(_DOC_ID_RE.findall(d))
        return status, ids
