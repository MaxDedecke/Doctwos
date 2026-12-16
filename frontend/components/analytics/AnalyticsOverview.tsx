"use client";

import { percent, type AnalyticsGroup, type AnalyticsSummary, type AnalyticsWeek } from '@/lib/answerAnalytics';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

type Translate = (key: string, values?: Record<string, string | number>) => string;

function Tile({ label, value, hint, isDark }: { label: string; value: string; hint?: string; isDark: boolean }) {
  return (
    <div className={cn('rounded-lg border p-3', isDark ? 'border-ds-zinc-800 bg-ds-zinc-950/40' : 'border-ds-zinc-200 bg-ds-white')}>
      <p className="truncate text-[0.625rem] font-semibold uppercase tracking-wide text-ds-zinc-500" title={label}>{label}</p>
      <p className={cn('mt-1 whitespace-nowrap text-2xl font-semibold tabular-nums', isDark ? 'text-ds-zinc-100' : 'text-ds-zinc-900')}>{value}</p>
      {hint && <p className="mt-0.5 text-[0.625rem] text-ds-zinc-500">{hint}</p>}
    </div>
  );
}

function WeekBars({ series, isDark, t }: { series: AnalyticsWeek[]; isDark: boolean; t: Translate }) {
  const max = Math.max(1, ...series.map(week => week.questions || 0));
  const locale = typeof navigator !== 'undefined' ? navigator.language : 'de-DE';
  return (
    <figure>
      <figcaption className="mb-2 flex flex-wrap items-baseline justify-between gap-2 text-xs font-semibold">
        {t('answerAnalytics.weeksTitle')}
        {series.some(week => week.hidden) && <span className="text-[0.625rem] font-normal text-ds-zinc-500">{t('answerAnalytics.weeksHiddenNote')}</span>}
      </figcaption>
      <div className="flex h-36 items-end gap-[2px] border-b border-ds-zinc-500/30" role="list">
        {series.map(week => {
          const label = new Date(week.week).toLocaleDateString(locale, { day: '2-digit', month: '2-digit' });
          const tooltip = week.hidden
            ? t('answerAnalytics.weekHidden', { week: label })
            : t('answerAnalytics.weekTooltip', { week: label, questions: week.questions || 0, rate: percent(week.self_served_rate) });
          const height = week.hidden ? 8 : Math.max(2, ((week.questions || 0) / max) * 100);
          return (
            <div key={week.week} role="listitem" title={tooltip} aria-label={tooltip}
              className="group flex h-full min-w-[6px] flex-1 items-end">
              <div style={{ height: `${height}%` }}
                className={cn('w-full rounded-t-[4px] transition-opacity group-hover:opacity-80',
                  week.hidden
                    ? cn('border border-dashed', isDark ? 'border-ds-zinc-700' : 'border-ds-zinc-300')
                    : 'bg-ds-indigo-500')} />
            </div>
          );
        })}
      </div>
      {series.length > 0 && (
        <div className="mt-1 flex justify-between text-[0.5625rem] text-ds-zinc-500">
          <span>{new Date(series[0].week).toLocaleDateString(locale)}</span>
          <span>{new Date(series[series.length - 1].week).toLocaleDateString(locale)}</span>
        </div>
      )}
    </figure>
  );
}

