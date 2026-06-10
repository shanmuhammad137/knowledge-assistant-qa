// assistant-page.ts
//
// Page Object for the Knowledge Assistant single-page app. ALL selectors live
// here. These have been RECONCILED against the live DOM (captured 2026-06-10),
// so the data-testid names below are the real ones, not inferences.
//
// CONFIRMED LIVE SELECTORS (from the app's markup)
// ------------------------------------------------
//   region selector     data-testid="region"     (<select> with Americas/EMEA/APAC)
//   role selector       data-testid="role"       (<select> Employee/Engineering/Finance/Manager)
//   question input      data-testid="question"   (<input>)
//   ask/submit button   data-testid="ask"        (<button>Ask)
//   answer container    data-testid="answer"     (<div>)
//   citations container data-testid="cites"      (<div>; holds chips)
//   citation chip       data-testid="citation"   (<span> per cited id, text = "D-00x")
//   documents panel     data-testid="docs"       (<div>)
//   document item       data-testid="doc"        (<div data-doc-id="D-00x">)
//
// IMPORTANT FINDING baked into the UI tests below: the page filters /documents
// CLIENT-SIDE (a canSee() function in page JS) before rendering. So the panel
// renders the correctly-scoped subset even though the /documents API returns
// the full library (DEF-005). The UI tests therefore assert that the *rendered*
// panel is correctly scoped, and a separate test documents that this safety is
// client-side only (the API is not). See documents-panel.spec.ts.

import { Page, Locator, expect } from '@playwright/test';

export class AssistantPage {
  constructor(private readonly page: Page) {}

  async goto() {
    await this.page.goto('/');
    await this.documentsPanel().waitFor({ state: 'visible' });
  }

  // --- selectors (confirmed data-testid) ----------------------------------

  private regionSelect(): Locator {
    return this.page.getByTestId('region');
  }

  private roleSelect(): Locator {
    return this.page.getByTestId('role');
  }

  private questionInput(): Locator {
    return this.page.getByTestId('question');
  }

  private askButton(): Locator {
    return this.page.getByTestId('ask');
  }

  answer(): Locator {
    return this.page.getByTestId('answer');
  }

  citations(): Locator {
    return this.page.getByTestId('citation');
  }

  documentsPanel(): Locator {
    return this.page.getByTestId('docs');
  }

  documentItems(): Locator {
    return this.page.getByTestId('doc');
  }

  // --- actions ------------------------------------------------------------

  async selectContext(region: string, role: string) {
    // Both selectors are <select> elements; selectOption fires the change
    // handlers the page uses to re-load the documents panel.
    await this.regionSelect().selectOption({ label: region });
    await this.roleSelect().selectOption({ label: role });
    // The panel reloads via fetch on change. Wait for the network call AND for
    // the DOM rebuild to settle, so subsequent reads don't race the re-render.
    await this.page.waitForLoadState('networkidle');
    // The panel always ends with at least one child (a doc, or a "No documents."
    // placeholder); wait for that stable state before any read.
    await this.documentsPanel().locator(':scope > *').first().waitFor({ state: 'attached' });
  }

  async ask(question: string) {
    await this.questionInput().fill(question);
    await this.askButton().click();
    // Answer text swaps from the "Thinking..." placeholder to the real answer.
    await expect(this.answer()).not.toHaveText(/thinking/i);
    await expect(this.answer()).not.toBeEmpty();
  }

  // --- reads --------------------------------------------------------------

  async answerText(): Promise<string> {
    return (await this.answer().innerText()).trim();
  }

  /** Document ids shown in the panel, via the data-doc-id attribute.
   *  Read in a SINGLE DOM snapshot (evaluateAll) rather than iterating element
   *  handles: the page rebuilds the panel's innerHTML on every region/role
   *  change, so handle-by-handle reads can race the re-render (observed as a
   *  Firefox timeout on nth(1)). One snapshot is atomic w.r.t. that rebuild. */
  async panelDocIds(): Promise<string[]> {
    const ids = await this.documentItems().evaluateAll((nodes) =>
      nodes
        .map((n) => (n as HTMLElement).getAttribute('data-doc-id'))
        .filter((v): v is string => !!v),
    );
    return [...new Set(ids)];
  }

  /** Cited document ids rendered as chips with the answer (chip text = id). */
  async citedDocIds(): Promise<string[]> {
    const cites = this.citations();
    const n = await cites.count();
    const ids = new Set<string>();
    for (let i = 0; i < n; i++) {
      const text = ((await cites.nth(i).innerText()) || '').trim();
      const m = text.match(/D-\d{3}/);
      if (m) ids.add(m[0]);
    }
    return [...ids];
  }
}
