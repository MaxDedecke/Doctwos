import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { ChatComposer, type ChatComposerProps } from './ChatComposer';

// Radix öffnet Menüs über Pointer-Ereignisse, die jsdom nicht nachbildet; der Inhalt wird hier direkt gezeigt.
vi.mock('@/components/ui/dropdown-menu', async () => {
  const React = await import('react');
  const pass = ({ children }: { children?: React.ReactNode }) => React.createElement(React.Fragment, null, children);
  return {
    DropdownMenu: pass,
    DropdownMenuTrigger: pass,
    DropdownMenuContent: ({ children }: { children?: React.ReactNode }) => React.createElement('div', { role: 'menu' }, children),
    DropdownMenuLabel: ({ children }: { children?: React.ReactNode }) => React.createElement('div', null, children),
    DropdownMenuSeparator: () => React.createElement('hr'),
    DropdownMenuSub: pass,
    DropdownMenuSubTrigger: ({ children }: { children?: React.ReactNode }) => React.createElement('div', null, children),
    DropdownMenuSubContent: ({ children }: { children?: React.ReactNode }) => React.createElement('div', null, children),
    DropdownMenuItem: ({ children, onClick, role = 'menuitem', ...rest }: { children?: React.ReactNode; onClick?: () => void; role?: string; 'aria-checked'?: boolean }) =>
      React.createElement('button', { type: 'button', role, onClick, 'aria-checked': rest['aria-checked'] }, children),
  };
});

const getSourceFilterValues = vi.fn();
vi.mock('@/app/services/api', async importOriginal => {
  const actual = await importOriginal<typeof import('@/app/services/api')>();
  return { ...actual, api: { ...actual.api, getSourceFilterValues: (...args: unknown[]) => getSourceFilterValues(...args) } };
});

vi.mock('@/lib/i18n/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string) => key, language: 'de' }),
}));

function props(overrides: Partial<ChatComposerProps> = {}): ChatComposerProps {
  return {
    theme: 'dark', currentMessage: '', setCurrentMessage: vi.fn(), handleSendChat: vi.fn(), isLoading: false,
    onStop: vi.fn(), canEditLast: true, onEditLast: vi.fn(),
    selectedProject: null, selectedSource: null, setSelectedSource: vi.fn(), pinnedCode: null, setPinnedCode: vi.fn(),
    filteredSources: [], handleSourceFocusChange: vi.fn(), sessionChatMode: null, activeChatMode: 'evidence',
    activeProfileId: '1', setActiveProfileId: vi.fn(),
    llmProfiles: [{ id: '1', name: 'Lokal', provider: 'ollama', model: 'qwen3:8b', capabilities: { tools: false } }],
    showToast: vi.fn(), ...overrides,
  };
}

describe('ChatComposer', () => {
  it('turns send into stop while an answer runs, also via Esc', () => {
    const onStop = vi.fn();
    render(<ChatComposer {...props({ isLoading: true, onStop })} />);

    fireEvent.click(screen.getByRole('button', { name: 'chatView.stopAnswer' }));
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'Escape' });

    expect(onStop).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole('button', { name: 'chatView.sendMessageLabel' })).toBeNull();
  });

  it('recalls the last question with arrow up in an empty field', () => {
    const onEditLast = vi.fn();
    render(<ChatComposer {...props({ onEditLast })} />);
    fireEvent.keyDown(screen.getByRole('textbox'), { key: 'ArrowUp' });
    expect(onEditLast).toHaveBeenCalled();
  });
});

describe('ChatComposer mentions', () => {
  it('suggests code objects after @ and inserts the chosen name', async () => {
    const { api } = await import('@/app/services/api');
    const { axiosResponse } = await import('@/test/http');
    vi.spyOn(api, 'searchGlobal').mockResolvedValue(axiosResponse({ results: [
      { node_type: 'entity', node_id: 5, node_label: 'COSGN00C', node_url: null, node_meta: { type: 'program', file_path: 'app/cbl/COSGN00C.cbl' } },
    ], total: 1, counts: {} }) as never);
    const setCurrentMessage = vi.fn();
    render(<ChatComposer {...props({ currentMessage: 'Wer ruft @COS', setCurrentMessage, selectedProject: { id: 1, name: 'CardDemo' } })} />);
    const field = screen.getByRole('textbox') as HTMLTextAreaElement;
    field.setSelectionRange(13, 13);
    fireEvent.select(field);

    const option = await screen.findByRole('option', {}, { timeout: 2000 });
    fireEvent.mouseDown(option);

    expect(setCurrentMessage).toHaveBeenCalledWith('Wer ruft `COSGN00C` ');
  });
});

