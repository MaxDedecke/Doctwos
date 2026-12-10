import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/app/services/api';
import { axiosResponse } from '@/test/http';
import { ChatSourceList, VISIBLE_SOURCES } from './ChatSourceList';

vi.mock('@/lib/i18n/LanguageContext', () => ({
  useLanguage: () => ({ t: (key: string, vars?: Record<string, unknown>) => (vars ? `${key}:${JSON.stringify(vars)}` : key), language: 'de' }),
}));

const files = (count: number) => Array.from({ length: count }, (_, i) => ({ file: `app/cbl/PROG${i}.cbl`, lines: [i + 1, i + 1], source_id: 7 }));

describe('ChatSourceList', () => {
  afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); });

  it('zeigt Anzahl und die ersten Quellen in einer Reihe, den Rest hinter „+N“', () => {
    render(<ChatSourceList sources={files(VISIBLE_SOURCES + 4)} theme="dark" evidence={false} onOpenFile={vi.fn()} />);
    expect(screen.getByText(`chatView.sourcesCount:{"count":${VISIBLE_SOURCES + 4}}`)).toBeTruthy();
    expect(screen.getAllByRole('button', { name: /chatView.sourceFileTitle/ })).toHaveLength(VISIBLE_SOURCES);
    const more = screen.getByRole('button', { name: 'chatView.moreSources:{"count":4}' });
    expect(more.getAttribute('aria-expanded')).toBe('false');

    fireEvent.click(more);
    expect(screen.getAllByRole('button', { name: /chatView.sourceFileTitle/ })).toHaveLength(VISIBLE_SOURCES + 4);
    expect(screen.getByRole('button', { name: 'chatView.fewerSources' }).getAttribute('aria-expanded')).toBe('true');
  });

  it('braucht bei wenigen Quellen kein Aufklappen und öffnet die Datei an der Zeile', () => {
    const onOpenFile = vi.fn();
    render(<ChatSourceList sources={files(2)} theme="light" evidence={false} onOpenFile={onOpenFile} />);
    expect(screen.queryByRole('button', { name: /moreSources/ })).toBeNull();
    fireEvent.click(document.getElementById('chat-source-link-1')!);
    expect(onOpenFile).toHaveBeenCalledWith('app/cbl/PROG1.cbl', 2, '7');
    expect(document.getElementById('chat-source-link-1')!.textContent).toContain('L2');
  });

  it('zeigt beim Überfahren den Pfad und die zitierten Zeilen', async () => {
    vi.useFakeTimers();
    vi.spyOn(api, 'getKnowledgeSourceContent').mockResolvedValue(axiosResponse({ content: 'A\nB\nC-ZEILE\nD', format: 'text' }) as never);
    render(<ChatSourceList sources={[{ file: 'app/cbl/HOVER.cbl', lines: [3, 3], source_id: 9 }]} theme="dark" evidence={false} onOpenFile={vi.fn()} />);
    fireEvent.mouseEnter(document.getElementById('chat-source-link-0')!);
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    vi.useRealTimers();
    expect((await screen.findByLabelText('pathCard.preview')).textContent).toContain('C-ZEILE');
    expect(screen.getByText('app/cbl/HOVER.cbl')).toBeTruthy();
  });

  it('zeigt Dokumentquellen mit Titel statt technischer Seiten-ID', () => {
    render(<ChatSourceList sources={[{ file: 'OPS/884211', title: 'Runbook Nachtverarbeitung', lines: [1, 4], source_id: 3 }]} theme="dark" evidence={false} onOpenFile={vi.fn()} />);
    const chip = document.getElementById('chat-source-link-0')!;
    expect(chip.textContent).toContain('Runbook Nachtverarbeitung');
    expect(chip.textContent).not.toContain('884211');
  });
});
