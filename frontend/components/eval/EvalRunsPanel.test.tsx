import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '@/app/services/api';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import * as evalChat from '@/lib/evalChat';
import type { EvalRun } from '@/lib/evalTypes';
import { EvalRunsPanel } from './EvalRunsPanel';

afterEach(() => vi.restoreAllMocks());

const summary = { answered: 2, errors: 0, passed: 1, checks_ok: 5, checks_total: 6, rated: 1, correct: 1, partial: 0, wrong: 0, avg_seconds: 9.5 };
const RUN: EvalRun = { id: 4, project_id: 3, profile_id: 1, profile_name: 'Coder 30B', model: 'qwen3-coder:30b', status: 'finished', created_at: null, finished_at: null, summary };
const PROFILES = [
  { id: '1', name: 'Coder 30B', provider: 'ollama', model: 'qwen3-coder:30b' },
  { id: '2', name: 'Klein', provider: 'ollama', model: 'qwen3:8b' },
] as never;
const QUESTIONS = [{ id: 7, project_id: 3, label: 'W1', question: 'Wann erscheint Warnung 235008?', checks: {} }];

it('asks every question of every chosen profile, stores each answer and shows the comparison', async () => {
  let next = 10;
  const create = vi.spyOn(api, 'createEvalRun').mockImplementation(async () => ({ data: { ...RUN, id: next++ } }) as never);
  const add = vi.spyOn(api, 'addEvalResult').mockResolvedValue({ data: {} } as never);
  const finish = vi.spyOn(api, 'finishEvalRun').mockResolvedValue({ data: RUN } as never);
  const ask = vi.spyOn(evalChat, 'askEvalQuestion').mockResolvedValue({ answer: 'A', sources: [], toolCalls: 1, seconds: 3, error: null });
  const onChanged = vi.fn();
  render(<LanguageProvider><EvalRunsPanel dark projectId={3} questions={QUESTIONS} profiles={PROFILES} runs={[RUN]} isAdmin onOpen={vi.fn()} onChanged={onChanged} /></LanguageProvider>);

  expect(screen.getByRole('table', { name: 'Vergleich der Prüfläufe' }).textContent).toContain('83 %');
  fireEvent.click(screen.getByRole('button', { name: /Coder 30B/ }));
  fireEvent.click(screen.getByRole('button', { name: /Klein/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Prüflauf starten' }));

  await waitFor(() => expect(finish).toHaveBeenCalledTimes(2));
  expect(create.mock.calls.map(call => call[1])).toEqual([1, 2]);
  expect(ask).toHaveBeenCalledWith('Wann erscheint Warnung 235008?', 3, 2, expect.any(AbortSignal));
  expect(add).toHaveBeenCalledWith(11, expect.objectContaining({ question_id: 7, answer: 'A', tool_calls: 1 }));
  expect(onChanged).toHaveBeenCalled();
});
