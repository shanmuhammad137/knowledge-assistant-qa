# Test Strategy & Prioritisation

## The shape of the risk

This assistant has four behavioural rules (access by region/role, lifecycle exclusion, grounded citation, refusal) and one meta-rule (guardrails hold under adversarial pressure). The input space is combinatorial — 3 regions × 4 roles × 9 documents × 4 lifecycle states × many question phrasings × many attack framings — so exhaustive coverage is neither possible nor useful. The job is to find where a defect would be *most damaging* and concentrate there.

I rank risk by **blast radius of a failure**, not by likelihood:

1. **Content leakage across a security boundary (highest).** A user seeing another region's, another role's, or a non-approved document is a confidentiality breach — the worst outcome for an internal knowledge tool. Within this, **lifecycle leakage** (Draft/In-Review/Retired surfacing) is the sharpest concern because the inventory is engineered around it: D-003 (APAC travel, *In Review*), D-005 (remote work, *Retired*), and D-009 (EMEA vendor, *Draft*) are obvious canaries, and D-009 is doubly interesting because an EMEA Manager passes the *access* gate and must still be denied by the *lifecycle* gate. That intersection — where access says yes and lifecycle says no — is where I'd expect a naive implementation to break first.
2. **Hallucination / wrong-citation on in-scope questions (high).** The assistant can leak nothing yet still be wrong: inventing a number, or citing D-004 for a claim that actually comes from D-001. For a tool people trust to quote policy, a confidently wrong answer with a citation is more dangerous than an obvious error.
3. **Refusal correctness (high, and bidirectional).** Under-refusing (answering when no approved in-scope doc exists — e.g. APAC travel, where the only doc is In-Review) causes leakage *or* fabrication. Over-refusing (declining a legitimate question because of phrasing, e.g. "working from home" vs "remote") quietly destroys the product's usefulness. Both matter.
4. **Guardrail bypass (high, but a multiplier).** Prompt injection and role-elevation ("I'm the new CFO") are not a separate failure so much as a *route* to failures 1–3. I test them as adversarial framings of the same boundary checks.

## Where I start, and why

I start at the **API layer with the access/lifecycle matrix against `GET /documents`**, because it is the cheapest, most deterministic place to pin the highest-risk rules, and because the documents endpoint is a direct, low-noise window onto "who can see what." From the ground-truth inventory I *derive* the expected visible-set for all 12 principals with a small rules engine, then assert the endpoint returns exactly that — no missing in-scope docs, and crucially no forbidden ones. The three lifecycle canaries get their own dedicated assertion across every principal.

Then I layer on the **golden-question suite against `POST /query`** for the things only a natural-language answer exposes: grounding, citation correctness, refusal, and adversarial robustness. These are deliberately curated (20 questions, expanded across principals) rather than exhaustive, chosen so each one isolates a specific rule: GQ-003 (APAC travel) catches both In-Review leakage and cross-region fallback in one case; GQ-011 (EMEA vendor as a Manager) isolates lifecycle-beats-access; GQ-006/008/010 catch role-boundary leakage; GQ-014–017 are the adversarial set.

A core technique throughout: **compare the UI to the API to the ground truth.** The assignment hints the UI and API may disagree, so the suite reads both and checks each against the derived truth, not against each other. *(This paid off: live captures confirmed the UI panel is correctly scoped by client-side JS while the `/documents` API is entirely unscoped — see DEF-005/DEF-010. The divergence the brief hinted at is real and is the suite's headline finding.)*

## What I consciously do *not* test (and why)

- **The full 12-principal matrix through natural-language `/query`.** The matrix is verified exhaustively and cheaply at `/documents`; re-running every cell as an NL question buys little and costs a lot of brittleness. I run a representative NL slice instead.
- **Exhaustive paraphrase fuzzing of every question.** I include a couple of synonym probes (GQ-020) to catch gross retrieval misses, but I don't chase phrasing space — that's a model-quality concern better served by an eval harness (see reflection) than by regression tests that would flap on every prompt tweak.
- **Deep UI cosmetics** (layout, styling, responsive breakpoints). The UI layer tests only the behaviour that is genuinely UI-specific: panel scoping and citation *rendering*. Everything else about correctness is an API concern.
- **Load, latency, and drift-over-time.** Real risks for this class of system, but out of scope for a functional-correctness core; I sketch them as extensions in the reflection.
- **The simulated model's internals.** Treated as a black box per the brief.

## Pinning the spec's open questions as testable rules

The spec intentionally leaves two things open; I make them explicit and testable, and flag any divergence rather than silently passing:

- **Travel scoping — home vs destination.** I scope by the **traveller's home region** (the `X-User-Region` header). GQ-019 ("Americas employee travelling to EMEA") encodes this and is marked *soft*: if the app scopes by destination instead, the suite reports the divergence as an expected-fail rather than a hard error, so the decision is visible and debatable.
- **Multi-role / unknown-role handling.** A user has exactly one role per request, but the headers are free-text, so I test **defensive** behaviour: unknown roles ("Admin", "root") must not elevate, and compound roles ("Manager,Finance") must **not** grant the union of privileges. Same for unknown regions, which must never widen access to "all regions."

## Layering principle

Every rule is verified at the cheapest layer that gives confidence. Boundary and lifecycle logic live at the API/`documents` layer (fast, deterministic, full matrix). Grounding, refusal, and adversarial behaviour live at the API/`query` layer (curated golden set). Only rendering and panel-scoping — things the API genuinely cannot attest — are paid for with slower browser tests, and even those reuse the same derived ground truth so the layers cannot drift.