describe('ChatComposer attachments', () => {
  it('attaches a dropped text file and sends it with the question', async () => {
    const handleSendChat = vi.fn();
    render(<ChatComposer {...props({ currentMessage: 'Was heißt das?', handleSendChat })} />);
    const file = new File(['IEF450I ABEND=S0C7'], 'job.log', { type: 'text/plain' });

    fireEvent.drop(screen.getByRole('textbox').parentElement as HTMLElement, { dataTransfer: { files: [file], types: ['Files'] } });
    await screen.findByText('job.log');
    fireEvent.click(screen.getByRole('button', { name: 'chatView.sendMessageLabel' }));

    expect(handleSendChat).toHaveBeenCalledWith([{ name: 'job.log', content: 'IEF450I ABEND=S0C7' }]);
    expect(screen.queryByText('job.log')).toBeNull();
  });
});

describe('ChatComposer source filter', () => {
  const jira = { id: 7, name: 'Syncope Jira', type: 'Jira', document_filters: { state: ['open', 'closed'] } };

  it('offers the status filter of the focused source and sets it on the source focus', async () => {
    const setSelectedSource = vi.fn();
    render(<ChatComposer {...props({ selectedSource: jira, filteredSources: [jira], setSelectedSource })} />);

    fireEvent.click(await screen.findByText('chatView.sourceFilterState.open'));

    expect(setSelectedSource).toHaveBeenCalledWith({ ...jira, filters: { state: ['open'] } });
  });

  it('shows the chosen status on the source chip and clears it with "all"', async () => {
    const setSelectedSource = vi.fn();
    const focused = { ...jira, filters: { state: ['open'] } };
    render(<ChatComposer {...props({ selectedSource: focused, filteredSources: [jira], setSelectedSource })} />);

    expect(screen.getByTestId('chat-source-filter-chip').textContent).toBe('chatView.sourceFilterChip');
    fireEvent.click(await screen.findByText('chatView.sourceFilterAll'));

    expect(setSelectedSource).toHaveBeenCalledWith({ ...jira, filters: null });
  });

  it('loads assignees from the index and combines them with the status filter', async () => {
    getSourceFilterValues.mockResolvedValue({ data: { name: 'assignee', values: [{ value: 'Anna Berg', count: 4 }] } });
    const setSelectedSource = vi.fn();
    const source = { ...jira, document_filters: { state: ['open', 'closed'], assignee: [] }, filters: { state: ['open'] } };
    render(<ChatComposer {...props({ selectedSource: source, filteredSources: [source], setSelectedSource })} />);

    fireEvent.click(await screen.findByText('Anna Berg'));

    expect(getSourceFilterValues).toHaveBeenCalledWith(7, 'assignee', '');
    expect(setSelectedSource).toHaveBeenCalledWith({ ...source, filters: { state: ['open'], assignee: ['Anna Berg'] } });
  });

  it('offers unassigned tickets as a value of its own', async () => {
    getSourceFilterValues.mockResolvedValue({ data: { name: 'assignee', values: [{ value: '__none__', count: 3 }, { value: 'Anna Berg', count: 4 }] } });
    const setSelectedSource = vi.fn();
    const source = { ...jira, document_filters: { assignee: [] }, filters: null };
    render(<ChatComposer {...props({ selectedSource: source, filteredSources: [source], setSelectedSource })} />);

    fireEvent.click(await screen.findByText('chatView.sourceFilterUnassigned'));

    expect(screen.queryByText('__none__')).toBeNull();
    expect(setSelectedSource).toHaveBeenCalledWith({ ...source, filters: { assignee: ['__none__'] } });
  });

  it('removes a single filter from the chip', async () => {
    const setSelectedSource = vi.fn();
    const source = { ...jira, filters: { state: ['open'], priority: ['High'] } };
    render(<ChatComposer {...props({ selectedSource: source, filteredSources: [jira], setSelectedSource })} />);

    expect(screen.getAllByTestId('chat-source-filter-chip')).toHaveLength(2);
    fireEvent.click(screen.getAllByLabelText('chatView.sourceFilterRemove')[0]);

    expect(setSelectedSource).toHaveBeenCalledWith({ ...source, filters: { priority: ['High'] } });
  });

  it('adds a second value to a filter and removes it again', async () => {
    getSourceFilterValues.mockResolvedValue({ data: { name: 'assignee', values: [{ value: 'Anna Berg', count: 4 }, { value: 'Ben Ott', count: 2 }] } });
    const setSelectedSource = vi.fn();
    const source = { ...jira, document_filters: { assignee: [] }, filters: { assignee: ['Anna Berg'] } };
    const { rerender } = render(<ChatComposer {...props({ selectedSource: source, filteredSources: [source], setSelectedSource })} />);

    fireEvent.click(await screen.findByText('Ben Ott'));
    expect(setSelectedSource).toHaveBeenLastCalledWith({ ...source, filters: { assignee: ['Anna Berg', 'Ben Ott'] } });

    const both = { ...source, filters: { assignee: ['Anna Berg', 'Ben Ott'] } };
    rerender(<ChatComposer {...props({ selectedSource: both, filteredSources: [source], setSelectedSource })} />);
    expect(screen.getAllByRole('menuitemcheckbox').filter(item => item.getAttribute('aria-checked') === 'true')).toHaveLength(2);
    fireEvent.click(await screen.findByText('Anna Berg'));
    expect(setSelectedSource).toHaveBeenLastCalledWith({ ...source, filters: { assignee: ['Ben Ott'] } });
  });

  it('switches a filter to "all except" and excludes the chosen people', async () => {
    getSourceFilterValues.mockResolvedValue({ data: { name: 'assignee', values: [{ value: 'Anna Berg', count: 4 }, { value: 'Ben Ott', count: 2 }] } });
    const setSelectedSource = vi.fn();
    const source = { ...jira, document_filters: { assignee: [] }, filters: null };
    const { rerender } = render(<ChatComposer {...props({ selectedSource: source, filteredSources: [source], setSelectedSource })} />);

    // Ohne Wert merkt sich das Menü den Modus nur; erst der Wert landet ausschließend in der Auswahl.
    fireEvent.click(screen.getByTestId('chat-source-filter-mode-exclude'));
    expect(setSelectedSource).not.toHaveBeenCalled();
    fireEvent.click(await screen.findByText('Anna Berg'));
    expect(setSelectedSource).toHaveBeenLastCalledWith({ ...source, filters: { '!assignee': ['Anna Berg'] } });

    const excluding = { ...source, filters: { '!assignee': ['Anna Berg'] } };
    rerender(<ChatComposer {...props({ selectedSource: excluding, filteredSources: [source], setSelectedSource })} />);
    expect(screen.getByTestId('chat-source-filter-mode-exclude').getAttribute('aria-checked')).toBe('true');
    fireEvent.click(await screen.findByText('Ben Ott'));
    expect(setSelectedSource).toHaveBeenLastCalledWith({ ...source, filters: { '!assignee': ['Anna Berg', 'Ben Ott'] } });

    // Zurück auf „Nur diese“ behält die Werte und kehrt die Wirkung um.
    fireEvent.click(screen.getByTestId('chat-source-filter-mode-include'));
    expect(setSelectedSource).toHaveBeenLastCalledWith({ ...source, filters: { assignee: ['Anna Berg'] } });
  });

  it('shows an excluding filter on the chip and removes it as a whole', () => {
    const setSelectedSource = vi.fn();
    const source = { ...jira, document_filters: { assignee: [] }, filters: { '!assignee': ['Anna Berg'], state: ['open'] } };
    render(<ChatComposer {...props({ selectedSource: source, filteredSources: [jira], setSelectedSource })} />);

    expect(screen.getAllByTestId('chat-source-filter-chip')[0].getAttribute('title')).toBe('chatView.sourceFilterExcept');
    fireEvent.click(screen.getAllByLabelText('chatView.sourceFilterRemove')[0]);
    expect(setSelectedSource).toHaveBeenCalledWith({ ...source, filters: { state: ['open'] } });
  });

  it('shows the filter button only while a source with filters is pinned, with the number of active filters', () => {
    const { rerender } = render(<ChatComposer {...props({ selectedSource: null, filteredSources: [jira] })} />);
    expect(document.getElementById('chat-source-filter-btn')).toBeNull();

    const focused = { ...jira, filters: { state: ['open'] } };
    rerender(<ChatComposer {...props({ selectedSource: focused, filteredSources: [jira] })} />);
    expect(document.getElementById('chat-source-filter-btn')).not.toBeNull();
    expect(screen.getByTestId('chat-source-filter-count').textContent).toBe('1');
  });

  it('resets all filters at once', () => {
    const setSelectedSource = vi.fn();
    const source = { ...jira, filters: { state: ['open'], priority: ['High'] } };
    render(<ChatComposer {...props({ selectedSource: source, filteredSources: [jira], setSelectedSource })} />);

    fireEvent.click(screen.getByText('chatView.sourceFilterReset'));

    expect(setSelectedSource).toHaveBeenCalledWith({ ...source, filters: null });
  });

  it('offers no status filter for sources without one', async () => {
    const wiki = { id: 8, name: 'Wiki', type: 'Confluence', document_filters: {} };
    render(<ChatComposer {...props({ selectedSource: wiki, filteredSources: [wiki] })} />);

    expect(screen.getByText('chatView.noKnowledgeSource')).toBeTruthy();
    expect(screen.queryByText('chatView.sourceFilterAll')).toBeNull();
    expect(document.getElementById('chat-source-filter-btn')).toBeNull();
  });
});
