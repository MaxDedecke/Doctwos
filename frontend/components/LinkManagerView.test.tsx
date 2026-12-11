import type { CodeEntity } from '@/types/domain';
/**
 * O-060: `LinkManagerView.tsx` hatte keinen Test -- das manuelle Verknüpfen und
 * Bewerten von Quellen (DOC-F-081) war damit vollständig ungeprüft, obwohl es
 * die einzige Stelle ist, an der ein Mensch die vom Parser/LLM erzeugten
 * Verknüpfungen korrigiert.
 *
 * Die Ansicht spricht ihr Backend direkt über `fetch` an (nicht über den
 * axios-`api`-Wrapper), deshalb wird hier ein nach URL routender fetch-Stub
 * benutzt statt eines Modul-Mocks. `TopicsPanel` ist als eigener,
 * Admin-exklusiver Bereich mit eigenem Datenabruf gestubbt -- geprüft wird nur,
 * ob der Link Manager ihn überhaupt anbietet, nicht sein Innenleben.
 *
 * Die drei Doku-Bereiche des Punktes (Filterleiste, manueller Picker,
 * Linkkarten-Interaktionen) sind unten je ein `describe`-Block.
 *
 * O-165: Die Linkliste rendert gefenstert (@tanstack/react-virtual) und misst
 * dafür `offsetHeight`, das jsdom mangels Layout immer als 0 meldet -- ohne den
 * Spy in `beforeEach` hielte der Virtualizer den Container für 0px hoch und
 * würde keine einzige Karte rendern (gleiches Vorgehen wie in `Sidebar.test.tsx`).
 */
import React from 'react';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import { LinkManagerView } from './LinkManagerView';
import type { LinkSetItem, WorkspaceOptions } from '@/lib/linkSets';

vi.mock('./TopicsPanel', () => ({ TopicsPanel: () => <div data-testid="topics-panel" /> }));

const PROJECT = { id: 3, name: 'Rentenkasse' };

type EntityLink = {
  id: number; entity_id: number; entity?: CodeEntity; doc_title: string; doc_url: string | null;
  doc_source_id?: number | null;
  doc_location?: { section: string | null; page: number | null; start_line: number | null; end_line: number | null } | null;
  source_type: string | null; score: number | null; link_type: string; status: string;
  context: string | null; created_by: string;
};

function entityLink(overrides: Partial<EntityLink> = {}): EntityLink {
  return {
    id: 1,
    entity_id: 11,
    entity: { id: 11, name: 'ZAHLUNG', type: 'program', file_path: 'src/ZAHLUNG.cbl', start_line: 12, end_line: 40, source_id: 7 },
    doc_title: 'Zahlungslauf-Handbuch',
    doc_url: 'https://wiki/zahlung',
    doc_source_id: 9,
    source_type: 'Confluence',
    score: 0.8,
    link_type: 'semantic',
    status: 'pending',
    context: null,
    created_by: 'system',
    ...overrides,
  };
}

function knowledgeLink(overrides: Record<string, unknown> = {}) {
  return {
    id: 50,
    source_a: { type: 'document', title: 'Fachkonzept', url: null, source_type: 'Confluence', doc_source_id: 21 },
    source_b: { type: 'document', title: 'Betriebshandbuch', url: null, source_type: 'Confluence', doc_source_id: 22 },
    score: 0.6,
    link_type: 'semantic',
    status: 'pending',
    context: null,
    created_by: 'system',
    ...overrides,
  };
}

interface Routes {
  sections?: unknown;
  entityLinks?: EntityLink[];
  entityCounts?: { pending: number; approved: number; rejected: number };
  knowledgeLinks?: ReturnType<typeof knowledgeLink>[];
  knowledgeCounts?: { pending: number; approved: number; rejected: number };
  entities?: Array<Omit<CodeEntity, 'id' | 'start_line'> & { id: number | string; start_line?: number }>;
  docSearch?: Array<{ title: string; url?: string | null; source_type?: string | null; source_id?: number; chunk_id?: number; path?: string }>;
  patchOk?: boolean;
  postOk?: boolean;
  postError?: string;
  llmReview?: { score?: number; context?: string; detail?: string };
  llmReviewOk?: boolean;
  projectSources?: Array<{ id: number; name: string }>;
  entityEstimate?: { entities_to_scan: number; estimated_llm_reviews_max: number; estimated_embedding_calls_max: number };
  knowledgeEstimate?: { chunk_count: number; estimated_llm_reviews_max: number };
  workspaceOptions?: WorkspaceOptions;
  searchItems?: LinkSetItem[];
}

function workspaceOptions(last: WorkspaceOptions['last'] = { code_docs: null, docs_docs: null }): WorkspaceOptions {
  return {
    project_id: 3,
    pairings: [
      { key: 'code_docs', a: 'code', b: 'docs', task_type: 'entity_links' },
      { key: 'docs_docs', a: 'docs', b: 'docs', task_type: 'knowledge_links' },
    ],
    kinds: {
      code: { total: 65, facets: [{ name: 'entity_type', groups: [
        { key: 'cobol', count: 60, values: [{ value: 'paragraph', count: 50 }, { value: 'section', count: 8 }, { value: 'program', count: 2 }] },
        { key: 'java', count: 5, values: [{ value: 'method', count: 5 }] },
      ] }] },
      docs: { total: 10, facets: [{ name: 'source', groups: [
        { key: 'Local', count: 4, values: [{ value: '9', label: 'Handbuch.pdf', count: 4 }] },
        { key: 'Jira', count: 6, values: [{ value: '11', label: 'Jira PROJ', count: 6 }] },
      ] }] },
    },
    last,
  };
}

