import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getChatTopics, setChatTopics } from '@/lib/chatTopicFilter';
import type { SavedQuery, TopicTreeEntry } from '@/types/domain';
import { SavedQueriesDialog } from './SavedQueriesDialog';

const calls = vi.hoisted(() => ({
  listSavedQueries: vi.fn(),
  createSavedQuery: vi.fn(),
  updateSavedQuery: vi.fn(),
  deleteSavedQuery: vi.fn(),
  getTopicTree: vi.fn(),
}));

vi.mock('@/app/services/api', async importOriginal => {
  const actual = await importOriginal<typeof import('@/app/services/api')>();
  return { ...actual, api: { ...actual.api, ...calls } };
});

// Wie im echten Kontext ist `t` über Renderläufe stabil; sonst lädt der Dialog in einer Schleife neu.
const language = vi.hoisted(() => ({ t: (key: string) => key, language: 'de' }));
vi.mock('@/lib/i18n/LanguageContext', () => ({ useLanguage: () => language }));

const topics: TopicTreeEntry[] = [
  { id: 1, name: 'Fachlich', color: '#000', parent_id: null, project_id: 3, path: 'Fachlich' },
  { id: 2, name: 'Rente', color: '#000', parent_id: 1, project_id: 3, path: 'Fachlich / Rente' },
];

const query = (overrides: Partial<SavedQuery>): SavedQuery => ({
  id: 1, title: 'Titel', question: 'Frage?', project_id: 3, topic_id: null, filters: {}, is_shared: false, is_own: true,
  ...overrides,
});

function renderDialog(overrides: Partial<Parameters<typeof SavedQueriesDialog>[0]> = {}) {
  const props = { theme: 'dark', projectId: 3, currentMessage: '  Wie wird die Rente berechnet?  ', onRun: vi.fn(), onClose: vi.fn(), ...overrides };
  render(<SavedQueriesDialog {...props} />);
  return props;
}

beforeEach(() => {
  Object.values(calls).forEach(mock => mock.mockReset());
  calls.getTopicTree.mockResolvedValue({ data: topics });
  calls.createSavedQuery.mockResolvedValue({ data: {} });
  calls.updateSavedQuery.mockResolvedValue({ data: {} });
  calls.deleteSavedQuery.mockResolvedValue({ data: {} });
  setChatTopics(null, []);
});

afterEach(() => vi.restoreAllMocks());

describe('SavedQueriesDialog', () => {
  it('groups queries by package in tree order, unpackaged last, and shows edit only for own ones', async () => {
    calls.listSavedQueries.mockResolvedValue({ data: [
      query({ id: 1, title: 'Ohne Paket' }),
      query({ id: 2, title: 'Rentenfrage', topic_id: 2, is_own: false, is_shared: true }),
      query({ id: 3, title: 'Verwaist', topic_id: 99 }),
    ] });
    renderDialog();
    await screen.findByText('Rentenfrage');
    const headings = screen.getAllByText(/^(Fachlich \/ Rente|savedQueries\.noPackage)$/).map(node => node.textContent);
    expect(headings).toEqual(['Fachlich / Rente', 'savedQueries.noPackage']);
    expect(screen.getByText('Verwaist')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'savedQueries.edit' })).toHaveLength(2);
    expect(calls.listSavedQueries).toHaveBeenCalledWith(3);
  });

  it('runs a query with its known topics as chat filter and closes', async () => {
    calls.listSavedQueries.mockResolvedValue({ data: [query({ filters: { topic_ids: [2, 77] } })] });
    const props = renderDialog();
    await screen.findByText('Titel');
    await waitFor(() => expect(calls.getTopicTree).toHaveBeenCalled());
    await act(async () => { await Promise.resolve(); });
    fireEvent.click(screen.getByRole('button', { name: 'savedQueries.run' }));
    expect(props.onRun).toHaveBeenCalledWith('Frage?');
    expect(props.onClose).toHaveBeenCalled();
    expect(getChatTopics(3)).toEqual([{ id: 2, path: 'Fachlich / Rente' }]);
  });

  it('creates a query from the current input with the active topic filter', async () => {
    calls.listSavedQueries.mockResolvedValue({ data: [] });
    setChatTopics(3, [{ id: 1, path: 'Fachlich' }]);
    renderDialog();
    await screen.findByText('savedQueries.empty');
    fireEvent.click(screen.getByRole('button', { name: /savedQueries\.new/ }));
    expect((screen.getByLabelText('savedQueries.questionLabel') as HTMLTextAreaElement).value).toBe('Wie wird die Rente berechnet?');
    fireEvent.click(screen.getByLabelText('savedQueries.sharedLabel'));
    fireEvent.click(screen.getByRole('button', { name: /savedQueries\.save/ }));
    await waitFor(() => expect(calls.createSavedQuery).toHaveBeenCalledWith({
      title: 'Wie wird die Rente berechnet?', question: 'Wie wird die Rente berechnet?', topic_id: null,
      filters: { topic_ids: [1] }, is_shared: true, project_id: 3,
    }));
    await waitFor(() => expect(calls.listSavedQueries).toHaveBeenCalledTimes(2));
  });

  it('edits an own query and reports a failed save', async () => {
    calls.listSavedQueries.mockResolvedValue({ data: [query({ topic_id: 1 })] });
    calls.updateSavedQuery.mockRejectedValueOnce(new Error('500'));
    renderDialog();
    // Erst nach dem Laden der Topics steht die Abfrage in ihrer Paketgruppe; vorher würde der Knopf neu erzeugt.
    await screen.findByText('Fachlich');
    fireEvent.click(screen.getByRole('button', { name: 'savedQueries.edit' }));
    fireEvent.change(screen.getByLabelText('savedQueries.titleLabel'), { target: { value: 'Neu' } });
    fireEvent.click(screen.getByRole('button', { name: /savedQueries\.save/ }));
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'savedQueries.saveFailed');
    expect(calls.updateSavedQuery).toHaveBeenCalledWith(1, expect.objectContaining({ title: 'Neu', topic_id: 1 }));
    fireEvent.change(screen.getByLabelText('savedQueries.questionLabel'), { target: { value: '  ' } });
    expect(screen.getByRole('button', { name: /savedQueries\.save/ })).toHaveProperty('disabled', true);
  });

  it('deletes only after confirmation', async () => {
    calls.listSavedQueries.mockResolvedValue({ data: [query({})] });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
    renderDialog();
    const remove = await screen.findByRole('button', { name: 'savedQueries.delete' });
    fireEvent.click(remove);
    expect(calls.deleteSavedQuery).not.toHaveBeenCalled();
    fireEvent.click(remove);
    await waitFor(() => expect(calls.deleteSavedQuery).toHaveBeenCalledWith(1));
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it('shows a load error and closes on Escape or a backdrop click', async () => {
    calls.listSavedQueries.mockRejectedValue(new Error('down'));
    const props = renderDialog();
    expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'savedQueries.loadFailed');
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' });
    expect(props.onClose).toHaveBeenCalledTimes(1);
    fireEvent.mouseDown(screen.getByRole('dialog').parentElement as HTMLElement);
    expect(props.onClose).toHaveBeenCalledTimes(2);
  });
});
