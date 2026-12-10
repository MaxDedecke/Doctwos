import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { AgentSteps } from './AgentSteps';

vi.mock('@/lib/i18n/LanguageContext', () => ({
  useLanguage: () => ({
    t: (key: string, vars?: Record<string, unknown>) => vars ? `${key}:${JSON.stringify(vars)}` : key,
    language: 'de',
  }),
}));

describe('AgentSteps', () => {
  it('uses the Codena sans font for a thought instead of the browser serif fallback', () => {
    render(<AgentSteps steps={[{ type: 'thought', content: 'Ich prüfe den Ablauf.' }]} theme="dark" />);

    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));

    expect(screen.getByText('Ich prüfe den Ablauf.').parentElement?.className).toContain('font-sans');
    expect(screen.getByText('Ich prüfe den Ablauf.').parentElement?.className).not.toContain('font-serif');
  });

  it('marks a failed tool, shows its duration and counts it in the header', () => {
    render(<AgentSteps theme="dark" steps={[
      { type: 'tool_call', name: 'search_knowledge', arguments: {}, id: 'c1' },
      { type: 'tool_result', name: 'search_knowledge', result: '{"error":"x"}', id: 'c1', status: 'error', duration_ms: 1530 },
    ]} />);

    expect(screen.getByText('agentSteps.toolsFailed:{"count":1}')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));
    expect(screen.getByText('agentSteps.toolFailed')).toBeTruthy();
    expect(screen.getByText('1,5 s')).toBeTruthy();
  });

  it('shows a call without result as running while live and as aborted afterwards', () => {
    const steps = [{ type: 'tool_call' as const, name: 'trace_call_flow', arguments: {}, id: 'c1' }];
    const { unmount } = render(<AgentSteps theme="light" steps={steps} isLive />);
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));
    expect(screen.getByText('agentSteps.toolRunning')).toBeTruthy();
    unmount();

    render(<AgentSteps theme="light" steps={steps} isLive={false} />);
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));
    expect(screen.getByText('agentSteps.toolAborted')).toBeTruthy();
  });

  it('lists what the server trimmed to fit the context window', () => {
    render(<AgentSteps theme="dark" steps={[{ type: 'context_trimmed', turn: 1, parts: ['history', 'tool_results'] }]} />);

    expect(screen.getByText('agentSteps.contextTrimmed:{"count":1}')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));
    expect(screen.getByText(/agentSteps\.contextTrimmedStep/).textContent)
      .toContain('agentSteps.trimPart.history, agentSteps.trimPart.tool_results');
  });

  it('shows provider reasoning shortened, with the rest on request', () => {
    const content = 'a'.repeat(700);
    render(<AgentSteps theme="dark" steps={[{ type: 'reasoning', turn: 0, content }]} />);
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));

    expect(screen.getByText('agentSteps.reasoningTitle')).toBeTruthy();
    expect(screen.getByText(`${'a'.repeat(600)} …`)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'agentSteps.showMore' }));
    expect(screen.getByText(content)).toBeTruthy();
  });

  it('tells how much older history was summarized', () => {
    render(<AgentSteps theme="light" steps={[{ type: 'history_compacted', messages: 8, status: 'failed' }]} />);
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));

    expect(screen.getByText('agentSteps.compaction.failed:{"count":8}')).toBeTruthy();
  });

  it('says how much of a trimmed attachment the model saw', () => {
    render(<AgentSteps theme="dark" steps={[{ type: 'context_trimmed', turn: 0, parts: ['attachments'], attachments: [{ name: 'bench.html', shown: 8600, total: 52322 }] }]} />);
    fireEvent.click(screen.getByRole('button', { name: /agentSteps\.showThoughts/ }));

    expect(screen.getByText(/agentSteps\.attachmentTrimmed/).textContent).toContain('"percent":16');
  });

  it('zeigt eingeklappt nur eine dünne Zeile mit Zusammenfassung, ohne Kartenrahmen', () => {
    const { container } = render(<AgentSteps theme="dark" steps={[
      { type: 'tool_call', name: 'read_file', arguments: { file_path: 'app/cbl/A.cbl' }, id: 'c1' },
      { type: 'tool_result', name: 'read_file', result: 'x', id: 'c1' },
    ]} />);
    const toggle = screen.getByRole('button', { name: /agentSteps\.showThoughts/ });
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(toggle.textContent).toContain('agentSteps.toolCountOne:{"count":1}');
    expect(toggle.textContent).toContain('agentSteps.stepCount:{"count":2}');
    expect(container.firstElementChild?.className).not.toContain('border');
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
  });

  it('zeigt live statt der Zusammenfassung den aktuellen Schritt', () => {
    render(<AgentSteps theme="dark" isLive steps={[{ type: 'tool_call', name: 'read_file', arguments: { file_path: 'app/cbl/A.cbl' }, id: 'c1' }]} />);
    const toggle = screen.getByRole('button', { name: /agentSteps\.showThoughts/ });
    expect(toggle.textContent).toContain('agentSteps.live.toolWithHint');
    expect(toggle.textContent).toContain('app/cbl/A.cbl');
    expect(toggle.textContent).not.toContain('agentSteps.stepCount');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
  });
});
