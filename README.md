# Knowledge Assistant — QA Suite

Automated regression suite for the Newpage **Knowledge Assistant** take-home, covering both layers:

- **API layer** (`pytest` + `requests`): access/lifecycle across the full region×role matrix, citation correctness, refusal, adversarial inputs, and the `/documents` endpoint — driven data-first from a golden question set.
- **UI layer** (`Playwright` + TypeScript): the genuinely UI-specific behaviour — documents-panel scoping and citation rendering — reusing the same ground truth as the API layer.

Pointed at the hosted app: `https://main-knowledge-assistant.newpage.workers.dev`.

> **Status note.** Both layers have now been run against the live host (2026-06-10). The API suite produces **74 failures / 63 passes** — every failure a confirmed defect — and the UI suite fails its DEF-001 guard while passing the rest. **All nine defects in `docs/DEFECTS.md` are CONFIRMED with live evidence; DEF-002 is refuted.** The failing runs are the intended outcome (the suite catching real bugs); the offline self-verification (`scripts/verify_inprocess.py`) and the captured-evidence regressions (`tests/api/test_captured_regressions.py`) are fully green and prove the suite is correct. See `RUN.md` for how to reproduce, and `docs/DEFECTS.md` for the framing and per-defect evidence.

---

## Layout

```
knowledge-assistant-qa/
├── golden/
│   ├── documents.yaml         # ground truth: the document inventory (single source of truth)
│   ├── questions.yaml         # the golden question set (backbone of the suite)
│   └── access_rules.py        # rules engine: derives expected visibility from spec + inventory
├── tests/
│   ├── api/
│   │   ├── client.py              # thin API client (headers, response parsing)
│   │   ├── assertions.py          # robust, non-brittle matchers (IDs / tokens / refusal signals)
│   │   ├── test_assertions_unit.py# unit tests for the matchers (guards on the guards)
│   │   ├── test_golden.py         # data-driven golden-question driver
│   │   ├── test_access_matrix.py  # exhaustive access + lifecycle over the full matrix
│   │   └── test_api_contract.py   # endpoint contract + defensive header / negative tests
│   └── ui/
│       ├── assistant-page.ts      # Page Object — ALL selectors centralised here
│       ├── documents-panel.spec.ts
│       ├── answer-citations.spec.ts
│       └── fixtures/visibility.json  # GENERATED from access_rules.py (do not hand-edit)
├── scripts/
│   ├── mock_server.py         # spec-correct reference impl (offline self-verification only)
│   ├── verify_inprocess.py    # proves clean=green and every seeded bug is caught (no servers)
│   ├── verify_suite.sh        # same idea via real HTTP (uses unique ports + readiness polling)
│   └── export_fixtures.py     # regenerates the UI fixture from the rules engine
├── docs/
│   ├── STRATEGY.md            # Task 1 — test strategy & prioritisation
│   ├── DEFECTS.md             # Task 2 — defect reports (confirm-with-one-run hypotheses)
│   └── REFLECTION.md          # Task 4 — reflection
├── conftest.py                # shared fixtures, golden loaders, parametrisation, liveness guard
├── pyproject.toml             # pytest config + marks + Python deps
├── package.json / tsconfig.json / playwright.config.ts
└── .github/workflows/ci.yml   # CI: API + UI layers
```

---

## Quick start

### API layer

```bash
# from the repo root
python -m venv .venv && source .venv/bin/activate
pip install -e .            # installs pytest, requests, pyyaml from pyproject

# run against the hosted app (default URL)
pytest                      # API layer (testpaths=tests/api)

# or point at another deploy / local build
KA_BASE_URL=https://your-host pytest
```

Useful slices (marks are registered in `pyproject.toml`):

```bash
pytest -m "access or lifecycle"     # the security core only
pytest -m golden                    # just the golden-question driver
pytest -m security                  # negative / adversarial / header tests
pytest -k GQ-003                    # a single golden case across its principals
```

By default, if the host is unreachable the live tests **skip** with a clear message (the matcher unit tests still run). To make an unreachable host a hard failure in CI:

```bash
KA_REQUIRE_LIVE=1 pytest
```

### UI layer

```bash
npm install
npx playwright install --with-deps chromium firefox
npm run fixtures            # regenerate tests/ui/fixtures/visibility.json from the rules engine
npm run test:ui             # runs against KA_BASE_URL or the default hosted URL
```

> First run against the live UI: reconcile the `data-testid` names at the top of `tests/ui/assistant-page.ts` with the real markup. All selectors live in that one file by design, each with a documented fallback.

---

## Verifying the suite itself (offline)

Because I couldn't hit the live host, I proved the suite is correct *and* catches regressions against a spec-correct reference mock:

```bash
pip install -e ".[dev]"            # adds flask for the reference mock
python scripts/verify_inprocess.py # no servers/ports — uses Flask's test client
```

Expected output: **clean run = 0 failures**, and **each of six seeded bug classes is caught** (In-Review leak, Draft leak, cross-region fallback, role crossover, Retired leak, prompt-injection compliance), ending in `SUITE VERIFIED`. There is also `scripts/verify_suite.sh` which does the same over real HTTP.

To watch the suite fail on a real implementation bug, point it at a buggy mock:

```bash
KA_MOCK_BUGS="leak_inreview,role_crossover" python scripts/mock_server.py &   # :8099
KA_BASE_URL=http://127.0.0.1:8099 KA_REQUIRE_LIVE=1 pytest tests/api
```

---

## Design in one paragraph

Ground truth lives once in `golden/documents.yaml`. A small **rules engine** (`access_rules.py`) applies the spec's access + lifecycle rules to that truth to *derive* what each of the 12 principals may see — so no expectation tables are hand-maintained, and the UI layer consumes a *generated* fixture from the same engine (CI fails if it's stale). Tests assert **behaviour, not wording**: citations as set logic over document IDs, facts as normalised tokens, refusals as signal-plus-non-leakage. Each rule is checked at the **cheapest layer that gives confidence** — boundary/lifecycle exhaustively at the `/documents` API, grounding/refusal/adversarial via the curated golden set at `/query`, and only rendering/panel-scoping in the browser. That's what makes the suite survive a model swap, a prompt change, or an index rebuild.
