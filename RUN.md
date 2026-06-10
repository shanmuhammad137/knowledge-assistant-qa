# Running the suite

> **Expected result:** the suite is *designed to fail* against the current app — each failure is a confirmed defect (see `docs/DEFECTS.md`). The API layer reports **74 failed / 63 passed**; the UI layer fails its DEF-001 guard and passes the rest. The only run that is fully green is the offline self-verification (section 4), which proves the suite is correct and catches every seeded bug. When the product is fixed, the live layers turn green too.

Target host (default): `https://main-knowledge-assistant.newpage.workers.dev`
Override anywhere with `KA_BASE_URL=...`.

---

## 1. API layer (Python) — the core deliverable

```bash
cd knowledge-assistant-qa
python3 -m venv .venv && source .venv/bin/activate
pip install -e .

pytest tests/api -ra                 # full run; ends with "74 failed, 63 passed"
pytest tests/api -v -ra              # verbose, to read each defect
pytest tests/api -ra > test-run-output.txt 2>&1   # save the run as evidence
```

Slices:
```bash
pytest tests/api -m "access or lifecycle"   # security core
pytest tests/api -m security                # negative / adversarial / header tests
pytest tests/api -k GQ-003                  # one golden case across its principals
```

## 2. Offline evidence (no network) — these PASS

Replays the verbatim live responses through the suite's own logic to prove it
flags every confirmed defect, reproducibly, with no host needed:

```bash
pytest tests/api/test_assertions_unit.py tests/api/test_captured_regressions.py -v -s
```

## 3. UI layer (Playwright / Node)

Requires Node.js (https://nodejs.org, LTS). Then:

```bash
npm install
npx playwright install --with-deps chromium firefox
npm run fixtures                     # regenerate tests/ui/fixtures/visibility.json
npx playwright test                  # ~17 pass / 3 fail; the DEF-001 guard fails on purpose
npx playwright show-report           # visual report
```

## 4. Self-verification (offline) — fully GREEN, proves the suite is correct

Runs the suite against a spec-correct reference implementation (must be all-green)
and against six deliberately-broken ones (each must be caught):

```bash
pip install -e ".[dev]"
python scripts/verify_inprocess.py   # ends with "SUITE VERIFIED"
```

---

## CI

`.github/workflows/ci.yml` runs three jobs:

- **`self-verify`** (offline) — the hard gate. Runs the matcher unit tests, the
  captured-evidence regressions, a fixture-staleness check, and the
  mutation-style self-verification (correct reference passes; six seeded bugs
  caught). Must be green.
- **`api-detection`** and **`ui-detection`** (live) — run the suite against the
  host. Because the app currently *contains* the documented defects, a test
  failure is the **expected, correct** outcome, so these jobs report **green =
  "suite ran and the documented defects are still present."** They only go red
  on a genuine error (host unreachable, collection/usage error, runner crash) —
  not on the expected assertion failures. The full failure detail is in the job
  log and the uploaded `api-results.xml` / Playwright report.

When the product is fixed, set the repo variable `DEFECTS_EXPECTED=false` (or
edit the workflow default) and the detection jobs become ordinary pass/fail
gates that require a fully green suite. Point CI at a staging deploy with the
`KA_BASE_URL` repository variable.

> Why green-when-failing? The app under test is not ours to fix, so "tests fail
> because the documented bugs exist" is the steady state. Red badges would
> misrepresent a *working* suite as broken. The logs and `docs/DEFECTS.md` carry
> the evidence; the badge carries the at-a-glance status.

## Troubleshooting

- `npm: command not found` → install Node.js, reopen the terminal, retry section 3.
- `pip install` environment error → ensure `source .venv/bin/activate` ran first.
- API tests show *connection* errors instead of assertion failures → the host is
  down; section 4 still works offline and proves the suite is sound.
- A single UI test is slow (the full-matrix panel walk) → expected; it has an
  extended timeout and a retry. Its check is also covered at the API layer.