/** fetch-Stub, der die Endpunkte der Ansicht nach URL + Methode beantwortet. */
function stubFetch(routes: Routes = {}) {
  const json = (body: unknown, ok = true, status = 200) => ({ ok, status, json: async () => body });
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const method = (init?.method || 'GET').toUpperCase();

    if (method === 'PATCH') return json({ context: JSON.parse(String(init!.body)).context ?? null }, routes.patchOk !== false);
    if (method === 'DELETE') return json({}, true);
    if (url.includes('/llm-review')) return json(routes.llmReview ?? { score: 0.95, context: 'LLM-Begründung' }, routes.llmReviewOk !== false);
    if (method === 'POST' && url.includes('/compute')) return json({ started: true, run_id: 1 });
    if (url.includes('/link-runs/options')) return json(routes.workspaceOptions ?? workspaceOptions());
    if (url.includes('/link-runs/search')) return json({ items: routes.searchItems ?? [] });
    if (method === 'POST' && url.includes('/link-runs/preview')) return json({ count: 3, sample: [] });
    if (method === 'POST' && url.includes('/link-runs/estimate')) {
      return json({ pairing: 'code_docs', task_type: 'entity_links', targeted: true, is_bootstrap: false, a_count: 3, b_count: 6, reviews_max: 3, embedding_calls_max: 3, has_active_run: false });
    }
    if (method === 'POST' && url.endsWith('/link-runs')) return json({ run_id: 1, pairing: 'code_docs' });
    if (method === 'POST') return json(routes.postOk === false ? { detail: routes.postError ?? 'Serverfehler' } : {}, routes.postOk !== false);
    if (url.includes('/link-recommendations/estimate')) return json(routes.entityEstimate ?? { entities_to_scan: 12, estimated_llm_reviews_max: 12, estimated_embedding_calls_max: 12 });
    if (url.includes('/knowledge-links/estimate')) return json(routes.knowledgeEstimate ?? { chunk_count: 4, estimated_llm_reviews_max: 20 });

    if (url.includes('/sections')) return json(routes.sections ?? { sections: [] });
    if (url.includes('/doc-chunks/search')) return json(routes.docSearch ?? []);
    if (url.includes('/knowledge-sources')) return json(routes.projectSources ?? [{ id: 7, name: 'Code' }, { id: 9, name: 'Handbuch' }]);
    if (url.includes('/entities')) return json(routes.entities ?? []);
    if (url.includes('/link-recommendations')) {
      return json({
        links: routes.entityLinks ?? [],
        counts: routes.entityCounts ?? { pending: (routes.entityLinks ?? []).length, approved: 0, rejected: 0 },
      });
    }
    if (url.includes('/knowledge-links/counts')) {
      return json(routes.knowledgeCounts ?? {
        pending: (routes.knowledgeLinks ?? []).length, approved: 0, rejected: 0,
      });
    }
    if (url.includes('/knowledge-links')) return json(routes.knowledgeLinks ?? []);
    return json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function renderView(props: Partial<React.ComponentProps<typeof LinkManagerView>> = {}) {
  const showToast = vi.fn();
  const view = render(
    <LanguageProvider>
      <LinkManagerView selectedProject={PROJECT} theme="dark" showToast={showToast} {...(props)} />
    </LanguageProvider>
  );
  return { ...view, showToast };
}

/** Öffnet die Arbeitsfläche und wechselt auf eine Karte (Menge A, Menge B oder Lauf). */
async function openWorkspaceStep(name: RegExp) {
  if (!screen.queryByTestId('link-run-workspace')) fireEvent.click(screen.getByRole('button', { name: 'Analyse starten' }));
  fireEvent.click(await screen.findByRole('tab', { name }));
}

/** Die URLs aller Aufrufe, die zu Methode und Fragment passen. */
function calls(fetchMock: ReturnType<typeof stubFetch>, fragment: string, method = 'GET'): string[] {
  return fetchMock.mock.calls
    .filter(([url, init]) => String(url).includes(fragment) && ((init?.method || 'GET').toUpperCase() === method))
    .map(([url]) => String(url));
}

function bodyOf(fetchMock: ReturnType<typeof stubFetch>, fragment: string, method: string): Record<string, unknown> {
  const call = [...fetchMock.mock.calls].reverse()
    .find(([url, init]) => String(url).includes(fragment) && (init?.method || '').toUpperCase() === method);
  return JSON.parse(String((call![1] as RequestInit).body));
}

describe('LinkManagerView', () => {
  beforeEach(() => {
    localStorage.clear();
    vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(600);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  describe('Fundstelle der Dokumentstelle', () => {
    it('zeigt Abschnitt, Seite und Zeilen an der Dokumentseite eines Code-Links', async () => {
      stubFetch({
        entityLinks: [entityLink({
          doc_title: 'Autorisierung.md',
          doc_location: { section: 'Autorisierung > Online-Entscheidung', page: null, start_line: 11, end_line: 15 },
        })],
        entityCounts: { pending: 1, approved: 0, rejected: 0 },
      });

      renderView();

      const location = await screen.findByTestId('link-doc-location');
      expect(location.textContent).toBe('Autorisierung › Online-Entscheidung · Zeilen 11–15');
    });

    it('zeigt bei PDFs die Seite und bei Wissens-Links die Fundstelle der jeweiligen Seite', async () => {
      stubFetch({
        knowledgeLinks: [knowledgeLink({
          source_a: { type: 'document', title: 'Handbuch.pdf', url: null, source_type: 'Local', doc_source_id: 21,
            doc_location: { section: null, page: 2, start_line: 5, end_line: 9 } },
        })],
        knowledgeCounts: { pending: 1, approved: 0, rejected: 0 },
      });

      renderView();

      const location = await screen.findByTestId('link-doc-location');
      expect(location.textContent).toBe('Seite 2 · Zeilen 5–9');
    });

    it('zeigt nichts, wenn keine Fundstelle bekannt ist (z. B. Confluence-Seiten, manuelle Links)', async () => {
      stubFetch({ entityLinks: [entityLink()], entityCounts: { pending: 1, approved: 0, rejected: 0 } });

      renderView();

      await screen.findByText('Zahlungslauf-Handbuch');
      expect(screen.queryByTestId('link-doc-location')).toBeNull();
    });
  });

  describe('Filterleiste', () => {
    it('zählt Code- und Wissens-Links in den Tabs zusammen', async () => {
      stubFetch({
        entityLinks: [entityLink()],
        entityCounts: { pending: 1, approved: 4, rejected: 2 },
        knowledgeLinks: [knowledgeLink()],
        knowledgeCounts: { pending: 1, approved: 1, rejected: 1 },
      });

      renderView();

      // Beide Zählerquellen (Entity-Liste und /knowledge-links/counts) werden
      // je Tab aufaddiert.
      const pendingTab = await screen.findByRole('button', { name: /^Offen/ });
      await waitFor(() => expect(within(pendingTab).getByText('2')).toBeTruthy());
      expect(within(screen.getByRole('button', { name: /^Bestätigt/ })).getByText('5')).toBeTruthy();
      expect(within(screen.getByRole('button', { name: /^Abgelehnt/ })).getByText('3')).toBeTruthy();
    });

    it('lädt beim Tabwechsel mit dem neuen Status nach', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByRole('button', { name: /^Bestätigt/ }));

      await waitFor(() => expect(calls(fetchMock, '/link-recommendations').some(u => u.includes('status=approved'))).toBe(true));
      expect(calls(fetchMock, '/knowledge-links').some(u => u.includes('status=approved'))).toBe(true);
    });

    it('bietet den Score-Filter nur im Offen-Tab an und schickt ihn als min_score mit', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.change(screen.getByDisplayValue('Alle %'), { target: { value: '80' } });
      await waitFor(() => expect(calls(fetchMock, '/link-recommendations').some(u => u.includes('min_score=0.8'))).toBe(true));

      fireEvent.click(screen.getByRole('button', { name: /^Abgelehnt/ }));
      await waitFor(() => expect(screen.queryByDisplayValue('Alle %')).toBeNull());
    });

    it('sucht über beide Seiten und die Bildunterschrift einer Karte', async () => {
      stubFetch({
        entityLinks: [entityLink()],
        knowledgeLinks: [knowledgeLink()],
      });

      renderView();
      await screen.findByText('ZAHLUNG');
      const searchBox = screen.getByPlaceholderText('Suchen…');

      // linke Seite
      fireEvent.change(searchBox, { target: { value: 'zahlung' } });
      await waitFor(() => expect(screen.queryByText('Fachkonzept')).toBeNull());
      expect(screen.getByText('ZAHLUNG')).toBeTruthy();

      // rechte Seite
      fireEvent.change(searchBox, { target: { value: 'betriebshandbuch' } });
      await waitFor(() => expect(screen.queryByText('ZAHLUNG')).toBeNull());
      expect(screen.getByText('Fachkonzept')).toBeTruthy();

      // Bildunterschrift (Dateipfad der Entity)
      fireEvent.change(searchBox, { target: { value: 'ZAHLUNG.cbl' } });
      await waitFor(() => expect(screen.getByText('ZAHLUNG')).toBeTruthy());
      expect(screen.queryByText('Fachkonzept')).toBeNull();
    });

    it('filtert nach Verknüpfungsart', async () => {
      stubFetch({ entityLinks: [entityLink()], knowledgeLinks: [knowledgeLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByRole('button', { name: 'Doc ↔ Doc' }));
      await waitFor(() => expect(screen.queryByText('ZAHLUNG')).toBeNull());
      expect(screen.getByText('Fachkonzept')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: 'Code ↔ Doc' }));
      await waitFor(() => expect(screen.queryByText('Fachkonzept')).toBeNull());
      expect(screen.getByText('ZAHLUNG')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: 'Alle' }));
      await waitFor(() => expect(screen.getByText('Fachkonzept')).toBeTruthy());
      expect(screen.getByText('ZAHLUNG')).toBeTruthy();
    });

    it('sortiert die Karten absteigend nach Wahrscheinlichkeit', async () => {
      stubFetch({
        entityLinks: [entityLink({ id: 1, score: 0.4 }), entityLink({ id: 2, score: 0.9, entity: { id: 12, name: 'BUCHUNG', type: 'program', file_path: 'src/BUCHUNG.cbl', start_line: 1 } })],
      });

      renderView();
      await screen.findByText('BUCHUNG');

      const labels = screen.getAllByText(/^(BUCHUNG|ZAHLUNG)$/).map(node => node.textContent);
      expect(labels).toEqual(['BUCHUNG', 'ZAHLUNG']);
    });

    it('merkt sich die Mindest-Wahrscheinlichkeit im Browser und klemmt sie auf 0..100', async () => {
      stubFetch();

      const { unmount } = renderView();
      await openWorkspaceStep(/^Lauf/);
      const input = await screen.findByLabelText('Mindest-Wahrscheinlichkeit');
      expect((input as HTMLInputElement).value).toBe('35');

      fireEvent.change(input, { target: { value: '250' } });
      expect((input as HTMLInputElement).value).toBe('100');
      expect(localStorage.getItem('codena-link-min-confidence')).toBe('100');

      fireEvent.change(input, { target: { value: '60' } });
      unmount();

      renderView();
      await openWorkspaceStep(/^Lauf/);
      expect(((await screen.findByLabelText('Mindest-Wahrscheinlichkeit')) as HTMLInputElement).value).toBe('60');
    });

    it('startet einen Lauf mit Einstellungen und nur gesetzten, begrenzten erweiterten Optionen', async () => {
      const fetchMock = stubFetch();

      renderView();
      await openWorkspaceStep(/^Lauf/);
      fireEvent.change(await screen.findByLabelText('Mindest-Wahrscheinlichkeit'), { target: { value: '70' } });
      fireEvent.click(screen.getByRole('button', { name: 'Erweitert' }));
      fireEvent.change(screen.getByLabelText('Parallele Bewertungen'), { target: { value: '99' } });
      fireEvent.change(screen.getByLabelText('Mindest-Score vor der Bewertung (leer: Code 0,9 · Dokumente 0,68)'), { target: { value: '0.8' } });
      fireEvent.click(screen.getByLabelText('Jeden Abschnitt einzeln bewerten (statt einer Seite)'));
      const start = await screen.findByRole('button', { name: 'Lauf starten' });
      await waitFor(() => expect(screen.getByTestId('link-run-estimate').textContent).toContain('Prüft 3'));

      fireEvent.click(start);

      await waitFor(() => expect(calls(fetchMock, '/link-runs', 'POST').some(u => u.endsWith('/link-runs'))).toBe(true));
      const body = bodyOf(fetchMock, '/link-runs', 'POST');
      expect(body.pairing).toBe('code_docs');
      expect(body.min_confidence).toBe(70);
      expect(body.a).toEqual({ kind: 'code', mode: 'all', facets: {}, items: [] });
      expect(body.params).toEqual({ review_concurrency: 8, merge_threshold: 0.8, dedupe_by_chunk: true });
      expect(await screen.findByText(/Suche gestartet/)).toBeTruthy();
      await waitFor(() => expect(screen.queryByTestId('link-run-workspace')).toBeNull());
    });

    it('baut eine eigene Menge aus Typen und gesuchten Objekten und startet erst, wenn beide Mengen etwas enthalten', async () => {
      const fetchMock = stubFetch({
        searchItems: [{ kind: 'entity', id: 41, label: 'PAYCALC-MAIN', detail: 'PAYCALC.cbl:12', entity_type: 'section', group: 'cobol' }],
      });

      renderView();
      fireEvent.click(screen.getByRole('button', { name: 'Analyse starten' }));
      const setA = await screen.findByTestId('link-set-a');
      fireEvent.click(within(setA).getByRole('radio', { name: /Eigene Auswahl/ }));
      fireEvent.click(within(setA).getByRole('checkbox', { name: /Programm/ }));
      fireEvent.change(within(setA).getByRole('searchbox'), { target: { value: 'PAY' } });
      fireEvent.click(await within(setA).findByRole('button', { name: 'Hinzufügen: PAYCALC-MAIN' }));
      expect(within(within(setA).getByTestId('link-set-items-a')).getByText('PAYCALC-MAIN')).toBeTruthy();

      // Eine eigene Auswahl darf leer beginnen; gestartet wird sie erst mit Inhalt.
      await openWorkspaceStep(/^Menge B/);
      const setB = await screen.findByTestId('link-set-b');
      fireEvent.click(within(setB).getByRole('radio', { name: /Eigene Auswahl/ }));
      expect(screen.getByRole('tab', { name: /^Menge B/ }).textContent).toContain('Noch leer');
      expect(screen.getByTestId('link-run-estimate').textContent).toContain('Menge B ist leer');
      expect((screen.getByRole('button', { name: 'Lauf starten' }) as HTMLButtonElement).disabled).toBe(true);
      fireEvent.click(within(setB).getByRole('checkbox', { name: /Jira PROJ/ }));

      fireEvent.click(screen.getByRole('button', { name: 'Lauf starten' }));

      await waitFor(() => expect(calls(fetchMock, '/link-runs', 'POST').some(u => u.endsWith('/link-runs'))).toBe(true));
      const body = bodyOf(fetchMock, '/link-runs', 'POST') as { a: Record<string, unknown>; b: Record<string, unknown> };
      expect(body.a).toEqual({
        kind: 'code', mode: 'custom', facets: { entity_type: ['program'] },
        items: [{ kind: 'entity', id: 41, label: 'PAYCALC-MAIN', detail: 'Section · PAYCALC.cbl:12' }],
      });
      expect(body.b).toEqual({ kind: 'docs', mode: 'custom', facets: { source: ['11'] }, items: [] });
      const search = new URL(calls(fetchMock, '/link-runs/search')[0], 'http://x');
      expect(Object.fromEntries(search.searchParams)).toMatchObject({ kind: 'code', q: 'PAY' });
    });

    it('zeigt auch eine einzelne Wissensquelle zum Anhaken, nicht nur die Suche', async () => {
      const options = workspaceOptions();
      options.kinds.docs = { total: 1154, facets: [{ name: 'source', groups: [
        { key: 'Git', count: 1154, values: [{ value: '7', label: 'aws-mainframe-modernization-carddemo', count: 1154 }] },
      ] }] };
      const fetchMock = stubFetch({ workspaceOptions: options });

      renderView();
      await openWorkspaceStep(/^Menge B/);
      const setB = await screen.findByTestId('link-set-b');
      fireEvent.click(within(setB).getByRole('radio', { name: /Eigene Auswahl/ }));
      expect(within(setB).getByText('Wissensquelle')).toBeTruthy();
      fireEvent.click(within(setB).getByRole('checkbox', { name: /aws-mainframe-modernization-carddemo/ }));
      fireEvent.click(screen.getByRole('button', { name: 'Lauf starten' }));

      await waitFor(() => expect(calls(fetchMock, '/link-runs', 'POST').some(u => u.endsWith('/link-runs'))).toBe(true));
      expect(bodyOf(fetchMock, '/link-runs', 'POST').b).toEqual({ kind: 'docs', mode: 'custom', facets: { source: ['7'] }, items: [] });
    });

    it('schlägt die Auswahl des letzten Laufs vor und kann auf Dokument↔Dokument wechseln', async () => {
      const fetchMock = stubFetch({
        workspaceOptions: workspaceOptions({
          code_docs: {
            pairing: 'code_docs',
            a: { kind: 'code', mode: 'custom', facets: { entity_type: ['section'] }, items: [] },
            b: { kind: 'docs', mode: 'all', facets: {}, items: [] },
          },
          docs_docs: null,
        }),
      });

      renderView({ currentUser: { is_admin: true } });
      fireEvent.click(screen.getByRole('button', { name: 'Analyse starten' }));
      const setA = await screen.findByTestId('link-set-a');
      expect((within(setA).getByRole('checkbox', { name: /Section/ }) as HTMLInputElement).checked).toBe(true);

      fireEvent.click(screen.getByRole('radio', { name: 'Dokumentation ↔ Dokumentation' }));
      expect(screen.getByRole('tab', { name: /^Menge A · Dokumentation/ })).toBeTruthy();
      await openWorkspaceStep(/^Lauf/);
      expect(screen.getByTestId('link-run-settings')).toBeTruthy();
      expect(screen.queryByTestId('link-run-options')).toBeNull();
      fireEvent.click(await screen.findByRole('button', { name: 'Lauf starten' }));

      await waitFor(() => expect(calls(fetchMock, '/link-runs', 'POST').some(u => u.endsWith('/link-runs'))).toBe(true));
      expect(bodyOf(fetchMock, '/link-runs', 'POST').pairing).toBe('docs_docs');
    });

    it('zeigt den Topics-Bereich nur Admins', async () => {
      stubFetch();

      const { unmount } = renderView({ currentUser: { is_admin: false } });
      await screen.findByRole('button', { name: /^Offen/ });
      expect(screen.queryByRole('button', { name: 'Topics' })).toBeNull();
      unmount();

      renderView({ currentUser: { is_admin: true } });
      fireEvent.click(await screen.findByRole('button', { name: 'Topics' }));
      expect(screen.getByTestId('topics-panel')).toBeTruthy();
    });

    it('meldet eine leere Liste je Tab passend', async () => {
      stubFetch();

      renderView();

      expect(await screen.findByText('Keine offenen Verknüpfungen')).toBeTruthy();
      // Der Hinweis auf die automatische Suche gehört nur zum Offen-Tab.
      expect(screen.getByText(/^Klicke/)).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: /^Abgelehnt/ }));

      expect(await screen.findByText('Keine abgelehnten Verknüpfungen')).toBeTruthy();
    });
  });

  describe('große Listen', () => {
    it('rendert nur den sichtbaren Ausschnitt statt aller Karten', async () => {
      const many = Array.from({ length: 400 }, (_, i) => knowledgeLink({
        id: 1000 + i,
        source_a: { type: 'document', title: `Quelle ${i}`, url: null, source_type: 'Confluence' },
        source_b: { type: 'document', title: `Ziel ${i}`, url: null, source_type: 'Confluence' },
      }));
      stubFetch({ knowledgeLinks: many, knowledgeCounts: { pending: many.length, approved: 0, rejected: 0 } });

      renderView();

      // Die erste Karte ist da, der Zähler kennt alle 400 -- im DOM hängt aber
      // nur das gefensterte Stück (600px hoher Container, siehe offsetHeight-Spy).
      await screen.findByText('Quelle 0');
      const pendingTab = screen.getByRole('button', { name: /^Offen/ });
      expect(within(pendingTab).getByText('400')).toBeTruthy();
      const rendered = screen.getAllByText(/^Quelle \d+$/).length;
      expect(rendered).toBeGreaterThan(0);
      expect(rendered).toBeLessThan(50);
      expect(screen.queryByText('Quelle 399')).toBeNull();
    });

    it('holt die Tab-Zähler über /knowledge-links/counts statt über die vollen Statuslisten', async () => {
      const fetchMock = stubFetch({ knowledgeLinks: [knowledgeLink()] });

      renderView();
      await screen.findByText('Fachkonzept');

      expect(calls(fetchMock, '/knowledge-links/counts')).toHaveLength(1);
      // Genau eine Listenabfrage: die für den offenen Tab.
      const listCalls = calls(fetchMock, '/knowledge-links').filter(u => !u.includes('/counts'));
      expect(listCalls).toHaveLength(1);
      expect(listCalls[0]).toContain('status=pending');
    });
  });

  describe('Alle-100%-Bestätigen', () => {
    const perfect = entityLink({ id: 1, score: 1 });
    const almost = entityLink({ id: 2, score: 0.9, entity: { id: 12, name: 'BUCHUNG', type: 'program', file_path: 'src/BUCHUNG.cbl', start_line: 1 } });

    it('bleibt verborgen, solange kein Treffer bei 100 % liegt', async () => {
      stubFetch({ entityLinks: [almost] });

      renderView();
      await screen.findByText('BUCHUNG');

      expect(screen.queryByRole('button', { name: /Alle 100 % bestätigen/ })).toBeNull();
    });

    it('zählt nur die perfekten Treffer, nicht alle Karten', async () => {
      stubFetch({ entityLinks: [perfect, almost] });

      renderView();
      await screen.findByText('BUCHUNG');

      const button = await screen.findByRole('button', { name: /Alle 100 % bestätigen/ });
      expect(within(button).getByText('1')).toBeTruthy();
    });

    it('verschwindet außerhalb des Offen-Tabs', async () => {
      stubFetch({ entityLinks: [perfect] });

      renderView();
      await screen.findByRole('button', { name: /Alle 100 % bestätigen/ });

      fireEvent.click(screen.getByRole('button', { name: /^Bestätigt/ }));

      await waitFor(() => expect(screen.queryByRole('button', { name: /Alle 100 % bestätigen/ })).toBeNull());
    });

    it('bestätigt alle perfekten Treffer auf einmal und entfernt sie aus der Liste', async () => {
      const fetchMock = stubFetch({ entityLinks: [perfect, almost] });

      const { showToast } = renderView();
      fireEvent.click(await screen.findByRole('button', { name: /Alle 100 % bestätigen/ }));

      await waitFor(() => expect(screen.queryByText('ZAHLUNG')).toBeNull());
      expect(screen.getByText('BUCHUNG')).toBeTruthy();
      expect(calls(fetchMock, '/entity-doc-links/1', 'PATCH')).toHaveLength(1);
      expect(showToast).toHaveBeenCalledWith(expect.stringContaining('1'), 'success');
    });

    it('meldet, wenn ein Teil der Sammelbestätigung scheitert', async () => {
      stubFetch({ entityLinks: [perfect], patchOk: false });

      const { showToast } = renderView();
      fireEvent.click(await screen.findByRole('button', { name: /Alle 100 % bestätigen/ }));

      await waitFor(() => expect(showToast).toHaveBeenCalledWith(expect.stringContaining('nicht bestätigt'), 'error'));
      // Die Karte bleibt stehen, weil der Server sie nicht übernommen hat.
      expect(screen.getByText('ZAHLUNG')).toBeTruthy();
    });
  });

  describe('manueller Picker', () => {
    const entities = [
      { id: 'ent_11', name: 'ZAHLUNG', type: 'program', file_path: 'src/ZAHLUNG.cbl' },
      { id: 'ent_12', name: 'BUCHUNG', type: 'program', file_path: 'src/BUCHUNG.cbl' },
      { id: 'ref_99', name: 'NUR-REFERENZ', type: 'reference', file_path: 'src/EXTERN.cbl' },
    ];
    const docs = [{ title: 'Zahlungslauf-Handbuch', url: 'https://wiki/zahlung', source_type: 'Confluence' }];

    it('ist ohne Projekt gesperrt', async () => {
      stubFetch();

      renderView({ selectedProject: null });

      const button = (await screen.findByRole('button', { name: 'Manuell' })).closest('button') as HTMLButtonElement;
      expect(button.disabled).toBe(true);
      expect(button.title).toBe('Kein Projekt ausgewählt');
    });

    it('fragt zuerst nach der Art der Verknüpfung', async () => {
      stubFetch();

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));

      expect(screen.getByText('Was möchtest du verknüpfen?')).toBeTruthy();
      expect(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ })).toBeTruthy();
      expect(screen.getByRole('button', { name: /Dokument ↔ Dokument/ })).toBeTruthy();
    });

    it('blendet Referenz-Entities aus und sucht über Name und Pfad', async () => {
      stubFetch({ entities });

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));

      const entityBox = await screen.findByPlaceholderText('Entity suchen…');
      fireEvent.change(entityBox, { target: { value: 'ung' } });

      await waitFor(() => expect(screen.getAllByText(/^(ZAHLUNG|BUCHUNG)$/).length).toBeGreaterThan(0));
      expect(screen.queryByText('NUR-REFERENZ')).toBeNull();

      fireEvent.change(entityBox, { target: { value: 'BUCHUNG.cbl' } });
      await waitFor(() => expect(screen.getByText('BUCHUNG')).toBeTruthy());
    });

    it('legt eine Code-Dokument-Verknüpfung an und wechselt danach in den Bestätigt-Tab', async () => {
      const fetchMock = stubFetch({ entities, docSearch: docs });

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));

      fireEvent.change(await screen.findByPlaceholderText('Entity suchen…'), { target: { value: 'ZAHLUNG' } });
      fireEvent.click(await screen.findByText('ZAHLUNG'));

      const save = (screen.getByText('Verknüpfung speichern').closest('button')) as HTMLButtonElement;
      expect(save.disabled).toBe(true);

      fireEvent.change(screen.getByPlaceholderText('Seitentitel suchen…'), { target: { value: 'Zahlung' } });
      fireEvent.click(await screen.findByText('Zahlungslauf-Handbuch'));
      fireEvent.change(screen.getByPlaceholderText('Wie hängen die beiden inhaltlich zusammen?'), { target: { value: 'Beschreibt den Lauf' } });

      expect(save.disabled).toBe(false);
      fireEvent.click(save);

      await waitFor(() => expect(calls(fetchMock, '/link-recommendations', 'POST')).toHaveLength(1));
      const body = bodyOf(fetchMock, '/link-recommendations', 'POST');
      // "ent_11" wird auf die numerische DB-ID zurückgeführt.
      expect(body.entity_id).toBe(11);
      expect(body.doc_title).toBe('Zahlungslauf-Handbuch');
      expect(body.context).toBe('Beschreibt den Lauf');

      await waitFor(() => expect(screen.queryByText('Verknüpfung speichern')).toBeNull());
      await waitFor(() => expect(calls(fetchMock, '/link-recommendations').some(u => u.includes('status=approved'))).toBe(true));
    });

    it('verknüpft eine Zeile im Code mit einer Zeile in einem Abschnitt und öffnet beide Seiten', async () => {
      const fetchMock = stubFetch({
        entities: [{ id: 'ent_11', name: 'ZAHLUNG-PRUEFEN', type: 'paragraph', file_path: 'src/ZAHLUNG.cbl', start_line: 120, end_line: 180, source_id: 7 }],
        docSearch: [{ title: 'Zahlungslauf-Handbuch', url: null, source_type: 'Local', source_id: 9, chunk_id: 31, path: 'handbuch/zahlung.md' }],
        sections: { sections: [
          { chunk_id: 31, location: { section: 'Einleitung', page: null, start_line: 1, end_line: 10 }, preview: 'Zweck' },
          { chunk_id: 32, location: { section: 'Prüfung', page: null, start_line: 11, end_line: 40 }, preview: 'Die Prüfung' },
        ] },
      });
      const onOpenCode = vi.fn();
      const onOpenDoc = vi.fn();
      renderView({ onOpenCode, onOpenDoc });
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));

      fireEvent.change(await screen.findByPlaceholderText('Entity suchen…'), { target: { value: 'ZAHLUNG' } });
      // Pfad und Zeilen stehen in der Trefferzeile selbst, nicht nur im Tooltip.
      const result = await screen.findByTestId('manual-entity-result');
      expect(result.textContent).toContain('src/ZAHLUNG.cbl:120–180');
      expect(result.getAttribute('title')).toBe('paragraph · ZAHLUNG-PRUEFEN · src/ZAHLUNG.cbl:120–180');
      fireEvent.click(result);

      fireEvent.change(screen.getByLabelText('Zeile (optional, 120–180)'), { target: { value: '200' } });
      const save = (screen.getByText('Verknüpfung speichern').closest('button')) as HTMLButtonElement;
      fireEvent.change(screen.getByPlaceholderText('Seitentitel suchen…'), { target: { value: 'Zahlung' } });
      fireEvent.click(await screen.findByTestId('manual-doc-result'));
      expect(save.disabled).toBe(true);
      expect(screen.getByText('Die Zeile muss zwischen 120 und 180 liegen.')).toBeTruthy();
      fireEvent.change(screen.getByLabelText('Zeile (optional, 120–180)'), { target: { value: '150' } });

      const section = await screen.findByLabelText('Stelle im Dokument');
      fireEvent.change(section, { target: { value: '32' } });
      fireEvent.change(screen.getByLabelText('Zeile (optional, 11–40)'), { target: { value: '25' } });

      fireEvent.click(within(screen.getByTestId('manual-picked-entity')).getByRole('button', { name: 'Code-Seite öffnen' }));
      expect(onOpenCode).toHaveBeenCalledWith('src/ZAHLUNG.cbl', 150, 7);
      fireEvent.click(within(screen.getByTestId('manual-picked-doc')).getByRole('button', { name: 'Doku-Seite öffnen' }));
      expect(onOpenDoc).toHaveBeenCalledWith('Zahlungslauf-Handbuch', 9, expect.objectContaining({ section: 'Prüfung', startLine: 25, endLine: 25 }));

      expect(save.disabled).toBe(false);
      fireEvent.click(save);
      await waitFor(() => expect(calls(fetchMock, '/link-recommendations', 'POST')).toHaveLength(1));
      expect(calls(fetchMock, '/doc-chunks/31/sections')).toHaveLength(1);
      const body = bodyOf(fetchMock, '/link-recommendations', 'POST');
      expect(body).toMatchObject({ entity_id: 11, chunk_id: 32, entity_line: 150, doc_line: 25 });
    });

    it('legt eine Dokument-Dokument-Verknüpfung sofort als bestätigt an', async () => {
      const fetchMock = stubFetch({
        docSearch: [{ title: 'Fachkonzept', url: null, source_type: 'Confluence' }],
      });

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Dokument ↔ Dokument/ }));

      // Beide Picker sehen identisch aus (gleicher Platzhalter, gleicher Treffer),
      // deshalb wird je Picker über seine Beschriftung eingegrenzt.
      const pickerA = screen.getByText('1 · Erstes Dokument').parentElement!;
      const pickerB = screen.getByText('2 · Zweites Dokument').parentElement!;

      fireEvent.change(within(pickerA).getByPlaceholderText('Seitentitel suchen…'), { target: { value: 'Fach' } });
      fireEvent.click(await within(pickerA).findByRole('button', { name: /Fachkonzept/ }));
      fireEvent.change(within(pickerB).getByPlaceholderText('Seitentitel suchen…'), { target: { value: 'Fach' } });
      fireEvent.click(await within(pickerB).findByRole('button', { name: /Fachkonzept/ }));
      fireEvent.change(screen.getByLabelText('Richtung von Dokument 1 zu Dokument 2'), { target: { value: 'directed' } });

      fireEvent.click(screen.getByText('Verknüpfung speichern'));

      await waitFor(() => expect(calls(fetchMock, '/knowledge-links', 'POST')).toHaveLength(1));
      const body = bodyOf(fetchMock, '/knowledge-links', 'POST');
      expect(body.link_type).toBe('manual');
      expect(body.direction).toBe('directed');
      expect(body.status).toBe('approved');
      expect(body.source_a_title).toBe('Fachkonzept');
      expect(body.source_b_title).toBe('Fachkonzept');
    });

    it('zeigt die Fehlermeldung des Servers und lässt das Formular offen', async () => {
      stubFetch({ entities, docSearch: docs, postOk: false, postError: 'Verknüpfung existiert bereits' });

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));
      fireEvent.change(await screen.findByPlaceholderText('Entity suchen…'), { target: { value: 'ZAHLUNG' } });
      fireEvent.click(await screen.findByText('ZAHLUNG'));
      fireEvent.change(screen.getByPlaceholderText('Seitentitel suchen…'), { target: { value: 'Zahlung' } });
      fireEvent.click(await screen.findByText('Zahlungslauf-Handbuch'));

      fireEvent.click(screen.getByText('Verknüpfung speichern'));

      expect(await screen.findByText('Verknüpfung existiert bereits')).toBeTruthy();
      expect(screen.getByText('Verknüpfung speichern')).toBeTruthy();
    });

    it('geht über den Zurück-Pfeil eine Stufe zurück, ohne die Auswahl zu verlieren', async () => {
      stubFetch({ entities });

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));
      fireEvent.change(await screen.findByPlaceholderText('Entity suchen…'), { target: { value: 'ZAHLUNG' } });
      fireEvent.click(await screen.findByText('ZAHLUNG'));

      fireEvent.click(screen.getByText('Manuelle Verknüpfung').querySelector('button')!);
      expect(screen.getByText('Was möchtest du verknüpfen?')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));
      expect(screen.getByText('src/ZAHLUNG.cbl')).toBeTruthy();
    });

    it('räumt das Formular erst beim Schließen über das Kreuz auf, nicht beim bloßen Zuklappen', async () => {
      stubFetch({ entities });

      renderView();
      fireEvent.click(await screen.findByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: /Code-Element ↔ Dokument/ }));
      fireEvent.change(await screen.findByPlaceholderText('Entity suchen…'), { target: { value: 'ZAHLUNG' } });
      fireEvent.click(await screen.findByText('ZAHLUNG'));

      // Der "Manuell"-Knopf klappt nur auf und zu -- die Auswahl überlebt das.
      fireEvent.click(screen.getByRole('button', { name: 'Manuell' }));
      fireEvent.click(screen.getByRole('button', { name: 'Manuell' }));
      expect(screen.getByText('src/ZAHLUNG.cbl')).toBeTruthy();

      // Das Kreuz dagegen setzt alles zurück, inklusive der Artauswahl.
      const header = screen.getByText('Manuelle Verknüpfung').closest('div')!;
      fireEvent.click(header.querySelector(':scope > button')!);
      fireEvent.click(screen.getByRole('button', { name: 'Manuell' }));
      expect(screen.getByText('Was möchtest du verknüpfen?')).toBeTruthy();
      expect(screen.queryByText('src/ZAHLUNG.cbl')).toBeNull();
    });
  });

  describe('Analyse-Dialog und Beziehungsarten', () => {
    it('öffnet die Arbeitsfläche ohne Lauf und gibt den Fokus beim Abbrechen zurück', async () => {
      const fetchMock = stubFetch();
      renderView();
      expect(screen.queryByLabelText('Mindest-Wahrscheinlichkeit')).toBeNull();
      const trigger = screen.getByRole('button', { name: 'Analyse starten' });
      fireEvent.click(trigger);
      expect(await screen.findByRole('dialog', { name: 'Analyse einrichten' })).toBeTruthy();
      fireEvent.click(await screen.findByRole('tab', { name: /^Lauf/ }));
      fireEvent.change(await screen.findByLabelText('Mindest-Wahrscheinlichkeit'), { target: { value: '65' } });
      expect(calls(fetchMock, '/link-runs', 'POST').filter(u => u.endsWith('/link-runs'))).toHaveLength(0);
      fireEvent.click(screen.getByRole('button', { name: 'Abbrechen' }));
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
      expect(document.activeElement).toBe(trigger);
      fireEvent.click(trigger);
      expect(((await screen.findByLabelText('Mindest-Wahrscheinlichkeit')) as HTMLInputElement).value).toBe('65');
    });

    it('filtert Code-Code, gemischte Links in beiden Richtungen und reine Dokumente unabhängig vom API-Ursprung', async () => {
      stubFetch({ entityLinks: [entityLink()], knowledgeLinks: [
        knowledgeLink({ id: 51, source_a: { type: 'entity', title: 'ServiceA' }, source_b: { type: 'entity', title: 'ServiceB' } }),
        knowledgeLink({ id: 52, source_a: { type: 'document', title: 'REST guide' }, source_b: { type: 'entity', title: 'Endpoint' } }),
        knowledgeLink(),
      ] });
      renderView();
      await screen.findByText('ServiceA');
      fireEvent.change(screen.getByRole('combobox', { name: 'Beziehungsart' }), { target: { value: 'codeCode' } });
      expect(screen.getByText('ServiceA')).toBeTruthy();
      expect(screen.queryByText('REST guide')).toBeNull();
      expect(screen.queryByText('ZAHLUNG')).toBeNull();
      fireEvent.change(screen.getByRole('combobox', { name: 'Beziehungsart' }), { target: { value: 'codeDoc' } });
      expect(screen.getByText('REST guide')).toBeTruthy();
      expect(screen.getByText('ZAHLUNG')).toBeTruthy();
      expect(screen.queryByText('ServiceA')).toBeNull();
      fireEvent.change(screen.getByRole('combobox', { name: 'Beziehungsart' }), { target: { value: 'docDoc' } });
      expect(screen.getByText('Fachkonzept')).toBeTruthy();
      expect(screen.queryByText('REST guide')).toBeNull();
      expect(screen.queryByText('ZAHLUNG')).toBeNull();
    });
  });

  describe('Linkkarten-Interaktionen', () => {
    it('zeigt beide Seiten, die Wahrscheinlichkeit und den passenden Pfeil je Art', async () => {
      stubFetch({ entityLinks: [entityLink()], knowledgeLinks: [knowledgeLink()] });

      renderView();

      expect(await screen.findByText('ZAHLUNG')).toBeTruthy();
      expect(screen.getByText('Zahlungslauf-Handbuch')).toBeTruthy();
      expect(screen.getByText('80%')).toBeTruthy();
      // Code→Doc ist gerichtet, Doc↔Doc nicht.
      expect(screen.getByText('→')).toBeTruthy();
      expect(screen.getByText('↔')).toBeTruthy();
    });

    it('bestätigt eine Verknüpfung, entfernt die Karte und meldet es', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink()] });

      const { showToast } = renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByTitle('Bestätigen'));

      await waitFor(() => expect(screen.queryByText('ZAHLUNG')).toBeNull());
      expect(bodyOf(fetchMock, '/entity-doc-links/1', 'PATCH').status).toBe('approved');
      expect(showToast).toHaveBeenCalledWith(expect.stringContaining('Zahlungslauf-Handbuch'), 'success');
    });

    it('lässt die Karte stehen, wenn der Server die Änderung ablehnt', async () => {
      stubFetch({ entityLinks: [entityLink()], patchOk: false });

      const { showToast } = renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByTitle('Bestätigen'));

      await waitFor(() => expect(showToast).toHaveBeenCalledWith('Verknüpfung konnte nicht aktualisiert werden.', 'error'));
      expect(screen.getByText('ZAHLUNG')).toBeTruthy();
    });

    it('lehnt eine Verknüpfung ab', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByTitle('Ablehnen'));

      await waitFor(() => expect(bodyOf(fetchMock, '/entity-doc-links/1', 'PATCH').status).toBe('rejected'));
    });

    it('bietet je Tab die passenden Aktionen an', async () => {
      stubFetch({ entityLinks: [entityLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');
      expect(screen.getByTitle('Mit LLM prüfen')).toBeTruthy();
      expect(screen.queryByTitle('Entfernen')).toBeNull();

      fireEvent.click(screen.getByRole('button', { name: /^Bestätigt/ }));
      await waitFor(() => expect(screen.getByTitle('Entfernen')).toBeTruthy());
      expect(screen.queryByTitle('Bestätigen')).toBeNull();

      fireEvent.click(screen.getByRole('button', { name: /^Abgelehnt/ }));
      await waitFor(() => expect(screen.getByTitle('Doch bestätigen')).toBeTruthy());
      expect(screen.getByTitle('Löschen')).toBeTruthy();
    });

    it('löscht eine bestätigte Verknüpfung', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink({ status: 'approved' })] });

      renderView();
      await screen.findByText('ZAHLUNG');
      fireEvent.click(screen.getByRole('button', { name: /^Bestätigt/ }));

      fireEvent.click(await screen.findByTitle('Entfernen'));

      await waitFor(() => expect(calls(fetchMock, '/entity-doc-links/1', 'DELETE')).toHaveLength(1));
      expect(screen.queryByText('ZAHLUNG')).toBeNull();
    });

    it('lässt eine Verknüpfung vom LLM nachbewerten und übernimmt das Ergebnis', async () => {
      stubFetch({ entityLinks: [entityLink()], llmReview: { score: 0.95, context: 'Beschreibt denselben Lauf' } });

      const { showToast } = renderView();
      await screen.findByText('ZAHLUNG');
      expect(screen.getByText('80%')).toBeTruthy();

      fireEvent.click(screen.getByTitle('Mit LLM prüfen'));

      await waitFor(() => expect(screen.getByText('95%')).toBeTruthy());
      expect(screen.getByText('Beschreibt denselben Lauf')).toBeTruthy();
      expect(showToast).toHaveBeenCalledWith(expect.stringContaining('95'), 'success');
    });

    it('meldet eine gescheiterte LLM-Prüfung, ohne die Karte zu verändern', async () => {
      stubFetch({ entityLinks: [entityLink()], llmReviewOk: false, llmReview: { detail: 'Ollama deaktiviert' } });

      const { showToast } = renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByTitle('Mit LLM prüfen'));

      await waitFor(() => expect(showToast).toHaveBeenCalledWith('Ollama deaktiviert', 'error'));
      expect(screen.getByText('80%')).toBeTruthy();
    });

    it('speichert eine nachträglich getippte Beschreibung mit Enter', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByRole('button', { name: 'Begründung bearbeiten' }));
      const input = screen.getByPlaceholderText('Wie hängt das zusammen?');
      fireEvent.change(input, { target: { value: '  Gehört zum selben Lauf  ' } });
      fireEvent.keyDown(input, { key: 'Enter', ctrlKey: true });

      await waitFor(() => expect(bodyOf(fetchMock, '/entity-doc-links/1', 'PATCH').context).toBe('Gehört zum selben Lauf'));
      await waitFor(() => expect(screen.getByText('Gehört zum selben Lauf')).toBeTruthy());
    });

    it('verwirft die Bearbeitung mit Escape, ohne etwas zu senden', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink({ context: 'Alter Text' })] });

      renderView();
      await screen.findByText('Alter Text');

      fireEvent.click(screen.getByRole('button', { name: 'Begründung bearbeiten' }));
      const input = screen.getByPlaceholderText('Wie hängt das zusammen?');
      fireEvent.change(input, { target: { value: 'Neuer Text' } });
      fireEvent.keyDown(input, { key: 'Escape' });

      await waitFor(() => expect(screen.getByText('Alter Text')).toBeTruthy());
      expect(calls(fetchMock, '/entity-doc-links/1', 'PATCH')).toHaveLength(0);
    });

    it('schickt keinen Request, wenn die Beschreibung unverändert bleibt', async () => {
      const fetchMock = stubFetch({ entityLinks: [entityLink({ context: 'Alter Text' })] });

      renderView();
      await screen.findByText('Alter Text');

      fireEvent.click(screen.getByRole('button', { name: 'Begründung bearbeiten' }));
      fireEvent.keyDown(screen.getByPlaceholderText('Wie hängt das zusammen?'), { key: 'Enter', ctrlKey: true });

      await waitFor(() => expect(screen.getByText('Alter Text')).toBeTruthy());
      expect(calls(fetchMock, '/entity-doc-links/1', 'PATCH')).toHaveLength(0);
    });
  });

  describe('Navigation zur Code-/Doku-Seite (O-114)', () => {
    it('bietet ohne Navigations-Rückrufe keine Sprung-Knöpfe an', async () => {
      stubFetch({ entityLinks: [entityLink()] });

      renderView();
      await screen.findByText('ZAHLUNG');

      expect(screen.queryByTitle('Code-Seite öffnen')).toBeNull();
      expect(screen.queryByTitle('Doku-Seite öffnen')).toBeNull();
    });

    it('öffnet die Code-Seite eines Entity-Links über die echte Wissensquelle der Entity', async () => {
      stubFetch({ entityLinks: [entityLink()] });
      const onOpenCode = vi.fn();

      renderView({ onOpenCode, onOpenDoc: vi.fn() });
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByTitle('Code-Seite öffnen'));
      expect(onOpenCode).toHaveBeenCalledWith('src/ZAHLUNG.cbl', 12, 7);
    });

    it('öffnet die Doku-Seite eines Entity-Links über die Wissensquelle des Chunks', async () => {
      stubFetch({ entityLinks: [entityLink()] });
      const onOpenDoc = vi.fn();

      renderView({ onOpenCode: vi.fn(), onOpenDoc });
      await screen.findByText('ZAHLUNG');

      fireEvent.click(screen.getByTitle('Doku-Seite öffnen'));
      expect(onOpenDoc).toHaveBeenCalledWith('Zahlungslauf-Handbuch', 9, expect.objectContaining({ url: 'https://wiki/zahlung' }));
    });

    it('bietet keinen Doku-Sprung an, wenn der Link keinen Chunk-Bezug hat (manuell angelegt)', async () => {
      stubFetch({ entityLinks: [entityLink({ doc_source_id: null })] });

      renderView({ onOpenCode: vi.fn(), onOpenDoc: vi.fn() });
      await screen.findByText('ZAHLUNG');

      expect(screen.getByTitle('Code-Seite öffnen')).toBeTruthy();
      expect(screen.queryByTitle('Doku-Seite öffnen')).toBeNull();
    });

    it('öffnet für einen Doc↔Doc-Knowledge-Link beide Seiten über ihre jeweilige Wissensquelle', async () => {
      stubFetch({ knowledgeLinks: [knowledgeLink()] });
      const onOpenDoc = vi.fn();

      renderView({ onOpenCode: vi.fn(), onOpenDoc });
      await screen.findByText('Fachkonzept');

      const buttons = screen.getAllByTitle('Doku-Seite öffnen');
      expect(buttons).toHaveLength(2);
      fireEvent.click(buttons[0]);
      expect(onOpenDoc).toHaveBeenCalledWith('Fachkonzept', 21, expect.objectContaining({ url: null }));
      fireEvent.click(buttons[1]);
      expect(onOpenDoc).toHaveBeenCalledWith('Betriebshandbuch', 22, expect.objectContaining({ url: null }));
      // Doc↔Doc hat keine Code-Seite.
      expect(screen.queryByTitle('Code-Seite öffnen')).toBeNull();
    });

    it('öffnet die Code-Seite eines Knowledge-Links mit Entity-Bezug über deren Datei/Zeile', async () => {
      stubFetch({
        knowledgeLinks: [knowledgeLink({
          source_a: { type: 'entity', title: 'KONTO-PARA', url: null, source_type: 'Git', code_ref: { file_path: 'KONTO.cbl', line: 42, source_id: 3 } },
        })],
      });
      const onOpenCode = vi.fn();

      renderView({ onOpenCode, onOpenDoc: vi.fn() });
      await screen.findByText('KONTO-PARA');

      fireEvent.click(screen.getByTitle('Code-Seite öffnen'));
      expect(onOpenCode).toHaveBeenCalledWith('KONTO.cbl', 42, 3);
    });

    it('öffnet die Code-Seite einer Java-Entity mit Datei, Zeile und Wissensquelle', async () => {
      stubFetch({
        entityLinks: [entityLink({
          entity: {
            id: 101,
            name: 'PaymentService',
            type: 'class',
            file_path: 'src/main/java/com/acme/PaymentService.java',
            start_line: 8,
            source_id: 5,
          },
        })],
      });
      const onOpenCode = vi.fn();

      renderView({ onOpenCode, onOpenDoc: vi.fn() });
      await screen.findByText('PaymentService');

      fireEvent.click(screen.getByTitle('Code-Seite öffnen'));

      expect(onOpenCode).toHaveBeenCalledWith(
        'src/main/java/com/acme/PaymentService.java',
        8,
        5,
      );
    });
  });
});
