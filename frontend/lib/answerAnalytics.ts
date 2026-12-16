/** Auswertung der Antworten (E-30): Typen der API und Hilfen für die Anzeige. */

export interface AnswerAnalyticsSettings {
  enabled: boolean;
  retention_days: number;
  min_group_size: number;
  minutes_per_answer: number;
  updated_at?: string | null;
}

export interface AnalyticsRates {
  questions: number;
  answered: number;
  self_served: number;
  self_served_rate: number | null;
  cited_rate: number | null;
  downvote_rate: number | null;
  gap_rate: number | null;
  upvoted: number;
  downvoted: number;
}

export interface AnalyticsWeek extends Partial<AnalyticsRates> {
  week: string;
  hidden: boolean;
}

export interface AnalyticsGroup extends Partial<AnalyticsRates> {
  key: string | number | null;
  label: string | null;
  hidden?: boolean;
  questions: number;
}

export interface AnalyticsSummary {
  enabled: boolean;
  min_group_size: number;
  minutes_per_answer: number;
  retention_days: number;
  start: string;
  end: string;
  suppressed: boolean;
  totals?: AnalyticsRates;
  askers?: number;
  hours_saved?: number;
  series?: AnalyticsWeek[];
  by_channel?: AnalyticsGroup[];
  by_intent?: AnalyticsGroup[];
  by_project?: AnalyticsGroup[];
  by_topic?: AnalyticsGroup[];
}

export type GapStatus = 'open' | 'in_progress' | 'checking' | 'done' | 'dismissed';
export type GapCheckState = 'pending' | 'passed' | 'failed';

export interface AnswerGapItem {
  id: number;
  status: GapStatus;
  project_id: number | null;
  project_name: string | null;
  title: string | null;
  examples: string[];
  questions: number;
  askers: number;
  kinds: Record<string, number>;
  feedback_reasons: Record<string, number>;
  topics: Array<{ id: number; name: string | null; questions: number }>;
  note: string | null;
  insight_id: number | null;
  insight?: { id: number; title: string; status: string } | null;
  /** Nachprüfung: eingefrorene Beispielfragen und der Stand ihrer jüngsten Prüfantwort. */
  check?: { started_at: string; questions: Array<{ question: string; state: GapCheckState }> } | null;
  first_seen_at: string | null;
  last_seen_at: string | null;
  status_changed_at: string | null;
}

/** Thema der Fragen (O-415): weiter gefasst als eine Lücke, vom Chatmodell benannt. */
export interface AnswerTheme extends AnalyticsRates {
  id: number;
  label: string | null;
  project_id: number | null;
  project_name: string | null;
  topic: { id: number; name: string | null } | null;
  suggested_topic: string | null;
  askers: number;
  recent: number;
  previous: number;
  examples: string[];
}

export interface AnswerThemePage {
  min_group_size: number;
  trend_days: number;
  items: AnswerTheme[];
  hidden_questions: number;
  pending_questions: number;
}

export interface AnswerGapPage {
  total: number;
  min_group_size: number;
  items: AnswerGapItem[];
}

export interface AnalyticsQuery {
  days?: number;
  project_id?: number;
  channel?: string;
}

/** Anteil als ganze Prozent; `null` heißt „keine beantworteten Fragen“. */
export function percent(value: number | null | undefined): string {
  return value === null || value === undefined ? '–' : `${Math.round(value * 100)} %`;
}

/** Häufigste Lückenart zuerst; `downvoted` und `retried` sind Signale, keine Lückenart des Belegpakets. */
export function sortedKinds(kinds: Record<string, number>): Array<[string, number]> {
  return Object.entries(kinds).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
}
