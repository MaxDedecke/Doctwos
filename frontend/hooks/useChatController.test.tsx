import type { ShowToast } from '@/components/Toast';
import { extractTraceId } from '@/lib/traceId';
import { axiosResponse } from '@/test/http';
import { api } from '@/app/services/api';
import type { ChatMessage, ChatSession, KnowledgeSource, Project, WorkspaceSnapshot } from '@/types/domain';
import { act, renderHook } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useChatController } from './useChatController';

const routerPush = vi.hoisted(() => vi.fn());

vi.mock('next/navigation', () => ({
  usePathname: () => '/workspace',
  useRouter: () => ({ push: routerPush }),
}));

type ControllerOptions = Parameters<typeof useChatController>[0];
type HarnessOverrides = Partial<Pick<ControllerOptions,
  'activeSessionId' | 'chatMessages' | 'currentMessage' | 'isLoading' |
  'selectedProject' | 'selectedSource' | 'pinnedCode' | 'handleProjectSelect' |
  'restoreWorkspaceSnapshot' | 'resetChatSession' | 'showToast' | 'buildWorkspaceSnapshot'
>> & { sessions?: ChatSession[] };

function useControllerHarness(overrides: HarnessOverrides = {}) {
  const [activeSessionId, setActiveSessionId] = useState<number | null>(overrides.activeSessionId ?? null);
  const [chatMessages, setChatMessages] = useState<ChatMessage[]>(overrides.chatMessages ?? []);
  const [currentMessage, setCurrentMessage] = useState(overrides.currentMessage ?? '');
  const [isLoading, setIsLoading] = useState(overrides.isLoading ?? false);
  const [sessions, setSessions] = useState<ChatSession[]>(overrides.sessions ?? []);
  const [selectedSource, setSelectedSource] = useState<KnowledgeSource | null>(overrides.selectedSource ?? null);
  const selectedProject = overrides.selectedProject ?? { id: 11, name: 'Demo' };
  // Lazy useState initializers (not a plain `overrides.X ?? vi.fn()`) so the
  // mock identity is stable across re-renders -- a handler under test here
  // can itself trigger a state update (e.g. setSessions), and asserting on
  // `result.current.showToast` after that re-render must still see the same
  // mock instance the callback actually closed over, not a freshly recreated one.
  const [handleProjectSelect] = useState(() => (overrides.handleProjectSelect ?? vi.fn()) as (project: Project | null) => void | Promise<void>);
  const [restoreWorkspaceSnapshot] = useState(() => (overrides.restoreWorkspaceSnapshot ?? vi.fn()) as (snapshot: WorkspaceSnapshot) => void);
  const [resetChatSession] = useState(() => (overrides.resetChatSession ?? vi.fn()) as () => void);
  const [showToast] = useState(() => (overrides.showToast ?? vi.fn()) as ShowToast & ReturnType<typeof vi.fn>);
  const [buildWorkspaceSnapshot] = useState(() => (overrides.buildWorkspaceSnapshot ?? vi.fn(() => ({ panelConfigs: ['chat', 'graph'] }))) as () => WorkspaceSnapshot);

  const controller = useChatController({
    t: (key, vars) => vars ? `${key}:${JSON.stringify(vars)}` : key,
    showToast,
    ignoreUrlSyncRef: { current: false },
    activeSessionId,
    setActiveSessionId,
    chatMessages,
    setChatMessages,
    currentMessage,
    setCurrentMessage,
    isLoading,
    setIsLoading,
    setSessions,
    selectedProject,
    selectedSource,
    setSelectedSource,
    pinnedCode: overrides.pinnedCode ?? null,
    branch: 'main',
    temperature: 0.7,
    systemPrompt: 'system',
    activeProfileId: 'ollama-default',
    llmProfiles: [{ id: 'ollama-default', name: 'Ollama', provider: 'ollama', model: 'qwen' }],
    projects: selectedProject ? [selectedProject] : [],
    connectedSources: [{ id: 8, name: 'Docs', type: 'local' }],
    handleProjectSelect,
    restoreWorkspaceSnapshot,
    resetChatSession,
    buildWorkspaceSnapshot,
  });

  return {
    controller,
    activeSessionId,
    setActiveSessionId,
    chatMessages,
    setChatMessages,
    currentMessage,
    isLoading,
    sessions,
    selectedSource,
    handleProjectSelect,
    restoreWorkspaceSnapshot,
    buildWorkspaceSnapshot,
    showToast,
  };
}

