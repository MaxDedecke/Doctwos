import { axiosResponse } from '@/test/http';
/**
 * O-056: `Sidebar.tsx` hatte nach dem O-036-Umbau nur für die ausgelagerten
 * Unterkomponenten (`VirtualizedSessionList`, `LazySourceTree`,
 * `lazySourceTree`) Tests -- die in der Sidebar selbst verbliebene
 * Orchestrierung war ungetestet. Diese Datei deckt genau diese vier Bereiche
 * ab: Ordner-Akkordeon (`expandedFolderId` inkl. Nachladen/Cache der
 * Dateiliste), Filterung der gepinnten Quellen nach Projektkontext,
 * Sidebar-Resize und das Schließen der Sidebar bei einer Auswahl auf
 * Mobilbreite.
 *
 * Beide Listen der Sidebar rendern gefenstert (@tanstack/react-virtual) und
 * messen dafür `offsetHeight`, das jsdom mangels Layout immer als 0 meldet --
 * ohne den Spy unten hielte der Virtualizer den Container für 0px hoch und
 * würde keine einzige Zeile rendern (gleiches Vorgehen wie in
 * `sidebar/VirtualizedSessionList.test.tsx`).
 */
import { api } from '@/app/services/api';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Sidebar } from './Sidebar';
import { clearSourceTreeCache } from './sidebar/LazySourceTree';

vi.mock('@/app/services/api', () => ({
  api: {
    getSourceTree: vi.fn(),
    getSourceScanSummary: vi.fn(() => new Promise(() => undefined)),
    getChatSessionsPage: vi.fn(() => new Promise(() => undefined)),
  },
}));

const DESKTOP_WIDTH = 1280;
const MOBILE_WIDTH = 500;

function setWindowWidth(width: number) {
  Object.defineProperty(window, 'innerWidth', { value: width, configurable: true, writable: true });
}

function makeProps(overrides: Partial<React.ComponentProps<typeof Sidebar>> = {}): React.ComponentProps<typeof Sidebar> {
  return {
    theme: 'dark',
    isSidebarOpen: true,
    setIsSidebarOpen: vi.fn(),
    backendStatus: 'online',
    startNewChat: vi.fn(),
    sessions: [],
    activeSessionId: null,
    handleSessionSelect: vi.fn(),
    handleRemoveSession: vi.fn(),
    selectedProject: null,
    selectedFile: null,
    selectedDoc: null,
    handleFileSelect: vi.fn(),
    handleLogout: vi.fn(),
    connectedSources: [],
    pinnedSourceIds: [] as number[],
    currentUser: null,
    ...overrides,
  };
}

function renderSidebar(overrides: Partial<React.ComponentProps<typeof Sidebar>> = {}) {
  const props = makeProps(overrides);
  const view = render(
    <LanguageProvider>
      <Sidebar {...(props)} />
    </LanguageProvider>
  );
  return { ...view, props };
}

/** Der Zähler steht im jeweiligen Abschnitts-Kopf neben der Überschrift. */
function sectionCount(headline: string): string {
  const header = screen.getByText(headline).closest('div')!;
  return within(header).getByText(/^\d+$/).textContent!;
}

/** Ahmt /tree nach: direkte Einträge eines Ordners aus einer Pfadliste, Ordner zuerst. */
function treeResponse(paths: string[], dir = '') {
  const prefix = dir ? `${dir}/` : '';
  const dirs = new Map<string, number>();
  const files: string[] = [];
  for (const path of paths.filter(item => item.startsWith(prefix))) {
    const [head, ...rest] = path.slice(prefix.length).split('/');
    if (rest.length) dirs.set(head, (dirs.get(head) ?? 0) + 1);
    else files.push(head);
  }
  const entries = [
    ...[...dirs].sort().map(([name, count]) => ({ type: 'dir', name, path: prefix + name, files: count })),
    ...files.sort().map(name => ({ type: 'file', name, path: prefix + name })),
  ];
  return axiosResponse({ dir, entries, total: entries.length, next_offset: null });
}

