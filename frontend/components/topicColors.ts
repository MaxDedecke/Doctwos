/** Punktfarbe eines Topics (gespeicherter Farbname, unbekannte fallen auf Indigo zurück). */
const TOPIC_DOT: Record<string, string> = {
  indigo: 'bg-ds-indigo-500',
  emerald: 'bg-ds-emerald-500',
  amber: 'bg-ds-amber-500',
  rose: 'bg-ds-rose-500',
  violet: 'bg-ds-violet-500',
  sky: 'bg-ds-sky-500',
  orange: 'bg-ds-orange-500',
};

export function topicDotClass(color: string | null | undefined): string {
  return TOPIC_DOT[color ?? ''] ?? TOPIC_DOT.indigo;
}
