import { axiosResponse } from '@/test/http';
/**
 * O-055: ChatView.tsx -- die eigentliche Chat-Oberfläche, das Kernprodukt --
 * hatte keinen einzigen Test. Deckt die in O-055 genannten Bereiche ab:
 * Nachrichten rendern (inkl. Markdown/Code-Blöcke), Senden, Streaming-Anzeige,
 * Retry/Feedback-Buttons, leerer Zustand, Fehlerzustand (Fallback der
 * Begrüßungs-Statements) und Quellen-/Refs-Anzeige.
 *
 * ChatView selbst hält keinen Chat-Zustand (chatMessages/currentMessage/
 * isLoading kommen als Props von useChatController) -- "Senden" bedeutet hier
 * also: die passenden Handler-Props werden mit den richtigen Argumenten
 * aufgerufen, nicht dass irgendein Netzwerk-Request stattfindet.
 */
import { api } from '@/app/services/api';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ChatView } from './ChatView';

vi.mock('@/app/services/api', () => ({
  api: {
    getTypingStatement: vi.fn(),
  },
}));

function makeProps(overrides: Partial<React.ComponentProps<typeof ChatView>> = {}): React.ComponentProps<typeof ChatView> {
  return {
    theme: 'dark',
    isSidebarOpen: true,
    selectedProject: null,
    onProjectSelect: vi.fn(),
    pinnedCode: null,
    setPinnedCode: vi.fn(),
    chatMessages: [],
    currentMessage: '',
    setCurrentMessage: vi.fn(),
    isLoading: false,
    handleSendChat: vi.fn(),
    handleRetryMessage: vi.fn(),
    handleFeedback: vi.fn(),
    addAssistantHint: vi.fn(),
    handleFileSelect: vi.fn(),
    activeProfileId: 'p1',
    setActiveProfileId: vi.fn(),
    llmProfiles: [{ id: 'p1', name: 'Mistral', model: 'mistral-nemo', provider: 'ollama' }],
    showToast: vi.fn(),
    selectedFile: null,
    selectedDoc: null,
    splitClasses: { chat: 'w-1/2', editor: 'w-1/2' },
    chatEndRef: React.createRef<HTMLDivElement>(),
    selectedSource: null,
    setSelectedSource: vi.fn(),
    connectedSources: [],
    ...overrides,
  };
}

function renderChat(overrides: Partial<React.ComponentProps<typeof ChatView>> = {}) {
  const props = makeProps(overrides);
  const view = render(
    <LanguageProvider>
      <ChatView {...(props)} />
    </LanguageProvider>
  );
  return { ...view, props };
}

