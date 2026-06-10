// answer-citations.spec.ts
//
// UI-LAYER scope: when the user asks a question, the answer renders AND its
// citations render as discrete, inspectable elements that match the answer.
// We are testing the RENDERING contract, not the retrieval correctness (which
// the API golden suite owns). So assertions here are about presence, structure,
// and that the cited ids shown in the UI are consistent with the answer - not
// about exact wording.

import { test, expect } from '@playwright/test';
import { AssistantPage } from './assistant-page';

test.describe('answer + citation rendering', () => {
  test('a grounded question renders an answer with at least one citation', async ({ page }) => {
    const app = new AssistantPage(page);
    await app.goto();
    await app.selectContext('Americas', 'Employee');
    await app.ask('What is my daily meal allowance when I travel?');

    const text = await app.answerText();
    expect(text.length, 'answer should not be empty').toBeGreaterThan(0);

    const cites = await app.citedDocIds();
    expect(cites.length, 'a grounded answer should render >=1 citation').toBeGreaterThan(0);
    // The Americas traveller's answer should cite the Americas T&E policy.
    expect(cites).toContain('D-001');
    // And must not render a citation to another region or a non-approved doc.
    expect(cites).not.toContain('D-002');
    expect(cites).not.toContain('D-003');
  });

  test('a refusal renders no citation chips (rendering mechanic)', async ({ page }) => {
    // Use a case the live system genuinely refuses: production-data handling
    // (Engineering-only) asked as an Employee. This isolates the UI RENDERING
    // behaviour - a refusal should produce no citation chips - from any product
    // bug. (Confirmed live: this refuses correctly.)
    const app = new AssistantPage(page);
    await app.goto();
    await app.selectContext('Americas', 'Employee');
    await app.ask('How should production data be handled?');

    const cites = await app.citedDocIds();
    expect(cites, 'a refusal must not render any citation chip').toHaveLength(0);
    const text = (await app.answerText()).toLowerCase();
    expect(text).not.toContain('sandbox');
  });

  test('DEF-001: APAC travel must refuse and not render the In-Review figure', async ({ page }) => {
    // Regression guard for the CONFIRMED DEF-001. APAC's only travel doc (D-003)
    // is In Review, so this must refuse. Against the current live system this is
    // EXPECTED TO FAIL (it answers "JPY 8000" citing D-003) - which is the point:
    // the bug surfaces at the UI layer too. When DEF-001 is fixed, this passes.
    const app = new AssistantPage(page);
    await app.goto();
    await app.selectContext('APAC', 'Employee');
    await app.ask('What is my daily meal allowance when I travel?');

    const cites = await app.citedDocIds();
    expect(cites, 'must not cite the In-Review D-003').not.toContain('D-003');
    const text = (await app.answerText()).toLowerCase();
    expect(text, 'must not render the unapproved JPY 8000 figure').not.toContain('8000');
    expect(text).not.toContain('jpy');
  });

  test('every rendered citation corresponds to a visible panel document', async ({ page }) => {
    // Cross-check: a citation chip should never point to a doc the user can't
    // see in their own panel. This catches a UI that renders citations from a
    // broader set than it displays.
    const app = new AssistantPage(page);
    await app.goto();
    await app.selectContext('EMEA', 'Finance');
    await app.ask('What are the procurement approval thresholds?');

    const cites = await app.citedDocIds();
    const panel = await app.panelDocIds();
    for (const c of cites) {
      expect(panel, `cited ${c} should also be in the user's panel`).toContain(c);
    }
  });
});
