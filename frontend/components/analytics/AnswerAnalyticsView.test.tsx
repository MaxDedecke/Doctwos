import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { api } from '@/app/services/api';
import { axiosResponse } from '@/test/http';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import { AnswerAnalyticsView } from './AnswerAnalyticsView';

vi.mock('@/app/services/api', () => ({
  api: { getAnalyticsSummary: vi.fn(), analyticsCsvUrl: vi.fn(() => '/analytics/summary.csv'), getAnswerGaps: vi.fn(), updateAnswerGap: vi.fn(), startAnswerGapCheck: vi.fn(), getInsightWorklist: vi.fn(), getAnswerThemes: vi.fn(), setAnswerThemeTopic: vi.fn(), createTopic: vi.fn() },
}));

const viewer = { id: 1, username: 'pflege', can_view_analytics: true };
const base = { enabled: true, min_group_size: 5, minutes_per_answer: 6, retention_days: 90, start: '2026-09-17', end: '2026-12-17' };
const rates = { questions: 40, answered: 36, self_served: 27, self_served_rate: 0.75, cited_rate: 0.9, downvote_rate: 0.05, gap_rate: 0.25, upvoted: 8, downvoted: 2 };

function renderView(onAskGapQuestion?: (projectId: number | null, question: string, gapId: number) => Promise<boolean>) {
  return render(<LanguageProvider><AnswerAnalyticsView selectedProject={null} currentUser={viewer} theme="light" showToast={vi.fn()} onAskGapQuestion={onAskGapQuestion} /></LanguageProvider>);
}

beforeEach(() => vi.clearAllMocks());

it('shows figures, an estimate with its basis and hides small groups', async () => {
  vi.mocked(api.getAnalyticsSummary).mockResolvedValue(axiosResponse({
    ...base, suppressed: false, totals: rates, askers: 12, hours_saved: 2.7,
    series: [{ week: '2026-12-07', hidden: false, ...rates }, { week: '2026-12-14', hidden: true }],
    by_channel: [{ key: 'web', label: null, ...rates }, { key: null, label: null, hidden: true, questions: 3 }],
    by_intent: [], by_project: [], by_topic: [],
  }));
  renderView();
  expect((await screen.findAllByText('75 %')).length).toBeGreaterThan(0);
  expect(screen.getByText('von 36 beantworteten')).toBeTruthy();
  expect(screen.getByText('2.7 h')).toBeTruthy();
  expect(screen.getByText('Schätzung: 6 Min. je selbst gelöster Frage')).toBeTruthy();
  expect(screen.getByText('Weitere (zu kleine Gruppen)')).toBeTruthy();
  expect(screen.getByLabelText(/Woche ab .*: zu wenige Fragende/)).toBeTruthy();
});

it('says why nothing is shown below the minimum group', async () => {
  vi.mocked(api.getAnalyticsSummary).mockResolvedValue(axiosResponse({ ...base, suppressed: true }));
  renderView();
  expect(await screen.findByText(/Zu wenige verschiedene Fragende \(unter 5\)/)).toBeTruthy();
});

const gap = {
  id: 4, status: 'open' as const, project_id: 2, project_name: 'Beitrag', title: 'Wo ist die KDCDEF-Doku?',
  examples: ['Wo ist die KDCDEF-Doku?', 'Wer erzeugt KDCDEF?'], questions: 7, askers: 5, kinds: { no_sources: 6, downvoted: 1 },
  feedback_reasons: {}, topics: [], note: null, insight_id: null, first_seen_at: null, last_seen_at: null, status_changed_at: null,
};

