/** Prüffragen und Prüfläufe (backend/api/eval_runs.py, DRV M6/M10). */
export interface EvalChecks {
  answer_all?: string[];
  answer_any?: string[];
  no_claim?: string;
  cites?: Array<{ file: string; lines: [number, number] }>;
}

export interface EvalQuestionInput {
  label: string;
  question: string;
  checks: EvalChecks;
  reference_answer?: string | null;
}

export interface EvalQuestion extends EvalQuestionInput {
  id: number;
  project_id: number;
  updated_at?: string | null;
}

export type EvalRating = 'correct' | 'partial' | 'wrong';

export interface EvalResult {
  question_id: number;
  label: string;
  question: string;
  answer: string;
  sources: Array<{ file: string; lines?: Array<number | null> }>;
  items: Array<{ label: string; ok: boolean }>;
  passed: boolean;
  seconds: number;
  tool_calls: number;
  error: string | null;
  rating: EvalRating | null;
  rating_note: string | null;
  rated_by?: string | null;
}

export interface EvalSummary {
  answered: number;
  errors: number;
  passed: number;
  checks_ok: number;
  checks_total: number;
  rated: number;
  correct: number;
  partial: number;
  wrong: number;
  avg_seconds: number | null;
}

export interface EvalRun {
  id: number;
  project_id: number;
  profile_id: number | null;
  profile_name: string;
  model: string;
  status: 'running' | 'finished';
  created_at: string | null;
  finished_at: string | null;
  summary: EvalSummary;
  results?: EvalResult[];
}

/** Einfache Pflege im Formular: eine Zeile je Muster bzw. je Zitat „pfad:von-bis“. */
export function checksToText(checks: EvalChecks) {
  return {
    all: (checks.answer_all ?? []).join('\n'),
    any: (checks.answer_any ?? []).join('\n'),
    noClaim: checks.no_claim ?? '',
    cites: (checks.cites ?? []).map(cite => `${cite.file}:${cite.lines[0]}-${cite.lines[1]}`).join('\n'),
  };
}

export function checksFromText(text: { all: string; any: string; noClaim: string; cites: string }): EvalChecks {
  const lines = (value: string) => value.split('\n').map(line => line.trim()).filter(Boolean);
  const cites = lines(text.cites).flatMap(line => {
    const match = line.match(/^(.+?):(\d+)(?:-(\d+))?$/);
    return match ? [{ file: match[1], lines: [Number(match[2]), Number(match[3] ?? match[2])] as [number, number] }] : [];
  });
  return {
    ...(lines(text.all).length ? { answer_all: lines(text.all) } : {}),
    ...(lines(text.any).length ? { answer_any: lines(text.any) } : {}),
    ...(text.noClaim.trim() ? { no_claim: text.noClaim.trim() } : {}),
    ...(cites.length ? { cites } : {}),
  };
}