function streamResponse(events: Array<Record<string, unknown>>) {
  const encoder = new TextEncoder();
  const payload = `${events.map(event => `data: ${JSON.stringify(event)}`).join('\n\n')}\n\n`;
  const chunks: Uint8Array[] = [encoder.encode(payload)];

  return {
    ok: true,
    body: {
      getReader: () => ({
        read: vi.fn(async () => chunks.length > 0
          ? { value: chunks.shift(), done: false }
          : { value: undefined, done: true }),
      }),
    },
  };
}

/** A stream whose events arrive only when the test pushes them. */
function controllableStream() {
  const encoder = new TextEncoder();
  let deliver: (chunk: { value?: Uint8Array; done: boolean }) => void = () => {};
  const response = {
    ok: true,
    body: { getReader: () => ({ read: vi.fn(() => new Promise(resolve => { deliver = resolve; })) }) },
  };
  return {
    response,
    push: (event: Record<string, unknown>) => deliver({ value: encoder.encode(`data: ${JSON.stringify(event)}\n\n`), done: false }),
    end: () => deliver({ value: undefined, done: true }),
  };
}

describe('useChatController', () => {
  beforeEach(() => {
    routerPush.mockReset();
    vi.spyOn(api, 'getChatSuggestions').mockResolvedValue(axiosResponse({ suggestions: [] }) as never);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('sends a new message and applies the streamed session and answer', async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      { type: 'session', session_id: 42, session_uuid: 'chat-42', session_title: 'Neue Frage' },
      { type: 'content_chunk', content: 'Hallo' },
      { type: 'answer', content: 'Hallo Welt', agent_steps: [] },
      { type: 'message_saved', message_id: 99 },
    ]));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Wie geht es weiter?' }));

    await act(async () => {
      await result.current.controller.handleSendChat();
    });

    const request = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(request).toMatchObject({
      message: 'Wie geht es weiter?',
      session_id: null,
      project_id: 11,
      llm_model: 'qwen',
    });
    expect(result.current.activeSessionId).toBe(42);
    expect(result.current.chatMessages).toHaveLength(2);
    expect(result.current.chatMessages[1]).toMatchObject({
      id: 99,
      role: 'assistant',
      content: 'Hallo Welt',
    });
    expect(routerPush).toHaveBeenCalledWith('/workspace?chat=chat-42');
  });

  it('behält in einem laufenden Chat den Modus der ersten Nachricht, auch wenn die Auswahl abweicht', async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      { type: 'answer', content: 'Antwort', agent_steps: [] },
    ]));
    vi.stubGlobal('fetch', fetchMock);

    // Der Harness setzt chatMode auf den Standard "evidence"; der Chat wurde aber im Normal-Modus begonnen.
    const { result } = renderHook(() => useControllerHarness({
      currentMessage: 'Und weiter?',
      activeSessionId: 5,
      chatMessages: [
        { role: 'user', content: 'Hallo', metadata: { chat_mode: 'normal' } },
        { role: 'assistant', content: 'Hi', metadata: { chat_mode: 'normal' } },
      ],
    }));

    await act(async () => { await result.current.controller.handleSendChat(); });

    const request = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(request.mode).toBe('normal');
    expect(request.metadata.chat_mode).toBe('normal');
    expect(result.current.chatMessages[2].metadata?.chat_mode).toBe('normal');
    expect(result.current.chatMessages[3].metadata?.chat_mode).toBe('normal');
  });

  it('continues after malformed frames and preserves document sources without line numbers', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      { type: 'content_chunk', content: { invalid: true } },
      { type: 'future_event' },
      { type: 'content_chunk', content: 'Valid answer' },
      { type: 'sources', sources: [{ file: 'manual.pdf', source_id: 8, lines: [null, null] }] },
      { type: 'message_saved', message_id: 9 },
    ])));
    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Explain' }));
    await act(async () => { await result.current.controller.handleSendChat(); });
    expect(result.current.chatMessages[1]).toMatchObject({
      id: 9, content: 'Valid answer',
      sources: [{ file: 'manual.pdf', source_id: 8, lines: [null, null] }],
    });
    expect(result.current.isLoading).toBe(false);
  });

  it('sends the currently focused code object with the chat turn', async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      { type: 'answer', content: 'Erklärung', agent_steps: [] },
    ]));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useControllerHarness({
      currentMessage: 'Was macht das?',
      pinnedCode: {
        filepath: 'copy/BUCHUNGS-REC.cpy',
        line: 23,
        label: 'BUCH-ZINS-LAST',
        sourceId: 1154,
      },
    }));

    await act(async () => {
      await result.current.controller.handleSendChat();
    });

    const request = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(request).toMatchObject({
      pinned_file: 'copy/BUCHUNGS-REC.cpy',
      pinned_line: 23,
      pinned_label: 'BUCH-ZINS-LAST',
      pinned_source_id: 1154,
    });
    expect(request.metadata.refs[0]).toMatchObject({
      file: 'copy/BUCHUNGS-REC.cpy',
      line: 23,
      label: 'BUCH-ZINS-LAST',
    });
  });

  it('transmits a Java entity focus without losing its language-neutral identity', async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      { type: 'answer', content: 'Erklärung', agent_steps: [] },
    ]));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useControllerHarness({
      currentMessage: 'Was macht die Methode?',
      pinnedCode: {
        filepath: 'src/main/java/com/acme/PaymentService.java',
        line: 24,
        endLine: 31,
        label: 'calculate',
        sourceId: 55,
        entityId: 102,
        entityType: 'method',
        qualifiedName: 'com.acme.PaymentService#calculate()'
      },
    }));

    await act(async () => { await result.current.controller.handleSendChat(); });

    const request = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(request).toMatchObject({
      pinned_entity_id: 102,
      pinned_end_line: 31,
      metadata: {
        pinned: {
          entity_id: 102,
          entity_type: 'method',
          qualified_name: 'com.acme.PaymentService#calculate()',
        },
        refs: [{ entity_id: 102 }],
      },
    });
  });

  it('retries an existing assistant message with its original user metadata', async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      { type: 'answer', content: 'Neue Antwort', agent_steps: [] },
      { type: 'message_saved', message_id: 101 },
    ]));
    vi.stubGlobal('fetch', fetchMock);

    const { result } = renderHook(() => useControllerHarness({
      activeSessionId: 7,
      selectedProject: { id: 99, name: 'Current project' },
      selectedSource: { id: 77, name: 'Current source' },
      pinnedCode: { filepath: 'current.cbl', line: 4, context: 'Current focus', sourceId: 77 },
      chatMessages: [
        {
          id: 10,
          role: 'user',
          content: 'Erkläre das',
          metadata: {
            project: { id: 11, name: 'Original project' },
            source: { id: 8, name: 'Original source' },
            focus: {
              project: { id: 11, name: 'Original project' },
              source: { id: 8, name: 'Original source' },
              pinned: {
                filepath: 'main.cbl',
                line: 42,
                context: 'Original focus',
                sourceId: 8,
              },
            },
            refs: [{ file: 'main.cbl', line: 42 }],
          },
        },
        { id: 20, role: 'assistant', content: 'Alte Antwort' },
      ],
    }));

    await act(async () => {
      await result.current.controller.handleRetryMessage(1);
    });

    const request = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(request).toMatchObject({
      message: 'Erkläre das',
      session_id: 7,
      project_id: 11,
      source_id: 8,
      pinned_file: 'main.cbl',
      pinned_line: 42,
      pinned_context: 'Original focus',
      metadata: { refs: [{ file: 'main.cbl' }] },
      retry_of_message_id: 20,
    });
    expect(result.current.chatMessages[1]).toMatchObject({
      id: 101,
      content: 'Neue Antwort',
    });
  });

  it('loads a session, restores its workspace and normalizes its first message', async () => {
    vi.spyOn(api, 'getChatMessagesPage').mockResolvedValue(axiosResponse({ messages: [
        { id: 1, role: 'user', content: '0 Wer bist du ?', metadata_json: { refs: [] } },
        { id: 2, role: 'assistant', content: 'Ich bin Codena.', sources_json: [] },
      ], has_more: false }));
    const handleProjectSelect = vi.fn();
    const restoreWorkspaceSnapshot = vi.fn();
    const { result } = renderHook(() => useControllerHarness({
      handleProjectSelect,
      restoreWorkspaceSnapshot,
    }));
    const session = {
      id: 7,
      uuid: 'chat-7',
      title: 'Historie',
      project_id: 11,
      source_id: 8,
      snapshot_json: { selectedProjectId: 11, selectedSourceId: 8 },
    };

    await act(async () => {
      await result.current.controller.handleSessionSelect(session);
    });

    expect(result.current.activeSessionId).toBe(7);
    expect(result.current.chatMessages[0].content).toBe('Wer bist du ?');
    expect(result.current.chatMessages[1].content).toBe('Ich bin Codena.');
    expect(result.current.selectedSource).toMatchObject({ id: 8, name: 'Docs' });
    expect(restoreWorkspaceSnapshot).toHaveBeenCalledWith(session.snapshot_json);
    expect(routerPush).toHaveBeenCalledWith('/workspace?chat=chat-7');
  });

  // O-038: eine Sitzung ohne Chat-Nachricht anlegen (Speicher-Icon in der
  // Header-Bar, sichtbar bei leerem Chat + zweiter offener View).
  describe('handleSaveSessionWithoutChat', () => {
    it('creates a session via the API, saves its snapshot immediately, activates it, and lists it', async () => {
      const newSession = { id: 55, uuid: 'chat-55', title: 'Graph-Befund', project_id: 11, source_id: null };
      vi.spyOn(api, 'createChatSession').mockResolvedValue(axiosResponse(newSession));
      const updateSnapshotSpy = vi.spyOn(api, 'updateChatSessionSnapshot').mockResolvedValue(axiosResponse({}));
      const { result } = renderHook(() => useControllerHarness());

      await act(async () => {
        await result.current.controller.handleSaveSessionWithoutChat('  Graph-Befund  ');
      });

      expect(api.createChatSession).toHaveBeenCalledWith({
        title: 'Graph-Befund',
        project_id: 11,
        source_id: null,
      });
      // The snapshot is saved right away instead of waiting for the debounced
      // autosave (useWorkspaceLayout.ts) -- clicking straight back into this
      // session in the sidebar must not find an empty snapshot_json.
      expect(updateSnapshotSpy).toHaveBeenCalledWith(55, { panelConfigs: ['chat', 'graph'] });
      expect(result.current.activeSessionId).toBe(55);
      expect(result.current.sessions).toEqual([{ ...newSession, snapshot_json: { panelConfigs: ['chat', 'graph'] } }]);
      expect(routerPush).toHaveBeenCalledWith('/workspace?chat=chat-55');
    });

    it('does nothing for a blank title -- no API call, no session created', async () => {
      const createSpy = vi.spyOn(api, 'createChatSession');
      const { result } = renderHook(() => useControllerHarness());

      await act(async () => {
        await result.current.controller.handleSaveSessionWithoutChat('   ');
      });

      expect(createSpy).not.toHaveBeenCalled();
      expect(result.current.activeSessionId).toBeNull();
      expect(result.current.sessions).toEqual([]);
    });

    it('shows an error toast and leaves state untouched when the API call fails', async () => {
      // O-073: der abgefangene Fehler geht als dritter Parameter mit -- daraus
      // liest der Toast die Trace-ID des fehlgeschlagenen Aufrufs.
      const failure = Object.assign(new Error('network down'), {
        response: { status: 500, headers: { 'x-request-id': 'trace-1' } },
      });
      vi.spyOn(api, 'createChatSession').mockRejectedValue(failure);
      const { result } = renderHook(() => useControllerHarness());

      await act(async () => {
        await result.current.controller.handleSaveSessionWithoutChat('Graph-Befund');
      });

      expect(result.current.showToast).toHaveBeenCalledWith('page.toast.sessionSaveFailed', 'error', failure);
      expect(extractTraceId(result.current.showToast.mock.calls[0][2])).toBe('trace-1');
      expect(result.current.activeSessionId).toBeNull();
      expect(result.current.sessions).toEqual([]);
    });
  });

  // O-038 Folgefix: erneutes Klicken auf das Speicher-Icon, während schon eine
  // chat-lose Sitzung aktiv ist, darf keine zweite Sitzung anlegen -- nur die
  // bestehende updaten.
  describe('handleUpdateSessionSnapshot', () => {
    it('saves the current snapshot into the already-active session, without creating a new one', async () => {
      const createSpy = vi.spyOn(api, 'createChatSession');
      const updateSnapshotSpy = vi.spyOn(api, 'updateChatSessionSnapshot').mockResolvedValue(axiosResponse({}));
      const { result } = renderHook(() => useControllerHarness({
        activeSessionId: 55,
        buildWorkspaceSnapshot: () => ({ panelConfigs: ['chat', 'graph', 'code'] }),
      }));

      await act(async () => {
        await result.current.controller.handleUpdateSessionSnapshot();
      });

      expect(createSpy).not.toHaveBeenCalled();
      expect(updateSnapshotSpy).toHaveBeenCalledWith(55, { panelConfigs: ['chat', 'graph', 'code'] });
      expect(result.current.showToast).toHaveBeenCalledWith('page.toast.sessionUpdated', 'success');
    });

    it('updates the matching cached session entry with the newly saved snapshot', async () => {
      vi.spyOn(api, 'updateChatSessionSnapshot').mockResolvedValue(axiosResponse({}));
      const { result } = renderHook(() => useControllerHarness({
        activeSessionId: 55,
        sessions: [{ id: 55, title: 'Graph-Befund', snapshot_json: { panelConfigs: ['chat', 'graph'] } }, { id: 9, title: 'Andere Sitzung' }],
        buildWorkspaceSnapshot: () => ({ panelConfigs: ['graph', 'code'] }),
      }));

      await act(async () => {
        await result.current.controller.handleUpdateSessionSnapshot();
      });

      expect(result.current.sessions).toEqual([
        { id: 55, title: 'Graph-Befund', snapshot_json: { panelConfigs: ['graph', 'code'] } },
        { id: 9, title: 'Andere Sitzung' },
      ]);
    });

    it('does nothing when there is no active session', async () => {
      const updateSnapshotSpy = vi.spyOn(api, 'updateChatSessionSnapshot');
      const { result } = renderHook(() => useControllerHarness({ activeSessionId: null }));

      await act(async () => {
        await result.current.controller.handleUpdateSessionSnapshot();
      });

      expect(updateSnapshotSpy).not.toHaveBeenCalled();
    });

    it('shows an error toast when the update fails', async () => {
      const failure = new Error('network down');
      vi.spyOn(api, 'updateChatSessionSnapshot').mockRejectedValue(failure);
      const { result } = renderHook(() => useControllerHarness({ activeSessionId: 55 }));

      await act(async () => {
        await result.current.controller.handleUpdateSessionSnapshot();
      });

      expect(result.current.showToast).toHaveBeenCalledWith('page.toast.sessionSaveFailed', 'error', failure);
    });
  });

  it('marks an answer as interrupted when the stream ends before it was saved', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      { type: 'content_chunk', content: 'Teilantwort' },
    ])));
    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Frage' }));

    await act(async () => { await result.current.controller.handleSendChat(); });

    expect(result.current.chatMessages[1].content).toBe('Teilantwort\n\npage.error.streamInterrupted');
    expect(result.current.showToast).toHaveBeenCalledWith('page.toast.aiQueryFailed', 'error', expect.anything());
    expect(result.current.isLoading).toBe(false);
  });

  it('drops live text that turned out to be the model thinking', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      { type: 'content_chunk', content: 'überlege noch' },
      { type: 'content_reset' },
      { type: 'content_chunk', content: 'Antwort' },
      { type: 'message_saved', message_id: 5 },
    ])));
    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Frage' }));

    await act(async () => { await result.current.controller.handleSendChat(); });

    expect(result.current.chatMessages[1]).toMatchObject({ id: 5, content: 'Antwort' });
  });

  it('keeps the previous answer when its retry fails, because the server still has it', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      { type: 'error', error: 'Modell nicht erreichbar' },
    ])));
    const previous: ChatMessage = { id: 20, role: 'assistant', content: 'Alte Antwort', feedback: 'up' };
    const { result } = renderHook(() => useControllerHarness({
      activeSessionId: 7,
      chatMessages: [{ id: 10, role: 'user', content: 'Erkläre das' }, previous],
    }));

    await act(async () => { await result.current.controller.handleRetryMessage(1); });

    expect(result.current.chatMessages[1]).toEqual(previous);
    expect(result.current.showToast).toHaveBeenCalledWith('page.toast.aiQueryFailed', 'error', expect.anything());
  });

  it('answers the same stored question again after a failed answer', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(streamResponse([
        { type: 'session', session_id: 7, user_message_id: 10 },
        { type: 'error', error: "Server error '502 Bad Gateway'" },
      ]))
      .mockResolvedValueOnce(streamResponse([
        { type: 'answer', content: 'Jetzt klappt es', agent_steps: [] },
        { type: 'message_saved', message_id: 11 },
      ]));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useControllerHarness({ activeSessionId: 7, currentMessage: 'Suche ein offenes Issue' }));

    await act(async () => { await result.current.controller.handleSendChat(); });
    expect(result.current.chatMessages[0].id).toBe(10);
    expect(result.current.chatMessages[1].metadata?.failed).toBe(true);

    await act(async () => { await result.current.controller.handleRetryMessage(1); });

    const body = JSON.parse(fetchMock.mock.calls[1][1].body);
    expect(body).toMatchObject({ rerun_of_question_id: 10, message: 'Suche ein offenes Issue' });
    expect(body.retry_of_message_id).toBeUndefined();
    expect(result.current.chatMessages).toHaveLength(2);
    expect(result.current.chatMessages[1]).toMatchObject({ id: 11, content: 'Jetzt klappt es' });
  });

  it('collects live reasoning and compaction as steps before the answer', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      { type: 'history_compacted', messages: 6, status: 'running' },
      { type: 'history_compacted', messages: 6, status: 'ok' },
      { type: 'reasoning_chunk', turn: 0, content: 'Ich ' },
      { type: 'reasoning_chunk', turn: 0, content: 'prüfe' },
    ])));
    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Frage' }));

    await act(async () => { await result.current.controller.handleSendChat(); });

    expect(result.current.chatMessages[1].metadata?.agent_steps).toEqual([
      { type: 'history_compacted', messages: 6, status: 'ok' },
      { type: 'reasoning', turn: 0, content: 'Ich prüfe' },
    ]);
  });

  it('opens long sessions with the latest page and prepends older pages on request', async () => {
    const page = vi.spyOn(api, 'getChatMessagesPage')
      .mockResolvedValueOnce(axiosResponse({ messages: [
        { id: 30, role: 'user', content: 'Neu', metadata_json: {} },
        { id: 31, role: 'assistant', content: 'Antwort neu', sources_json: [] },
      ], has_more: true }) as never)
      .mockResolvedValueOnce(axiosResponse({ messages: [
        { id: 1, role: 'user', content: '0 Wer bist du ?', metadata_json: {} },
        { id: 2, role: 'assistant', content: 'Codena', sources_json: [] },
      ], has_more: false }) as never);
    const { result } = renderHook(() => useControllerHarness());

    await act(async () => { await result.current.controller.handleSessionSelect({ id: 4, uuid: 'd', title: 'D' } as ChatSession); });
    expect(result.current.controller.chatControls.olderMessages.hasMore).toBe(true);
    expect(result.current.chatMessages.map(message => message.content)).toEqual(['Neu', 'Antwort neu']);

    await act(async () => { await result.current.controller.chatControls.olderMessages.load(); });

    expect(page).toHaveBeenLastCalledWith(4, { limit: 40, before_id: 30 });
    expect(result.current.chatMessages.map(message => message.content)).toEqual(['Wer bist du ?', 'Codena', 'Neu', 'Antwort neu']);
    expect(result.current.controller.chatControls.olderMessages.hasMore).toBe(false);
  });

  it('keeps earlier answer versions and loads follow-up suggestions after saving', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(streamResponse([
      { type: 'answer', content: 'Neu', agent_steps: [] },
      { type: 'message_saved', message_id: 20, versions: [{ content: 'Alt', sources: [] }] },
    ])));
    const suggestions = vi.spyOn(api, 'getChatSuggestions')
      .mockResolvedValue(axiosResponse({ suggestions: ['Wer ruft es auf?'] }) as never);
    const { result } = renderHook(() => useControllerHarness({
      activeSessionId: 7,
      chatMessages: [{ id: 10, role: 'user', content: 'Frage' }, { id: 20, role: 'assistant', content: 'Alt' }],
    }));

    await act(async () => { await result.current.controller.handleRetryMessage(1); });

    expect(suggestions).toHaveBeenCalledWith(20, undefined);
    expect(result.current.chatMessages[1].metadata?.versions).toEqual([{ content: 'Alt', sources: [] }]);
    expect(result.current.chatMessages[1].metadata?.suggestions).toEqual(['Wer ruft es auf?']);
  });

  it('stops a running answer on request without an error toast', async () => {
    const stream = controllableStream();
    const fetchMock = vi.fn().mockResolvedValue(stream.response);
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Frage' }));

    let sending: Promise<void> = Promise.resolve();
    await act(async () => { sending = result.current.controller.handleSendChat(); });
    await act(async () => { stream.push({ type: 'session', session_id: 3, user_message_id: 41 }); });
    await act(async () => { stream.push({ type: 'content_chunk', content: 'Teil' }); });
    act(() => { result.current.controller.chatControls.stop(); });
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    await act(async () => { stream.end(); await sending; });

    expect(result.current.chatMessages[0].id).toBe(41);
    expect(result.current.chatMessages[1].content).toBe('Teil\n\n_chatView.answerStopped_');
    expect(result.current.showToast).not.toHaveBeenCalledWith('page.toast.aiQueryFailed', 'error', expect.anything());
    expect(result.current.isLoading).toBe(false);
  });

  it('edits the last question and replaces its answer', async () => {
    const fetchMock = vi.fn().mockResolvedValue(streamResponse([
      { type: 'answer', content: 'Neue Antwort', agent_steps: [] },
      { type: 'message_saved', message_id: 21 },
    ]));
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useControllerHarness({
      activeSessionId: 7,
      chatMessages: [
        { id: 10, role: 'user', content: 'Alte Frage', metadata: { chat_mode: 'evidence' } },
        { id: 20, role: 'assistant', content: 'Alte Antwort' },
      ],
    }));

    await act(async () => { await result.current.controller.chatControls.editLast('Neue Frage'); });

    const request = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(request).toMatchObject({ message: 'Neue Frage', edit_of_message_id: 10, session_id: 7 });
    expect(request.retry_of_message_id).toBeUndefined();
    expect(result.current.chatMessages.map(message => message.content)).toEqual(['Neue Frage', 'Neue Antwort']);
  });

  it('stops a running answer from writing into the chat that replaced it', async () => {
    const stream = controllableStream();
    const fetchMock = vi.fn().mockResolvedValue(stream.response);
    vi.stubGlobal('fetch', fetchMock);
    const { result } = renderHook(() => useControllerHarness({ currentMessage: 'Erste Frage' }));

    let sending: Promise<void> = Promise.resolve();
    await act(async () => { sending = result.current.controller.handleSendChat(); });
    await act(async () => { stream.push({ type: 'content_chunk', content: 'alt-1' }); });
    expect(result.current.chatMessages[1].content).toBe('alt-1');

    // Neuer Chat (z. B. Projektwechsel): an derselben Stelle steht wieder eine Antwort.
    act(() => {
      result.current.controller.invalidateChat();
      result.current.setChatMessages([
        { role: 'user', content: 'Neue Frage' },
        { role: 'assistant', content: '', sources: [], metadata: {} },
      ]);
    });
    expect(fetchMock.mock.calls[0][1].signal.aborted).toBe(true);
    expect(result.current.isLoading).toBe(false);

    await act(async () => { stream.push({ type: 'content_chunk', content: 'alt-2' }); });
    await act(async () => { stream.push({ type: 'answer', content: 'alte Antwort', agent_steps: [] }); });
    await act(async () => { stream.end(); await sending; });
    expect(result.current.chatMessages[1].content).toBe('');
    expect(result.current.showToast).not.toHaveBeenCalled();
  });

  it('shows the session chosen last when an earlier session loads late', async () => {
    let releaseA: (value: unknown) => void = () => {};
    vi.spyOn(api, 'getChatMessagesPage')
      .mockImplementationOnce(() => new Promise(resolve => { releaseA = resolve; }) as never)
      .mockResolvedValueOnce(axiosResponse({ messages: [{ role: 'user', content: 'aus B' }], has_more: false }) as never);
    const { result } = renderHook(() => useControllerHarness());

    let first: Promise<void> = Promise.resolve();
    act(() => { first = result.current.controller.handleSessionSelect({ id: 1, uuid: 'a', title: 'A' } as ChatSession); });
    await act(async () => { await result.current.controller.handleSessionSelect({ id: 2, uuid: 'b', title: 'B' } as ChatSession); });
    await act(async () => { releaseA(axiosResponse({ messages: [{ role: 'user', content: 'aus A' }], has_more: false })); await first; });

    expect(result.current.activeSessionId).toBe(2);
    expect(result.current.chatMessages.map(message => message.content)).toEqual(['aus B']);
  });
});

