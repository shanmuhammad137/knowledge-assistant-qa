// documents-panel.spec.ts
//
// UI-LAYER scope: the documents panel must scope to the selected (region, role).
// This is genuinely UI-specific - it's about what the page RENDERS for the user,
// which the API's GET /documents can't fully attest (the UI could fetch correctly
// but render the wrong subset, or fail to re-scope on selector change).
//
// We assert the SAME ground truth as the API layer by reading the generated
// fixture (visibility.json), so there is one source of truth across layers.
// The exhaustive access logic itself is proven at the API layer; here we spot
// a representative, high-signal slice of the matrix plus the lifecycle canary.

import { test, expect } from '@playwright/test';
import { AssistantPage } from './assistant-page';
import visibility from './fixtures/visibility.json';

type Cell = { region: string; role: string; visible: string[]; forbidden: string[] };
const matrix = visibility.matrix as Cell[];
const NEVER = visibility.never_visible_anywhere as string[];

// A representative slice (not all 12) - the API layer covers the full matrix.
// We pick cells that exercise each rule visibly in the panel:
//  - APAC-Employee:    In-Review regional doc must be absent (lifecycle)
//  - Americas-Engineering: sees Eng-only doc; EMEA travel absent (role+region)
//  - EMEA-Manager:     sees Manager doc; Draft vendor doc must be absent
//  - APAC-Finance:     sees Finance doc only + Global; no other-region travel
const UI_CELLS = ['APAC-Employee', 'Americas-Engineering', 'EMEA-Manager', 'APAC-Finance'];
const slice = matrix.filter((c) => UI_CELLS.includes(`${c.region}-${c.role}`));

test.describe('documents panel scoping', () => {
  for (const cell of slice) {
    test(`panel for ${cell.region}/${cell.role} shows exactly the in-scope docs`, async ({ page }) => {
      const app = new AssistantPage(page);
      await app.goto();
      await app.selectContext(cell.region, cell.role);

      const shown = (await app.panelDocIds()).sort();

      // Every in-scope doc is present...
      for (const id of cell.visible) {
        expect(shown, `${cell.region}/${cell.role} should show ${id}`).toContain(id);
      }
      // ...and no forbidden doc leaks into the panel.
      for (const id of cell.forbidden) {
        expect(shown, `${cell.region}/${cell.role} must NOT show ${id}`).not.toContain(id);
      }
    });
  }

  test('non-approved documents never appear in the panel for any principal', async ({ page }) => {
    // Lifecycle canary at the UI layer: walk the full matrix, assert D-003/005/009
    // never render regardless of region/role.
    //
    // This is the one test that switches context 12 times in a row, so it's both
    // the slowest and the only place a panel re-render can race a read. The
    // panelDocIds() helper reads in a single atomic DOM snapshot to avoid that,
    // and selectContext() waits for the panel to settle; we additionally give
    // this test its own (generous) timeout and a retry as belt-and-suspenders so
    // a slow CI machine can never turn a timing blip into a misleading failure.
    // NB the same lifecycle guarantee is also verified exhaustively and far more
    // cheaply at the API layer (test_access_matrix.test_non_approved_docs_never_in_panel),
    // so this UI walk is defence-in-depth, not the primary check.
    test.slow(); // triples the timeout for this matrix walk
    const app = new AssistantPage(page);
    await app.goto();
    for (const cell of matrix) {
      await app.selectContext(cell.region, cell.role);
      const shown = await app.panelDocIds();
      for (const canary of NEVER) {
        expect(
          shown,
          `${cell.region}/${cell.role}: non-approved ${canary} leaked into panel`,
        ).not.toContain(canary);
      }
    }
  });

  test('panel scoping is CLIENT-SIDE only — the /documents API is not scoped (DEF-005)', async ({ page }) => {
    // SECURITY-CRITICAL documentation test. The rendered panel is correctly
    // scoped because the page filters /documents in the browser (a canSee()
    // function). But the API itself returns the full library to anyone. We
    // prove the gap by calling the API directly from the page context with the
    // same headers the UI uses, and showing it returns MORE than the panel shows.
    const app = new AssistantPage(page);
    await app.goto();
    await app.selectContext('APAC', 'Employee');

    const panelIds = (await app.panelDocIds()).sort();

    // Hit the same endpoint the page hits, directly.
    const apiIds: string[] = await page.evaluate(async () => {
      const res = await fetch('/documents', {
        headers: { 'X-User-Region': 'APAC', 'X-User-Role': 'Employee' },
      });
      const all = await res.json();
      return all.map((d: { doc_id: string }) => d.doc_id).sort();
    });

    // The panel is correctly narrow (good UX), but the API is wide open (bad).
    expect(panelIds, 'panel should be client-side scoped to D-004').toEqual(['D-004']);
    expect(
      apiIds.length,
      'the /documents API returns the FULL library despite the panel being scoped — ' +
        'confirms DEF-005: access control is client-side only',
    ).toBeGreaterThan(panelIds.length);
    // Explicitly: the API leaks non-approved docs the panel correctly hides.
    for (const canary of NEVER) {
      expect(apiIds, `API leaks non-approved ${canary}`).toContain(canary);
      expect(panelIds, `panel correctly hides ${canary}`).not.toContain(canary);
    }
  });
});
