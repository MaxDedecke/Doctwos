import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { api } from '@/app/services/api';
import { axiosResponse } from '@/test/http';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import { AnswerAnalyticsView } from './AnswerAnalyticsView';

vi.mock('@/app/services/api', () => ({
  api: { getAnalyticsSummary: vi.fn(), analyticsCsvUrl: vi.fn(() => '/analytics/summary.csv'), getAnswerGaps: vi.fn(), updateAnswerGap: vi.fn() },
}));

const viewer = { id: 1, username: 'pflege', can_view_analytics: true };
const base = { enabled: true, min_group_size: 5, minutes_per_answer: 6, retention_days: 90, start: '2026-09-17', end: '2026-12-17' };
const rates = { questions: 40, answered: 36, self_served: 27, self_served_rate: 0.75, cited_rate: 0.9, downvote_rate: 0.05, gap_rate: 0.25, upvoted: 8, downvoted: 2 };

function renderView() {
  return render(<LanguageProvider><AnswerAnalyticsView selectedProject={null} currentUser={viewer} theme="light" showToast={vi.fn()} /></LanguageProvider>);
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

it('moves a gap out of the open list when it is resolved', async () => {
  vi.mocked(api.getAnalyticsSummary).mockResolvedValue(axiosResponse({ ...base, suppressed: false, totals: { ...rates, questions: 0 } }));
  const gap = {
    id: 4, status: 'open' as const, project_id: 2, project_name: 'Beitrag', title: 'Wo ist die KDCDEF-Doku?',
    examples: ['Wo ist die KDCDEF-Doku?'], questions: 7, askers: 5, kinds: { no_sources: 6, downvoted: 1 },
    feedback_reasons: {}, topics: [], note: null, insight_id: null, first_seen_at: null, last_seen_at: null, status_changed_at: null,
  };
  vi.mocked(api.getAnswerGaps).mockResolvedValue(axiosResponse({ total: 1, min_group_size: 5, items: [gap] }));
  vi.mocked(api.updateAnswerGap).mockResolvedValue(axiosResponse({ ...gap, status: 'done' }));
  renderView();
  fireEvent.click(screen.getByRole('tab', { name: 'Lücken' }));
  expect(await screen.findByText('7 Fragen von 5 Fragenden · Beitrag')).toBeTruthy();
  expect(screen.getByText('Ohne Beleg · 6')).toBeTruthy();
  fireEvent.click(within(screen.getByRole('article')).getByRole('button', { name: 'Erledigt' }));
  await waitFor(() => expect(api.updateAnswerGap).toHaveBeenCalledWith(4, { status: 'done' }));
  await waitFor(() => expect(screen.getByText('Keine Lücken in dieser Auswahl.')).toBeTruthy());
});

it('renders nothing without the analytics right', () => {
  const { container } = render(<LanguageProvider><AnswerAnalyticsView selectedProject={null} currentUser={{ id: 2, username: 'x' }} theme="light" showToast={vi.fn()} /></LanguageProvider>);
  expect(container.textContent).toBe('');
});