function serveTree(paths: string[] | ((id: number | string) => string[])) {
  vi.mocked(api.getSourceTree).mockImplementation((id, params) =>
    Promise.resolve(treeResponse(typeof paths === 'function' ? paths(id) : paths, params.dir ?? '')) as never);
}

describe('Sidebar', () => {
  let offsetHeightSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    setWindowWidth(DESKTOP_WIDTH);
    offsetHeightSpy = vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(300);
    clearSourceTreeCache();
    serveTree([]);
  });

  afterEach(() => {
    offsetHeightSpy.mockRestore();
    vi.clearAllMocks();
  });

  it('rendert im geschlossenen Zustand keinen Inhalt', () => {
    renderSidebar({ isSidebarOpen: false });

    expect(document.getElementById('sidebar-new-chat-btn')).toBeNull();
    expect(screen.queryByText('Verlauf')).toBeNull();
  });

  describe('Verlauf', () => {
    const sessions = [
      { id: 1, title: 'Globale Sitzung', project_id: null },
      { id: 2, title: 'Projekt-A-Sitzung', project_id: 10 },
      { id: 3, title: 'Projekt-B-Sitzung', project_id: 20 },
    ];

    it('zeigt ohne Projektkontext nur projektlose Sitzungen', () => {
      renderSidebar({ sessions });

      expect(screen.getByText('Globale Sitzung')).toBeTruthy();
      expect(screen.queryByText('Projekt-A-Sitzung')).toBeNull();
      expect(screen.queryByText('Projekt-B-Sitzung')).toBeNull();
      expect(sectionCount('Verlauf')).toBe('1');
    });

    it('zeigt im Projektkontext nur die Sitzungen dieses Projekts', () => {
      renderSidebar({ sessions, selectedProject: { id: 10, name: 'Projekt A' } });

      expect(screen.getByText('Projekt-A-Sitzung')).toBeTruthy();
      expect(screen.queryByText('Globale Sitzung')).toBeNull();
      expect(screen.queryByText('Projekt-B-Sitzung')).toBeNull();
      expect(sectionCount('Verlauf')).toBe('1');
    });

    it('kennzeichnet den Zähler mit "+", solange ältere Sitzungen auf dem Server noch nicht geladen sind', () => {
      const onLoadMoreSessions = vi.fn();
      renderSidebar({ sessions, hasMoreSessions: true, onLoadMoreSessions });

      expect(screen.getByText('1+')).toBeTruthy();
      // Die wenigen geladenen Zeilen liegen im Sichtfenster, also wird die nächste Seite angefordert.
      expect(onLoadMoreSessions).toHaveBeenCalled();
    });

    it('klappt den Verlauf über die Kopfzeile ein und wieder aus', () => {
      renderSidebar({ sessions });

      fireEvent.click(screen.getByText('Verlauf'));
      expect(screen.queryByText('Globale Sitzung')).toBeNull();
      // Der Zähler bleibt auch eingeklappt sichtbar.
      expect(sectionCount('Verlauf')).toBe('1');

      fireEvent.click(screen.getByText('Verlauf'));
      expect(screen.getByText('Globale Sitzung')).toBeTruthy();
    });

    it.each([DESKTOP_WIDTH, MOBILE_WIDTH])('reicht die Auswahl einer Sitzung nach oben durch und klappt bei %ipx Breite ein', (width) => {
      setWindowWidth(width);
      const { props } = renderSidebar({ sessions });

      fireEvent.click(document.getElementById('sidebar-session-item-1')!);

      expect(props.handleSessionSelect).toHaveBeenCalledWith(sessions[0]);
      expect(props.setIsSidebarOpen).toHaveBeenCalledWith(false);
    });
  });

  describe('gepinnte Wissensquellen', () => {
    const sources = [
      { id: 1, name: 'Globales Repo', type: 'git', project_id: null },
      { id: 2, name: 'Projekt-A-Repo', type: 'git', project_id: 10 },
      { id: 3, name: 'Projekt-B-Repo', type: 'git', project_id: 20 },
    ];

    it('zeigt nur angepinnte Quellen', () => {
      renderSidebar({ connectedSources: sources, pinnedSourceIds: [1] });

      expect(screen.getByText('Globales Repo')).toBeTruthy();
      expect(screen.queryByText('Projekt-A-Repo')).toBeNull();
      expect(sectionCount('Wissensquellen')).toBe('1');
    });

    it('blendet ohne Projektkontext projektgebundene Quellen aus', () => {
      renderSidebar({ connectedSources: sources, pinnedSourceIds: [1, 2, 3] });

      expect(screen.getByText('Globales Repo')).toBeTruthy();
      expect(screen.queryByText('Projekt-A-Repo')).toBeNull();
      expect(screen.queryByText('Projekt-B-Repo')).toBeNull();
    });

    it('zeigt im Projektkontext die eigenen und die globalen, nicht die fremden Quellen', () => {
      renderSidebar({
        connectedSources: sources,
        pinnedSourceIds: [1, 2, 3],
        selectedProject: { id: 10, name: 'Projekt A' },
      });

      expect(screen.getByText('Projekt-A-Repo')).toBeTruthy();
      expect(screen.getByText('Globales Repo')).toBeTruthy();
      expect(screen.queryByText('Projekt-B-Repo')).toBeNull();
    });

    it('kennzeichnet eine globale Quelle im Projektkontext als "Global", außerhalb nicht', () => {
      const { unmount } = renderSidebar({
        connectedSources: sources,
        pinnedSourceIds: [1],
        selectedProject: { id: 10, name: 'Projekt A' },
      });
      expect(screen.getByText('Global')).toBeTruthy();

      unmount();

      renderSidebar({ connectedSources: sources, pinnedSourceIds: [1] });
      expect(screen.queryByText('Global')).toBeNull();
    });

    it('zeigt höchstens vier gepinnte Quellen', () => {
      const many = Array.from({ length: 6 }, (_, i) => ({
        id: i + 1,
        name: `Quelle ${i + 1}`,
        type: 'git',
        project_id: null,
      }));

      renderSidebar({ connectedSources: many, pinnedSourceIds: many.map(s => s.id) });

      expect(screen.getAllByText(/^Quelle \d$/)).toHaveLength(4);
      expect(screen.queryByText('Quelle 5')).toBeNull();
      expect(sectionCount('Wissensquellen')).toBe('4');
    });

    it('zeigt einen Hinweis, wenn nichts angepinnt ist', () => {
      renderSidebar({ connectedSources: sources, pinnedSourceIds: [] });

      expect(screen.getByText('Keine Wissensquellen angepinnt')).toBeTruthy();
      expect(sectionCount('Wissensquellen')).toBe('0');
    });
  });

  describe('Ordner-Akkordeon', () => {
    const gitSource = { id: 7, name: 'COBOL-Repo', type: 'git', project_id: null };
    const secondSource = { id: 8, name: 'Zweites Repo', type: 'git', project_id: null };
    const localSource = { id: 9, name: 'Handbuch.pdf', type: 'local', project_id: null };

    it('lädt beim Aufklappen nur die oberste Ebene und Ordner erst beim Öffnen', async () => {
      serveTree(['src/MAIN.cbl', 'src/SUB.cbl', 'README.md']);

      renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });
      expect(api.getSourceTree).not.toHaveBeenCalled();

      fireEvent.click(screen.getByText('COBOL-Repo'));

      await waitFor(() => expect(screen.getByText('README.md')).toBeTruthy());
      expect(api.getSourceTree).toHaveBeenCalledWith(7, { dir: '', offset: 0, limit: 200 });
      expect(screen.queryByText('MAIN.cbl')).toBeNull();

      fireEvent.click(screen.getByText('src'));
      await waitFor(() => expect(screen.getByText('MAIN.cbl')).toBeTruthy());
      expect(screen.getByText('SUB.cbl')).toBeTruthy();
      expect(api.getSourceTree).toHaveBeenLastCalledWith(7, { dir: 'src', offset: 0, limit: 200 });
    });

    it('lädt weitere Seiten einer großen Ebene nach', async () => {
      vi.mocked(api.getSourceTree)
        .mockResolvedValueOnce(axiosResponse({ dir: '', entries: [{ type: 'file', name: 'SYNCOPE-1', path: 'SYNCOPE-1' }], total: 2, next_offset: 1 }) as never)
        .mockResolvedValueOnce(axiosResponse({ dir: '', entries: [{ type: 'file', name: 'SYNCOPE-2', path: 'SYNCOPE-2' }], total: 2, next_offset: null }) as never);

      renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });
      fireEvent.click(screen.getByText('COBOL-Repo'));

      await waitFor(() => expect(screen.getByText('SYNCOPE-2')).toBeTruthy());
      expect(api.getSourceTree).toHaveBeenLastCalledWith(7, { dir: '', offset: 1, limit: 200 });
    });

    it('lädt eine bereits geladene Quelle beim erneuten Aufklappen nicht noch einmal', async () => {
      serveTree(['MAIN.cbl']);

      renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });

      fireEvent.click(screen.getByText('COBOL-Repo'));
      await waitFor(() => expect(screen.getByText('MAIN.cbl')).toBeTruthy());

      // Zuklappen ...
      fireEvent.click(screen.getByText('COBOL-Repo'));
      expect(screen.queryByText('MAIN.cbl')).toBeNull();

      // ... und wieder auf: aus dem Cache, kein zweiter Request.
      fireEvent.click(screen.getByText('COBOL-Repo'));
      await waitFor(() => expect(screen.getByText('MAIN.cbl')).toBeTruthy());
      expect(api.getSourceTree).toHaveBeenCalledTimes(1);
    });

    it('zeigt während des Ladens einen Ladehinweis', async () => {
      let resolveFiles: (value: ReturnType<typeof treeResponse>) => void = () => {};
      vi.mocked(api.getSourceTree).mockReturnValue(
        new Promise(resolve => { resolveFiles = resolve; }) as never
      );

      renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });

      fireEvent.click(screen.getByText('COBOL-Repo'));
      expect(screen.getByText('Dateien werden geladen...')).toBeTruthy();

      resolveFiles(treeResponse(['MAIN.cbl']));
      await waitFor(() => expect(screen.getByText('MAIN.cbl')).toBeTruthy());
    });

    it('zeigt einen Hinweis, wenn die Quelle keine Dateien enthält', async () => {
      serveTree([]);

      renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });

      fireEvent.click(screen.getByText('COBOL-Repo'));

      await waitFor(() => expect(screen.getByText('Keine Dateien vorhanden')).toBeTruthy());
    });

    it('hält immer nur eine Quelle gleichzeitig offen', async () => {
      serveTree(id => [id === 7 ? 'MAIN.cbl' : 'OTHER.cbl']);

      renderSidebar({ connectedSources: [gitSource, secondSource], pinnedSourceIds: [7, 8] });

      fireEvent.click(screen.getByText('COBOL-Repo'));
      await waitFor(() => expect(screen.getByText('MAIN.cbl')).toBeTruthy());

      fireEvent.click(screen.getByText('Zweites Repo'));
      await waitFor(() => expect(screen.getByText('OTHER.cbl')).toBeTruthy());
      expect(screen.queryByText('MAIN.cbl')).toBeNull();
    });

    it('öffnet eine lokale Quelle direkt, statt sie aufzuklappen', () => {
      const { props } = renderSidebar({ connectedSources: [localSource], pinnedSourceIds: [9] });

      fireEvent.click(screen.getByText('Handbuch.pdf'));

      expect(props.handleFileSelect).toHaveBeenCalledWith('Handbuch.pdf', undefined, '9');
      expect(api.getSourceTree).not.toHaveBeenCalled();
    });

    it('überlebt einen fehlgeschlagenen Datei-Abruf ohne Absturz', async () => {
      const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
      vi.mocked(api.getSourceTree).mockRejectedValue(new Error('network down'));

      renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });

      fireEvent.click(screen.getByText('COBOL-Repo'));

      await waitFor(() => expect(screen.getByText('Dateien konnten nicht geladen werden.')).toBeTruthy());
      expect(consoleError).toHaveBeenCalled();
      consoleError.mockRestore();
    });
  });

  describe('Schließen bei Auswahl auf Mobilbreite', () => {
    const gitSource = { id: 7, name: 'COBOL-Repo', type: 'git', project_id: null };
    const sessions = [{ id: 1, title: 'Globale Sitzung', project_id: null }];

    it('schließt die Sidebar nach "Neuer Chat"', () => {
      setWindowWidth(MOBILE_WIDTH);
      const { props } = renderSidebar();

      fireEvent.click(document.getElementById('sidebar-new-chat-btn')!);

      expect(props.startNewChat).toHaveBeenCalled();
      expect(props.setIsSidebarOpen).toHaveBeenCalledWith(false);
    });

    it('lässt die Sidebar auf Desktopbreite offen', () => {
      const { props } = renderSidebar();

      fireEvent.click(document.getElementById('sidebar-new-chat-btn')!);

      expect(props.startNewChat).toHaveBeenCalled();
      expect(props.setIsSidebarOpen).not.toHaveBeenCalled();
    });

    it('schließt die Sidebar nach Auswahl einer Sitzung', () => {
      setWindowWidth(MOBILE_WIDTH);
      const { props } = renderSidebar({ sessions });

      fireEvent.click(document.getElementById('sidebar-session-item-1')!);

      expect(props.handleSessionSelect).toHaveBeenCalled();
      expect(props.setIsSidebarOpen).toHaveBeenCalledWith(false);
    });

    it('schließt die Sidebar nach Auswahl einer Datei im Baum und meldet die Quellen-ID mit', async () => {
      serveTree(['MAIN.cbl']);
      setWindowWidth(MOBILE_WIDTH);
      const { props } = renderSidebar({ connectedSources: [gitSource], pinnedSourceIds: [7] });

      fireEvent.click(screen.getByText('COBOL-Repo'));
      await waitFor(() => expect(screen.getByText('MAIN.cbl')).toBeTruthy());

      fireEvent.click(screen.getByText('MAIN.cbl'));

      expect(props.handleFileSelect).toHaveBeenCalledWith('MAIN.cbl', undefined, '7');
      expect(props.setIsSidebarOpen).toHaveBeenCalledWith(false);
    });

    it('schließt die Sidebar nach Auswahl einer lokalen Quelle', () => {
      setWindowWidth(MOBILE_WIDTH);
      const local = { id: 9, name: 'Handbuch.pdf', type: 'local', project_id: null };
      const { props } = renderSidebar({ connectedSources: [local], pinnedSourceIds: [9] });

      fireEvent.click(screen.getByText('Handbuch.pdf'));

      expect(props.setIsSidebarOpen).toHaveBeenCalledWith(false);
    });
  });

  describe('Resize', () => {
    function panelWidth(container: HTMLElement): string {
      // Inhaltsbreite ist `calc(min(<Breite>px, …) - 1.5rem)` (Card-Rand und Hülle); verglichen wird die Sidebar-Breite.
      const width = (container.querySelector('aside')!.firstElementChild!.firstElementChild as HTMLElement).style.width;
      return `${/(\d+)px/.exec(width)?.[1]}px`;
    }

    function resizeHandle(container: HTMLElement): HTMLElement {
      return container.querySelector('.cursor-col-resize') as HTMLElement;
    }

    it('startet mit der Standardbreite', () => {
      const { container } = renderSidebar();

      expect(panelWidth(container)).toBe('336px');
    });

    it('übernimmt die Zeigerposition als neue Breite', () => {
      const { container } = renderSidebar();

      fireEvent.mouseDown(resizeHandle(container));
      fireEvent.mouseMove(document, { clientX: 400 });

      expect(panelWidth(container)).toBe('400px');
    });

    it('ignoriert Breiten außerhalb der Grenzen (180/500)', () => {
      const { container } = renderSidebar();

      fireEvent.mouseDown(resizeHandle(container));

      fireEvent.mouseMove(document, { clientX: 120 });
      expect(panelWidth(container)).toBe('336px');

      fireEvent.mouseMove(document, { clientX: 700 });
      expect(panelWidth(container)).toBe('336px');
    });

    it('beendet das Ziehen beim Loslassen der Maustaste', () => {
      const { container } = renderSidebar();

      fireEvent.mouseDown(resizeHandle(container));
      fireEvent.mouseMove(document, { clientX: 400 });
      fireEvent.mouseUp(document);

      fireEvent.mouseMove(document, { clientX: 460 });

      expect(panelWidth(container)).toBe('400px');
    });

    it('rendert keinen Ziehgriff, solange die Sidebar geschlossen ist', () => {
      const { container } = renderSidebar({ isSidebarOpen: false });

      expect(resizeHandle(container)).toBeNull();
    });
  });

  describe('Fußzeile', () => {
    it('zeigt Name und E-Mail des angemeldeten Nutzers', () => {
      renderSidebar({ currentUser: { name: 'Max Muster', email: 'max@example.org', role: 'admin' } });

      expect(screen.getByText('Max Muster')).toBeTruthy();
      expect(screen.getByText('max@example.org')).toBeTruthy();
    });

    it('öffnet per Klick auf den Nutzer einen Dialog mit den Benutzerinfos', async () => {
      renderSidebar({
        currentUser: {
          name: 'Max Muster', username: 'mmuster', email: 'max@example.org', role: 'superuser', is_admin: true,
          auth_provider: 'oidc', teams: [{ id: 1, name: 'Team Zahlungsverkehr' }],
          created_at: '2026-10-01T08:00:00Z', last_login_at: null,
        },
      });

      fireEvent.click(screen.getByTestId('sidebar-user'));

      const dialog = await screen.findByRole('dialog', { name: 'Max Muster' });
      expect(within(dialog).getByText('mmuster')).toBeTruthy();
      expect(within(dialog).getByText('Administrator')).toBeTruthy();
      expect(within(dialog).getByText('Single Sign-on (OIDC)')).toBeTruthy();
      expect(within(dialog).getByText('Team Zahlungsverkehr')).toBeTruthy();
      const created = new Intl.DateTimeFormat('de-DE', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date('2026-10-01T08:00:00Z'));
      expect(within(dialog).getByText(created)).toBeTruthy();
      expect(within(dialog).getAllByText('nicht angegeben')).toHaveLength(1);

      fireEvent.click(within(dialog).getAllByRole('button', { name: 'Schließen' })[0]);
      await waitFor(() => expect(screen.queryByTestId('user-info-dialog')).toBeNull());
    });

    it('fällt ohne Nutzerdaten auf die Standardbeschriftung zurück', () => {
      renderSidebar({ currentUser: null });

      expect(screen.getByText('Codena Nutzer')).toBeTruthy();
      expect(screen.getByText('Lokale Sitzung')).toBeTruthy();
    });

    it('meldet den Nutzer über den Abmelde-Knopf ab', () => {
      const { props } = renderSidebar();

      fireEvent.click(document.getElementById('logout-btn')!);

      expect(props.handleLogout).toHaveBeenCalled();
    });
  });
});