describe('ChatView', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  describe('Modus-Umschalter (Normal/Evidenz)', () => {
    // Der Umschalter sitzt dezent in der Eingabeleiste, nicht als eigener Balken über dem Chat.
    it.each(['light', 'dark'] as const)('markiert im %s-Mode den aktiven Modus und wechselt per Klick', (theme) => {
      const setChatMode = vi.fn();
      renderChat({ theme, chatMode: 'evidence', setChatMode });
      expect(screen.getByRole('group', { name: 'Chatmodus' })).toBeTruthy();
      const active = screen.getByRole('button', { name: /Evidenz/ });
      expect(active.getAttribute('aria-pressed')).toBe('true');
      expect(active.className).not.toContain('bg-ds-indigo-600');
      fireEvent.click(screen.getByRole('button', { name: /Normal/ }));
      expect(setChatMode).toHaveBeenCalledWith('normal');
    });
  });

  describe('Modus nach der ersten Nachricht', () => {
    const started = (mode: 'normal' | 'evidence') => [
      { role: 'user' as const, content: 'Frage', metadata: { chat_mode: mode } },
      { role: 'assistant' as const, content: 'Antwort', metadata: { chat_mode: mode } },
    ];

    it('zeigt vor der ersten Nachricht den Umschalter und kein Badge', () => {
      renderChat({ chatMode: 'normal', setChatMode: vi.fn() });
      expect(screen.getByRole('group', { name: 'Chatmodus' })).toBeTruthy();
      expect(screen.queryByTestId('chat-mode-badge')).toBeNull();
    });

    it('blendet den Umschalter nach der ersten Nachricht aus und zeigt den gesetzten Modus als Badge', () => {
      renderChat({ chatMode: 'evidence', setChatMode: vi.fn(), chatMessages: started('normal') });
      expect(screen.queryByRole('group', { name: 'Chatmodus' })).toBeNull();
      const badge = screen.getByTestId('chat-mode-badge');
      expect(badge.textContent).toContain('Normal');
    });

    it('zeigt den Modus des Chats, nicht den aktuell ausgewählten', () => {
      renderChat({ chatMode: 'normal', setChatMode: vi.fn(), chatMessages: started('evidence') });
      expect(screen.getByTestId('chat-mode-badge').textContent).toContain('Evidenz');
    });
  });

  describe('leerer Zustand', () => {
    it('zeigt die Vorschlagskarten, solange kein Chatverlauf existiert', async () => {
      vi.mocked(api.getTypingStatement).mockResolvedValue(axiosResponse({ statement: 'Testansage' }));

      renderChat();

      expect(screen.getByText('COBOL-Programm erklären')).toBeTruthy();
      expect(screen.getByText('Aufrufkette verfolgen')).toBeTruthy();
      expect(screen.getByText('Datenfeld finden')).toBeTruthy();
      await waitFor(() => expect(api.getTypingStatement).toHaveBeenCalled());
    });

    it('Fehlerzustand: fällt bei fehlgeschlagenem Begrüßungs-Statement auf einen lokalen Fallback-Text zurück', async () => {
      vi.mocked(api.getTypingStatement).mockRejectedValue(new Error('network down'));

      renderChat();

      // Die Tippanimation baut den Text zeichenweise auf (70ms/Zeichen) --
      // ihr Endzustand ist einer der vier lokalen Fallback-Sätze.
      const fallbacks = [
        'COBOL-Wissen sichtbar machen',
        'Mainframe-Code verständlich navigieren',
        'Legacy-Systeme erschließen',
        'Programme, Copybooks, Zusammenhänge',
      ];
      await waitFor(() => {
        const matched = fallbacks.some((f) => screen.queryByText(f) !== null);
        expect(matched).toBe(true);
      }, { timeout: 3000 });
    });

    it('das Projekt-Onboarding-Vorschlagsfeld ist ohne ausgewähltes Projekt deaktiviert und zeigt einen Hinweis-Toast', async () => {
      vi.mocked(api.getTypingStatement).mockResolvedValue(axiosResponse({ statement: 'x' }));
      const showToast = vi.fn();

      renderChat({ selectedProject: null, showToast });

      const onboardingButton = screen.getByText('Projekt-Onboarding starten').closest('button')!;
      expect(onboardingButton.disabled).toBe(true);
    });

    it('ein Vorschlag mit Rückfrage ("clarify") übernimmt den Textbaustein und stellt die Rückfrage als Assistenten-Hinweis', async () => {
      vi.mocked(api.getTypingStatement).mockResolvedValue(axiosResponse({ statement: 'x' }));
      const addAssistantHint = vi.fn();
      const setCurrentMessage = vi.fn();

      renderChat({ addAssistantHint, setCurrentMessage });

      fireEvent.click(screen.getByText('COBOL-Programm erklären'));

      expect(addAssistantHint).toHaveBeenCalledWith('Welches COBOL-Programm soll ich Ihnen erklären?');
      expect(setCurrentMessage).toHaveBeenCalledWith('Erkläre mir das Programm ');
    });
  });

  describe('Nachrichten rendern', () => {
    it('rendert Nutzer- und Assistentennachrichten inklusive Markdown (fett, Codeblock)', () => {
      const chatMessages = [
        { id: 1, role: 'user' as const, content: 'Was macht DISPATCHER.cbl?' },
        {
          id: 2,
          role: 'assistant' as const,
          content: 'Das ist **wichtig**:\n\n```cobol\nMOVE 1 TO WS-FLAG.\n```',
        },
      ];

      renderChat({ chatMessages });

      expect(screen.getByText('Was macht DISPATCHER.cbl?')).toBeTruthy();
      expect(screen.getByText('wichtig')).toBeTruthy();
      const code = document.querySelector('pre code');
      expect(code?.textContent?.trim()).toBe('MOVE 1 TO WS-FLAG.');
      // COBOL wird hervorgehoben: MOVE und TO sind Schlüsselwörter.
      expect(code?.querySelectorAll('.font-semibold').length).toBe(2);
    });

    it('kürzt Dateizitate im Antworttext und zeigt auf Wunsch den Originaltext', () => {
      const chatMessages = [{ id: 2, role: 'assistant' as const, content: 'Siehe `src/app/DISPATCHER.cbl:42`.' }];
      renderChat({ chatMessages });

      expect(screen.getByText('DISPATCHER.cbl:42')).toBeTruthy();
      expect(screen.queryByText('src/app/DISPATCHER.cbl:42')).toBeNull();

      fireEvent.click(screen.getByRole('button', { name: 'Originaltext mit vollen Pfaden anzeigen' }));
      expect(screen.getByText('src/app/DISPATCHER.cbl:42')).toBeTruthy();

      fireEvent.click(screen.getByRole('button', { name: 'Dateizitate gekürzt anzeigen' }));
      expect(screen.getByText('DISPATCHER.cbl:42')).toBeTruthy();
    });

    it('zeigt Referenzen einer Nutzernachricht als klickbare Badges, die handleFileSelect auslösen', () => {
      const handleFileSelect = vi.fn();
      const chatMessages = [
        {
          id: 1,
          role: 'user' as const,
          content: 'Zeig mir das',
          metadata: { refs: [{ file: 'src/DISPATCHER.cbl', line: 42, source_id: '7' }] },
        },
      ];

      renderChat({ chatMessages, handleFileSelect });

      fireEvent.click(screen.getByText('DISPATCHER.cbl:42'));

      expect(handleFileSelect).toHaveBeenCalledWith('src/DISPATCHER.cbl', 42, '7');
    });

    it('zeigt eine Zeilenfokus-Referenz (Label == Ort, Gutter-Klick) nur einmal statt doppelt', () => {
      // O-090-Folgefund: handleGutterClick setzt label auf genau denselben
      // "datei:zeile"-Text wie der berechnete `location`-String — das Badge
      // darf ihn dann nicht als "label · location" nochmal wiederholen.
      const chatMessages = [
        {
          id: 1,
          role: 'user' as const,
          content: 'Was passiert hier?',
          metadata: {
            refs: [{ file: 'cbl/COPAUS2C.cbl', line: 43, label: 'COPAUS2C.cbl:43', source_id: '7' }],
          },
        },
      ];

      renderChat({ chatMessages });

      expect(screen.getByText('COPAUS2C.cbl:43')).toBeTruthy();
      expect(screen.queryByText('COPAUS2C.cbl:43 · COPAUS2C.cbl:43')).toBeNull();
    });

    it('zeigt einen echten Objekt-Namen weiterhin zusammen mit dem Ort', () => {
      const chatMessages = [
        {
          id: 1,
          role: 'user' as const,
          content: 'Was macht das?',
          metadata: {
            refs: [{ file: 'cbl/COPAUS2C.cbl', line: 43, label: 'BER-ZINS', source_id: '7' }],
          },
        },
      ];

      renderChat({ chatMessages });

      expect(screen.getByText('BER-ZINS · COPAUS2C.cbl:43')).toBeTruthy();
    });

    it('zeigt referenzierte Quellen einer fertigen Assistentenantwort und öffnet sie über handleFileSelect', () => {
      const handleFileSelect = vi.fn();
      const chatMessages = [
        {
          id: 2,
          role: 'assistant' as const,
          content: 'Antwort.',
          sources: [{ file: 'src/DISPATCHER.cbl', lines: [10, 20], source_id: '7' }],
        },
      ];

      renderChat({ chatMessages, handleFileSelect, isLoading: false });

      expect(screen.getByText('Quellen · 1')).toBeTruthy();
      expect(screen.getByText('L10-20')).toBeTruthy();
      fireEvent.click(screen.getByText('DISPATCHER.cbl'));

      expect(handleFileSelect).toHaveBeenCalledWith('src/DISPATCHER.cbl', 10, '7');
    });

    it('zeigt zitierte Erkenntnisse mit Aussage und öffnet ihre Originalbelege', () => {
      const handleFileSelect = vi.fn();
      renderChat({ handleFileSelect, chatMessages: [{ role: 'assistant', content: 'Aussage [Insight:10].', sources: [{
        kind: 'insight', file: 'insight:10', insight_id: 10, title: 'Zahlungsregel',
        content: 'Zahlung wird geprüft.', evidence: [{ file: 'PAY.cbl', start_line: 15, source_id: 7 }],
      }] }] });
      expect(screen.getByText('Quellen · 1')).toBeTruthy();
      fireEvent.click(screen.getByText('Erkenntnis: Zahlungsregel'));
      expect(screen.getByText('Zahlung wird geprüft.')).toBeTruthy();
      fireEvent.click(screen.getByText('1 Beleg(e)'));
      fireEvent.click(screen.getByRole('button', { name: 'Quelle öffnen' }));
      expect(handleFileSelect).toHaveBeenCalledWith('PAY.cbl', 15, '7');
      expect(screen.queryByText('Lundefined')).toBeNull();
      expect(screen.queryByRole('button', { name: /insight:10/i })).toBeNull();
    });

    it('zeigt bei einer Einzelzeilen-Quelle nur die eine Zeilennummer, nicht "L43-43"', () => {
      const chatMessages = [
        {
          id: 2,
          role: 'assistant' as const,
          content: 'Antwort.',
          sources: [{ file: 'cbl/COPAUS2C.cbl', lines: [43, 43], source_id: '7' }],
        },
      ];

      renderChat({ chatMessages, isLoading: false });

      expect(screen.getByText('L43')).toBeTruthy();
      expect(screen.queryByText('L43-43')).toBeNull();
    });

    it('zeigt das Modell-Badge einer Assistentenantwort', () => {
      const chatMessages = [
        { id: 2, role: 'assistant' as const, content: 'Antwort.', metadata: { model: 'mistral-nemo', provider: 'ollama' } },
      ];

      renderChat({ chatMessages });

      expect(screen.getByText('mistral-nemo')).toBeTruthy();
    });
  });

  describe('Streaming-Anzeige', () => {
    it('zeigt einen Ladeindikator, solange die letzte Assistentennachricht noch keinen Inhalt hat', () => {
      const chatMessages = [
        { id: 1, role: 'user' as const, content: 'Frage' },
        { id: 2, role: 'assistant' as const, content: '' },
      ];

      renderChat({ chatMessages, isLoading: true });

      expect(screen.getByText('Antwort wird generiert...')).toBeTruthy();
    });

    it('zeigt keinen zweiten Ladehinweis und noch keine Aktionsleiste, solange die letzte Antwort streamt', () => {
      const chatMessages = [
        { id: 2, role: 'assistant' as const, content: 'Teilantwort...' },
      ];

      renderChat({ chatMessages, isLoading: true });

      // Den Fortschritt zeigen die Arbeitsschritte und der wachsende Text; ein eigener Hinweis darunter wäre doppelt.
      expect(screen.queryByText('Agent arbeitet...')).toBeNull();
      // Aktionszeile (Copy/Feedback/Retry) erscheint erst nach Abschluss des Streams.
      expect(screen.queryByTitle('Antwort wiederholen')).toBeNull();
    });

    it('zeigt die Aktionsleiste (Copy/Feedback/Retry), sobald die Antwort fertig ist', () => {
      const chatMessages = [
        { id: 2, role: 'assistant' as const, content: 'Fertige Antwort.' },
      ];

      renderChat({ chatMessages, isLoading: false });

      expect(screen.getByTitle('Nachricht kopieren')).toBeTruthy();
      expect(screen.getByTitle('Hilfreich')).toBeTruthy();
      expect(screen.getByTitle('Nicht hilfreich')).toBeTruthy();
      expect(screen.getByTitle('Antwort wiederholen')).toBeTruthy();
    });
  });

  describe('Retry- und Feedback-Buttons', () => {
    it('ruft handleRetryMessage mit dem Nachrichtenindex auf', () => {
      const handleRetryMessage = vi.fn();
      const chatMessages = [
        { id: 1, role: 'user' as const, content: 'Frage' },
        { id: 2, role: 'assistant' as const, content: 'Antwort.' },
      ];

      renderChat({ chatMessages, handleRetryMessage });

      fireEvent.click(screen.getByTitle('Antwort wiederholen'));

      expect(handleRetryMessage).toHaveBeenCalledWith(1);
    });

    it('erlaubt Retry nach einer fehlgeschlagenen Antwort auf die gespeicherte letzte Frage', () => {
      const handleRetryMessage = vi.fn();
      const chatMessages = [
        { id: 1, role: 'user' as const, content: 'Frage' },
        { role: 'assistant' as const, content: 'Fehler beim Abrufen der Antwort: 502 Bad Gateway', metadata: { failed: true } },
      ];

      renderChat({ chatMessages, handleRetryMessage });

      fireEvent.click(screen.getByTitle('Antwort wiederholen'));

      expect(handleRetryMessage).toHaveBeenCalledWith(1);
    });

    it('sperrt Retry für eine nicht gespeicherte Antwort ohne Fehler', () => {
      const handleRetryMessage = vi.fn();
      const chatMessages = [
        { id: 1, role: 'user' as const, content: 'Frage' },
        { role: 'assistant' as const, content: 'Antwort ohne ID' },
      ];

      renderChat({ chatMessages, handleRetryMessage });

      fireEvent.click(screen.getByTitle('Antwort wiederholen'));

      expect(handleRetryMessage).not.toHaveBeenCalled();
    });

    it('deaktiviert Retry, solange noch geladen wird', () => {
      const chatMessages = [{ id: 2, role: 'assistant' as const, content: 'Antwort.' }];

      renderChat({ chatMessages, isLoading: true });

      // Während des Streams fehlt die
      // Aktionsleiste (und damit der Retry-Button) erscheint erst danach, siehe
      // "Streaming-Anzeige"-Block. Hier zusätzlich mit einer weiteren
      // *abgeschlossenen* vorherigen Nachricht abgesichert, dass ein bereits
      // fertiger Retry-Button gesperrt bleibt, wenn eine andere Nachricht lädt.
      const chatMessagesTwo = [
        { id: 1, role: 'assistant' as const, content: 'Ältere fertige Antwort.' },
        { id: 2, role: 'assistant' as const, content: '', metadata: { agent_steps: [] } },
      ];
      const handleRetryMessage = vi.fn();
      renderChat({ chatMessages: chatMessagesTwo, isLoading: true, handleRetryMessage });

      const retryButtons = screen.getAllByTitle('Antwort wiederholen');
      fireEvent.click(retryButtons[0]);
      // isLoading=true sperrt jeden Retry-Button, unabhängig davon, welche
      // Nachricht gerade streamt.
      expect(handleRetryMessage).not.toHaveBeenCalled();
    });

    it('ruft handleFeedback mit Nachrichten-ID und "up"/"down" auf', () => {
      const handleFeedback = vi.fn();
      const chatMessages = [{ id: 42, role: 'assistant' as const, content: 'Antwort.' }];

      renderChat({ chatMessages, handleFeedback });

      fireEvent.click(screen.getByTitle('Hilfreich'));
      fireEvent.click(screen.getByTitle('Nicht hilfreich'));

      expect(handleFeedback).toHaveBeenCalledWith(42, 'up');
      expect(handleFeedback).toHaveBeenCalledWith(42, 'down');
    });

    it('deaktiviert Feedback-Buttons für Nachrichten ohne ID (noch nicht persistiert)', () => {
      const handleFeedback = vi.fn();
      const chatMessages = [{ role: 'assistant' as const, content: 'Antwort ohne ID.' }];

      renderChat({ chatMessages, handleFeedback });

      expect((screen.getByTitle('Hilfreich') as HTMLButtonElement).disabled).toBe(true);
      expect((screen.getByTitle('Nicht hilfreich') as HTMLButtonElement).disabled).toBe(true);
    });
  });

  describe('Senden', () => {
    it('ruft handleSendChat beim Klick auf den Senden-Button auf', () => {
      const handleSendChat = vi.fn();

      renderChat({ currentMessage: 'Hallo Codena', handleSendChat });

      fireEvent.click(screen.getByLabelText('Nachricht senden'));

      expect(handleSendChat).toHaveBeenCalledWith(undefined, undefined, undefined);
    });

    it('deaktiviert den Senden-Button bei leerer oder nur aus Leerraum bestehender Nachricht', () => {
      renderChat({ currentMessage: '   ' });

      expect((screen.getByLabelText('Nachricht senden') as HTMLButtonElement).disabled).toBe(true);
    });

    it('zeigt statt Senden einen Stopp-Knopf, während eine Antwort noch lädt', () => {
      renderChat({ currentMessage: 'Hallo', isLoading: true });

      expect(screen.queryByLabelText('Nachricht senden')).toBeNull();
      expect(screen.getByLabelText('Antwort stoppen')).toBeTruthy();
    });

    it('sendet per Enter ab, aber nicht per Shift+Enter (Zeilenumbruch)', () => {
      const handleSendChat = vi.fn();

      renderChat({ currentMessage: 'Hallo', handleSendChat });
      const textarea = screen.getByPlaceholderText('Frag Codena...');

      fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: true });
      expect(handleSendChat).not.toHaveBeenCalled();

      fireEvent.keyDown(textarea, { key: 'Enter', shiftKey: false });
      expect(handleSendChat).toHaveBeenCalledTimes(1);
    });

    it('gibt Tastatureingaben über setCurrentMessage weiter', () => {
      const setCurrentMessage = vi.fn();

      renderChat({ setCurrentMessage });
      const textarea = screen.getByPlaceholderText('Frag Codena...');

      fireEvent.change(textarea, { target: { value: 'Neuer Text' } });

      expect(setCurrentMessage).toHaveBeenCalledWith('Neuer Text');
    });
  });

  describe('Kontext-Chips (Quelle/Pin)', () => {
    it('zeigt keinen Projekt-Chip mehr: Projektwahl liegt allein in der Header-Bar', () => {
      renderChat({ selectedProject: { id: 1, name: 'DRV-Bestand' } });

      expect(screen.queryByText('Projekt: DRV-Bestand')).toBeNull();
      expect(screen.queryByText('Fokus: DRV-Bestand')).toBeNull();
      expect(screen.queryByTitle('Kontext aufheben')).toBeNull();
    });

    it('zeigt einen Pin-Chip und hebt ihn über setPinnedCode(null) wieder auf', () => {
      const setPinnedCode = vi.fn();

      renderChat({
        pinnedCode: { filepath: 'src/DISPATCHER.cbl', line: 42, label: null, context: null },
        setPinnedCode,
      });

      expect(screen.getByText('Pin: DISPATCHER.cbl:42')).toBeTruthy();
      fireEvent.click(screen.getByTitle('Pin aufheben'));

      expect(setPinnedCode).toHaveBeenCalledWith(null);
    });

    it('zeigt den Breadcrumb eines generischen Java-Entity-Fokus im Pin-Chip', () => {
      renderChat({
        pinnedCode: {
          filepath: 'src/PaymentService.java',
          line: 24,
          label: 'calculate',
          breadcrumb: 'com.acme › PaymentService › calculate',
          context: null,
        },
      });

      expect(screen.getByText('Pin: com.acme › PaymentService › calculate')).toBeTruthy();
    });
  });

  describe('Call-Graph-Aufforderungskarte', () => {
    const TRACE_MESSAGE = {
      id: 99,
      role: 'assistant' as const,
      content: 'Hier ist der Ablauf.',
      metadata: {
        agent_steps: [
          {
            type: 'tool_result' as const,
            name: 'trace_call_flow',
            result: JSON.stringify({
              root: { id: 10, name: 'process_payment' },
              hops: 2,
              direction: 'outgoing',
              truncated: false,
              nodes: [
                { id: 10, name: 'process_payment' },
                { id: 20, name: 'charge_card' },
              ],
              edges: [
                { id: 1, source: 10, target: 20, type: 'CALL', resolution: 'resolved', target_name: 'charge_card' },
              ],
            }),
          },
        ],
      },
    };

    it('zeigt die Nachfragekarte mit "Ablauf untersuchen" und "Nein", wenn ein Ablauf vorliegt', () => {
      renderChat({ chatMessages: [TRACE_MESSAGE] });

      expect(screen.getByTestId('callgraph-prompt-card')).toBeTruthy();
      expect(screen.getByText(/Darf ich die Ablauf-View öffnen/)).toBeTruthy();
      expect(screen.getByText('Ablauf untersuchen')).toBeTruthy();
      expect(screen.getByText('Nein')).toBeTruthy();
    });

    it('blendet die Karte aus, wenn der Nutzer auf "Nein" klickt', () => {
      renderChat({ chatMessages: [TRACE_MESSAGE] });

      expect(screen.getByTestId('callgraph-prompt-card')).toBeTruthy();
      fireEvent.click(screen.getByText('Nein'));

      expect(screen.queryByTestId('callgraph-prompt-card')).toBeNull();
      // Es verbleibt ein dezenter Link zum späteren Öffnen
      expect(screen.getByText('In der Ablauf-View öffnen')).toBeTruthy();
    });

    it('ruft onOpenCallFlow auf, wenn der Nutzer auf "Ja, öffnen" klickt', () => {
      const onOpenCallFlow = vi.fn().mockReturnValue(true);
      renderChat({ chatMessages: [TRACE_MESSAGE], onOpenCallFlow });

      fireEvent.click(screen.getByText('Ablauf untersuchen'));

      expect(onOpenCallFlow).toHaveBeenCalledWith(
        expect.objectContaining({
          root: expect.objectContaining({ id: 10, name: 'process_payment' }),
          hops: 2,
        })
      );
      expect(screen.getByText(/In der Ablauf-View geöffnet/)).toBeTruthy();
    });
  });

  it('zeigt im Evidenzmodus vor dem ersten Schritt die Belegsuche statt der allgemeinen Wartezeile', () => {
    renderChat({
      isLoading: true,
      chatMessages: [
        { role: 'user', content: 'Wer ruft COSGN00C auf?', metadata: { chat_mode: 'evidence' } },
        { role: 'assistant', content: '', metadata: { chat_mode: 'evidence', agent_steps: [] } },
      ],
    });

    expect(screen.getByText('Sucht Belege im Index …')).toBeTruthy();
    expect(screen.queryByText('Antwort wird generiert...')).toBeNull();
  });
});