function GroupTable({ title, rows, labelOf, isDark, t }: {
  title: string; rows: AnalyticsGroup[]; labelOf: (row: AnalyticsGroup) => string; isDark: boolean; t: Translate;
}) {
  if (!rows.length) return null;
  return (
    <section className={cn('rounded-lg border p-3', isDark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
      <h4 className="mb-2 text-xs font-semibold">{title}</h4>
      <table className="w-full text-left text-xs">
        <thead className="text-[0.625rem] uppercase text-ds-zinc-500">
          <tr>
            <th className="py-1 font-semibold">{t('answerAnalytics.colGroup')}</th>
            <th className="py-1 text-right font-semibold">{t('answerAnalytics.colQuestions')}</th>
            <th className="py-1 text-right font-semibold">{t('answerAnalytics.colSelfServed')}</th>
            <th className="py-1 text-right font-semibold">{t('answerAnalytics.colGaps')}</th>
          </tr>
        </thead>
        <tbody className="tabular-nums [&_td+td]:whitespace-nowrap">
          {rows.map(row => (
            <tr key={row.hidden ? 'hidden' : String(row.key)} className="border-t border-ds-zinc-500/15">
              <td className={cn('py-1 pr-2', row.hidden && 'italic text-ds-zinc-500')}>
                {row.hidden ? t('answerAnalytics.hiddenGroups') : labelOf(row)}
              </td>
              <td className="py-1 text-right">{row.questions}</td>
              <td className="py-1 text-right">{row.hidden ? '–' : percent(row.self_served_rate)}</td>
              <td className="py-1 text-right">{row.hidden ? '–' : percent(row.gap_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function AnalyticsOverview({ data, isDark }: { data: AnalyticsSummary; isDark: boolean }) {
  const { t } = useLanguage();
  if (data.suppressed) {
    return <p className="rounded-lg border border-dashed p-4 text-xs text-ds-zinc-500">{t('answerAnalytics.suppressed', { min: data.min_group_size })}</p>;
  }
  const totals = data.totals;
  if (!totals || totals.questions === 0) {
    return <p className="rounded-lg border border-dashed p-4 text-xs text-ds-zinc-500">{t('answerAnalytics.empty')}</p>;
  }
  const named = (prefix: string) => (row: AnalyticsGroup) => {
    const key = `answerAnalytics.${prefix}.${row.key}`;
    const label = t(key);
    return label === key ? String(row.key) : label;
  };
  const labelled = (row: AnalyticsGroup) => row.label || (row.key === null ? t('answerAnalytics.none') : String(row.key));
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-2">
        <Tile isDark={isDark} label={t('answerAnalytics.kpiQuestions')} value={String(totals.questions)} />
        <Tile isDark={isDark} label={t('answerAnalytics.kpiAskers')} value={String(data.askers ?? 0)} hint={t('answerAnalytics.kpiAskersHint')} />
        <Tile isDark={isDark} label={t('answerAnalytics.kpiSelfServed')} value={percent(totals.self_served_rate)} hint={t('answerAnalytics.kpiOf', { count: totals.answered })} />
        <Tile isDark={isDark} label={t('answerAnalytics.kpiCited')} value={percent(totals.cited_rate)} />
        <Tile isDark={isDark} label={t('answerAnalytics.kpiDownvoted')} value={percent(totals.downvote_rate)} />
        <Tile isDark={isDark} label={t('answerAnalytics.kpiHours')} value={`${data.hours_saved ?? 0} h`} hint={t('answerAnalytics.kpiHoursHint', { minutes: data.minutes_per_answer })} />
      </div>
      <WeekBars series={data.series || []} isDark={isDark} t={t} />
      <div className="grid grid-cols-[repeat(auto-fill,minmax(18rem,1fr))] gap-3">
        <GroupTable title={t('answerAnalytics.byChannel')} rows={data.by_channel || []} labelOf={named('channel')} isDark={isDark} t={t} />
        <GroupTable title={t('answerAnalytics.byIntent')} rows={data.by_intent || []} labelOf={named('intent')} isDark={isDark} t={t} />
        <GroupTable title={t('answerAnalytics.byProject')} rows={data.by_project || []} labelOf={labelled} isDark={isDark} t={t} />
        <GroupTable title={t('answerAnalytics.byTopic')} rows={data.by_topic || []} labelOf={labelled} isDark={isDark} t={t} />
      </div>
      <p className="text-[0.625rem] text-ds-zinc-500">{t('answerAnalytics.definition', { min: data.min_group_size, days: data.retention_days })}</p>
    </div>
  );
}
