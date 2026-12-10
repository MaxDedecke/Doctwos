import { act, fireEvent, render as rtlRender, screen } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import { getMermaidRenderConfig, MERMAID_FAILURE_GRACE_MS, MermaidDiagram, repairMermaidSource } from './MermaidDiagram';

const mermaidMock = vi.hoisted(() => ({
  initialize: vi.fn(),
  render: vi.fn(),
}));
vi.mock('mermaid', () => ({ default: mermaidMock }));
const GOOD_SVG = '<svg viewBox="0 0 100 50"><foreignObject><div xmlns="http://www.w3.org/1999/xhtml">Flow</div></foreignObject></svg>';

const render = (ui: React.ReactElement) => rtlRender(<LanguageProvider>{ui}</LanguageProvider>);

describe('MermaidDiagram', () => {
  afterEach(() => { vi.clearAllMocks(); vi.useRealTimers(); });
  const drawsFine = () => mermaidMock.render.mockResolvedValue({ svg: GOOD_SVG });

  it('opens the compact chat diagram in a browser top-layer dialog and closes it with Escape', () => {
    drawsFine();
    render(<MermaidDiagram code="flowchart TD\nA --> B" theme="dark" />);

    fireEvent.click(screen.getByRole('button', { name: 'Diagramm vergrößern' }));

    // jsdom does not implement showModal(), therefore the closed native
    // dialog is not represented in its accessibility tree yet.
    const dialog = document.querySelector<HTMLDialogElement>('dialog[aria-label="Diagramm in Großansicht"]');
    if (!dialog) throw new Error('Mermaid dialog was not rendered');
    expect(dialog.parentElement).toBe(document.body);
    expect(dialog.tagName).toBe('DIALOG');
    expect(dialog.className).toContain('z-[3000]');
    expect(screen.getByText('Diagramm')).toBeTruthy();

    // Browser Escape dispatches the cancellable `cancel` event on a modal
    // dialog; jsdom does not implement showModal(), so dispatch it directly.
    fireEvent(dialog, new Event('cancel', { bubbles: true, cancelable: true }));

    expect(document.querySelector('dialog[aria-label="Diagramm in Großansicht"]')).toBeNull();
  });

  it('zeigt den Quelltext, wenn sich das Diagramm nicht zeichnen lässt, aber erst nach der Schonfrist', async () => {
    vi.useFakeTimers();
    mermaidMock.render.mockRejectedValue(new Error('Parse error'));
    render(<MermaidDiagram code={'flowchart TD\nA[(kaputt --> B'} theme="dark" fallback={<pre data-testid="quelltext">flowchart TD</pre>} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(MERMAID_FAILURE_GRACE_MS - 100); });
    expect(screen.queryByTestId('quelltext')).toBeNull();
    await act(async () => { await vi.advanceTimersByTimeAsync(200); });
    expect(screen.getByTestId('quelltext')).toBeTruthy();
    expect(screen.getByText(/ließ sich nicht darstellen/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Diagramm vergrößern' })).toBeNull();
  });

  it('zeigt keinen Fehler, wenn ein unvollständiger Block vor Ablauf der Frist weiterwächst', async () => {
    vi.useFakeTimers();
    mermaidMock.render.mockRejectedValueOnce(new Error('Parse error')).mockResolvedValue({ svg: GOOD_SVG });
    const { rerender } = render(<MermaidDiagram key="a" code={'flowchart TD\nA -->'} theme="dark" fallback={<pre data-testid="quelltext" />} />);
    await act(async () => { await vi.advanceTimersByTimeAsync(300); });
    rerender(<LanguageProvider><MermaidDiagram key="b" code={'flowchart TD\nA --> B'} theme="dark" fallback={<pre data-testid="quelltext" />} /></LanguageProvider>);
    await act(async () => { await vi.advanceTimersByTimeAsync(MERMAID_FAILURE_GRACE_MS * 2); });
    expect(screen.queryByTestId('quelltext')).toBeNull();
    expect(document.querySelector('svg')).toBeTruthy();
  });

  it('disables Mermaid HTML labels globally so flowchart labels use native SVG text', () => {
    expect(getMermaidRenderConfig('dark')).toMatchObject({
      theme: 'dark',
      securityLevel: 'strict',
      htmlLabels: false,
      suppressErrorRendering: true,
    });
  });

  it('removes the claim marker that older answers appended to edge lines', () => {
    const broken = 'flowchart TD\n  a -->|CALLS| b (Beziehung nicht im Index belegt)\n  c -->|CALLS| d (Beziehung nicht im Index belegt) (Beziehung nicht im Index belegt)\n  e -->|READS| f (im Quelltext belegt, keine Index-Kante)\n  g -->|CALLS| h (Beziehung nicht belegt)';
    expect(repairMermaidSource(broken)).toBe('flowchart TD\n  a -->|CALLS| b\n  c -->|CALLS| d\n  e -->|READS| f\n  g -->|CALLS| h');
    expect(repairMermaidSource('flowchart TD\n  a --> b')).toBe('flowchart TD\n  a --> b');
  });
});
