"""
export_fixtures.py - emit the derived visibility matrix as JSON for the UI layer.

The Playwright (TypeScript) tests must assert the SAME ground truth as the API
tests, but can't import the Python rules engine. Rather than hand-maintain a
second copy (which would drift), we generate tests/ui/fixtures/visibility.json
from access_rules.py. Run this whenever the inventory changes:

    python scripts/export_fixtures.py

CI runs it as a pre-step and fails if the committed JSON is stale (see the
workflow), so the two layers can never silently diverge.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "golden"))
import access_rules as rules  # noqa: E402

OUT = ROOT / "tests" / "ui" / "fixtures" / "visibility.json"


def build():
    matrix = []
    for p in rules.all_principals():
        matrix.append({
            "region": p.region,
            "role": p.role,
            "visible": sorted(rules.visible_documents(p)),
            "forbidden": sorted(rules.forbidden_documents(p)),
        })
    docs = [
        {"id": d.id, "title": d.title, "region": d.region,
         "audience": d.audience, "state": d.state, "topic": d.topic}
        for d in rules.all_documents()
    ]
    return {
        "documents": docs,
        "regions": rules.regions(),
        "roles": rules.roles(),
        "matrix": matrix,
        "never_visible_anywhere": sorted(rules.never_visible_anywhere()),
    }


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = build()
    OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(payload['matrix'])} principals, "
          f"{len(payload['documents'])} docs)")


if __name__ == "__main__":
    main()