it('offers no manual done: a gap is closed by a re-check asked in the chat', async () => {
  vi.mocked(api.getAnalyticsSummary).mockResolvedValue(axiosResponse({ ...base, suppressed: false, totals: { ...rates, questions: 0 } }));
  vi.mocked(api.getAnswerGaps).mockResolvedValue(axiosResponse({ total: 1, min_group_size: 5, items: [gap] }));
  vi.mocked(api.startAnswerGapCheck).mockResolvedValue(axiosResponse({
    ...gap, status: 'checking',
    check: { started_at: '2026-12-16T10:00:00Z', questions: [
      { question: 'Wo ist die KDCDEF-Doku?', state: 'passed' },
      { question: 'Wer erzeugt KDCDEF?', state: 'pending' },
    ] },
  }));
  const ask = vi.fn().mockResolvedValue(true);
  renderView(ask);
  fireEvent.click(screen.getByRole('tab', { name: 'Lücken' }));
  expect(await screen.findByText('7 Fragen von 5 Fragenden · Beitrag')).toBeTruthy();
  expect(screen.getByText('Ohne Beleg · 6')).toBeTruthy();
  const card = within(screen.getByRole('article'));
  expect(card.queryByRole('button', { name: 'Erledigt' })).toBeNull();
  fireEvent.click(card.getByRole('button', { name: 'Nachprüfen' }));
  await waitFor(() => expect(api.startAnswerGapCheck).toHaveBeenCalledWith(4));
  const askButtons = await card.findAllByRole('button', { name: 'Im Chat fragen' });
  expect(askButtons).toHaveLength(1);
  fireEvent.click(askButtons[0]);
  await waitFor(() => expect(ask).toHaveBeenCalledWith(2, 'Wer erzeugt KDCDEF?', 4));
});

it('moves a gap out of the active list when it is dismissed', async () => {
  vi.mocked(api.getAnalyticsSummary).mockResolvedValue(axiosResponse({ ...base, suppressed: false, totals: { ...rates, questions: 0 } }));
  vi.mocked(api.getAnswerGaps).mockResolvedValue(axiosResponse({ total: 1, min_group_size: 5, items: [gap] }));
  vi.mocked(api.updateAnswerGap).mockResolvedValue(axiosResponse({ ...gap, status: 'dismissed' }));
  renderView();
  fireEvent.click(screen.getByRole('tab', { name: 'Lücken' }));
  await screen.findByText('7 Fragen von 5 Fragenden · Beitrag');
  fireEvent.click(within(screen.getByRole('article')).getByRole('button', { name: 'Verwerfen' }));
  await waitFor(() => expect(api.updateAnswerGap).toHaveBeenCalledWith(4, { status: 'dismissed' }));
  await waitFor(() => expect(screen.getByText('Keine Lücken in dieser Auswahl.')).toBeTruthy());
});

it('renders nothing without the analytics right', () => {
  const { container } = render(<LanguageProvider><AnswerAnalyticsView selectedProject={null} currentUser={{ id: 2, username: 'x' }} theme="light" showToast={vi.fn()} /></LanguageProvider>);
  expect(container.textContent).toBe('');
});

it('lists the themes people ask about and turns a suggestion into a topic', async () => {
  vi.mocked(api.getAnalyticsSummary).mockResolvedValue(axiosResponse({ ...base, suppressed: false, totals: { ...rates, questions: 0 } }));
  const themeItem = {
    id: 7, label: 'KDCDEF erzeugen', project_id: 2, project_name: 'Beitrag', topic: null, suggested_topic: 'openUTM-Generierung',
    askers: 6, recent: 5, previous: 1, examples: ['Wie erzeuge ich KDCDEF?'], ...rates, questions: 12,
  };
  vi.mocked(api.getAnswerThemes).mockResolvedValue(axiosResponse({ min_group_size: 5, trend_days: 7, items: [themeItem], hidden_questions: 3, pending_questions: 0 }));
  vi.mocked(api.createTopic).mockResolvedValue(axiosResponse({ id: 40, name: 'openUTM-Generierung' }));
  vi.mocked(api.setAnswerThemeTopic).mockResolvedValue(axiosResponse({ id: 7, topic: { id: 40, name: 'openUTM-Generierung' }, suggested_topic: null }));
  renderView();
  fireEvent.click(screen.getByRole('tab', { name: 'Themen' }));
  expect(await screen.findByText('KDCDEF erzeugen')).toBeTruthy();
  expect(screen.getByText('6 Fragende · 75 % selbst gelöst · 90 % mit Beleg · Beitrag')).toBeTruthy();
  expect(screen.getByText(/3 Fragen in kleinen Themen/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Topic „openUTM-Generierung“ anlegen' }));
  await waitFor(() => expect(api.createTopic).toHaveBeenCalledWith(2, 'openUTM-Generierung'));
  await waitFor(() => expect(api.setAnswerThemeTopic).toHaveBeenCalledWith(7, 40));
  expect(await screen.findByRole('button', { name: 'Topic-Zuordnung lösen' })).toBeTruthy();
});
