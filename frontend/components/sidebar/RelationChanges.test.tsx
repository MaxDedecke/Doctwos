import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '@/app/services/api';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import type { RelationDiff } from '@/lib/relationDiff';
import { RelationChanges } from './RelationChanges';

afterEach(() => vi.restoreAllMocks());

const summary = { pairs_before: 10, pairs_after: 11, added: 1, removed: 0, changed: 1, baseline: false, listed_per_kind: 300 };
const DIFF: RelationDiff = { id: 5, project_id: 3, created_at: '2026-12-03T10:00:00Z', summary };
const end = (file_path: string) => ({ project_id: 3, source_id: 8, file_path });

it('summarises the latest import and lists changed relations with their type delta', async () => {
  vi.spyOn(api, 'listRelationDiffs').mockResolvedValue({ data: [DIFF, { ...DIFF, id: 1, summary: { ...summary, baseline: true } }] } as never);
  vi.spyOn(api, 'getRelationDiff').mockResolvedValue({ data: { ...DIFF, changes: [
    { kind: 'added', src: end('src/ZAHLUNG.cbl'), dst: end('src/BUCHUNG.cbl'), before: null, after: { count: 1, types: ['CALL'] } },
    { kind: 'changed', src: end('src/RENTE.cbl'), dst: end('src/BUCHUNG.cbl'), before: { count: 1, types: ['CALL'] }, after: { count: 2, types: ['CALL', 'COPY'] } },
  ] } } as never);
  const onFileSelect = vi.fn();
  render(<LanguageProvider><RelationChanges sourceId={8} theme="dark" onFileSelect={onFileSelect} /></LanguageProvider>);

  fireEvent.click(await screen.findByText(/Beziehungen seit dem vorigen Import: \+1 neu/));
  expect(await screen.findByText('Neu (1)')).toBeTruthy();
  expect(screen.getByText(/1 → 2 · \+COPY/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'RENTE.cbl' }));
  expect(onFileSelect).toHaveBeenCalledWith('src/RENTE.cbl', 8);
});

it('stays hidden after the first import, which is only the baseline', async () => {
  const list = vi.spyOn(api, 'listRelationDiffs').mockResolvedValue({ data: [{ ...DIFF, summary: { ...summary, baseline: true } }] } as never);
  const { container } = render(<LanguageProvider><RelationChanges sourceId={8} theme="dark" onFileSelect={vi.fn()} /></LanguageProvider>);
  await vi.waitFor(() => expect(list).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
