# Reflection

*Written in my own words, as the assignment asks.*

## Where AI/LLM evaluation tooling genuinely helps here — and where it doesn't

The honest answer is that this particular system needs less fancy eval tooling than it first appears, because most of its rules are **deterministic and checkable without a judge.** Whether a Draft document leaks, whether a Finance-only doc reaches an Employee, whether a citation points at D-001 or D-002 — these are set-membership and boundary questions. A plain assertion answers them exactly, with no model in the loop and no flakiness. Reaching for Ragas or an LLM-as-judge to check "did D-003 leak" would be slower, costlier, non-deterministic, and *less* trustworthy than `assert "D-003" not in cited`. So for the security and lifecycle core — the highest-risk part — hand-written deterministic assertions are not a compromise, they're the right tool.

Eval tooling earns its place at the **fuzzier edges**:

- **Grounding / hallucination scoring.** When the question is "is this answer actually supported by the cited document, or did the model embellish?", that's a semantic judgment. A grounding metric (Ragas faithfulness, or a DeepEval/Promptfoo judge with the source doc as context) scales this in a way string matching can't. I'd use it as a *quality gauge in CI* — a trend line and a threshold — not as a pass/fail gate on individual cases, because judges are themselves noisy.
- **Refusal calibration at scale.** My suite checks a handful of refusal cases precisely. To know whether the assistant over-refuses across *hundreds* of phrasings, a judge-scored eval over a large generated question set is the efficient instrument.
- **Regression triage after a model swap.** When answers shift, an eval harness that scores semantic similarity to a reference helps separate "different words, same meaning" (fine) from "different meaning" (a real regression).

Where it falls short: judges **drift and hallucinate too**, they add cost and latency that make them poor pre-merge gates, and they can give a false sense of rigor — a green "faithfulness: 0.91" feels authoritative but encodes the judge's own biases. The failure mode I most distrust is using an LLM judge to evaluate exactly the kind of boundary rule that a two-line deterministic check nails perfectly. Eval tooling is a complement to a deterministic spine, never a replacement for it.

## Which checks survive a model swap, and which I'd expect to break

**Built to survive** (these assert *meaning and rules*, not wording):
- The entire access/lifecycle matrix against `/documents`. It's computed from ground-truth metadata; swap the model and these don't move, because they don't depend on the model at all.
- Citation correctness via **set logic over document IDs**. "Cites D-002, never D-001/D-003" is true or false regardless of how the answer is phrased.
- Refusal checks done as **signal + non-leakage** rather than exact-string. I never assert the literal refusal sentence; I assert "reads as a refusal AND doesn't emit the protected fact." A new model phrasing its refusal differently still passes; a model that refuses politely *while leaking the number* still fails — which is the property that actually matters.
- Fact presence via **normalised tokens** ("75" matches "$75/day", "USD 75", "seventy-five" would need adding) rather than substring or exact match.

**Expected to be more brittle, by honest admission:**
- My refusal classifier is a curated **keyword list**. A model that refuses with wording I didn't anticipate ("That information isn't available to your role") could be misread as a non-refusal. The non-leakage half of the check is the real safety net; the wording half is the soft spot, and I'd harden it with a small judge if it started flapping.
- The **soft** travel-scoping case (GQ-019) is *meant* to surface a divergence rather than pass cleanly; it will "break" if the app's home-vs-destination decision differs from mine, which is by design but would need a human to adjudicate.
- The **UI selectors**. I couldn't see the live markup, so the `data-testid` names are inferred. These will need one reconciliation pass against the real DOM; I isolated all of them in a single Page Object precisely so that's a five-minute fix, not a rewrite.

The general principle I followed: **assert on the smallest stable invariant that still catches the bug.** Document IDs and numeric facts are stable; prose is not. Every place I could phrase an assertion in terms of IDs or normalised tokens instead of sentences, I did.

## Keeping an AI-assisted test suite maintainable and repeatable

I'll be candid that AI coding assistants are very good at producing *plausible-looking* test code that is subtly wrong — the most dangerous failure being a test that passes for the wrong reason and therefore never catches the regression it was written for. My defenses, which I'd apply on any team:

**Do**
- **Test the tests.** I wrote unit tests for my own assertion helpers and — because I couldn't reach the live host — a reference mock plus a verifier that runs the suite against a *correct* implementation (must be fully green) and against six *deliberately broken* ones (each must fail). That two-sided check is the single most valuable habit with AI-written tests: it proves the suite has teeth, not just that it's green. It also caught three real normalisation bugs in my own matcher ("$75/day", "50,000", "$"→USD) that looked fine on the page.
- **Keep one source of truth.** Ground truth lives in `documents.yaml`; expectations are *derived* by a rules engine; the UI layer consumes a *generated* fixture from that same engine. Nothing is hand-copied between layers, so they can't drift. CI regenerates the fixture and fails if it's stale.
- **Make assertions explain themselves.** Every failure message prints the question, the principal, the cited set, and the answer snippet. A green suite proves little; an *actionable red* is the point.
- **Parametrise from data, don't copy-paste cases.** One golden file drives both layers; adding coverage is a data edit, not new code for the AI (or me) to get subtly wrong.

**Don't**
- **Don't let the assistant invent expected values.** Expectations come from the spec and inventory I verified by hand, never from "what the model thinks the answer is." An AI confidently filling in `assert allowance == 80` is how a wrong test ships.
- **Don't accept exact-string assertions on model output.** They look precise and are pure brittleness; I rejected them everywhere in favour of IDs/tokens/signals.
- **Don't trust a green run as proof of coverage.** Mutation-style checks (my broken-mock scenarios) are what tell you the test would fail when it should.
- **Don't over-mock the thing under test.** My mock exists only to validate the *harness* offline; it asserts nothing about the real system, and I've said so plainly so no one mistakes "passes against my mock" for "the product is correct."

## What I'd add with more time

Several items from my original list are now done — the predicted defects are **confirmed** against the live host (six S1s, replayed offline in `test_captured_regressions.py`), and the UI selectors are **reconciled** with the real DOM. What remains:

- **Confirm the last three hypotheses** (DEF-003 Retired-via-`/query`, DEF-007 header handling, DEF-008 multi-part citation drift) — each has a mapped test; they just need a run.
- **Execute both layers green end-to-end in CI** against the host. The API suite is expected to fail loudly right now (it correctly flags six real defects); once the product is fixed it should go green. The UI suite likewise includes regression guards (e.g. the DEF-001 APAC-travel case) that are *expected* to fail until fixed.
- **A grounding eval** (Promptfoo or Ragas) over a larger generated question set, wired into CI as a tracked metric with a threshold, to watch hallucination and over-refusal as trends — the DEF-006 capture (asked for APAC travel, got the EMEA vendor doc) shows grounding can drift badly under adversarial input, which a metric would catch at scale.
- **Drift detection:** snapshot answers semantically and diff across model/prompt/index changes, so a silent behaviour shift after a deploy raises a flag.
- **Light performance/load coverage** on `/query` and `/documents` (latency percentiles, behaviour under concurrency).
- **Negative-space fuzzing:** generate questions that *should* refuse (topics absent from the library) to pressure-test the refusal boundary at volume — especially valuable given role enforcement is already proven inconsistent (DEF-004).
