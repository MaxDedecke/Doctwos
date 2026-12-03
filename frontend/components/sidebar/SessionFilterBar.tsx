"use client";

import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree } from '@/lib/topicTree';
import { cn } from '@/lib/utils';
import type { TopicTreeEntry } from '@/types/domain';

export type SessionStatusFilter = 'all' | 'open' | 'resolved';

interface Props {
  theme: string;
  topics: TopicTreeEntry[];
  topicId: number | null;
  onTopic: (topicId: number | null) => void;
  status: SessionStatusFilter;
  onStatus: (status: SessionStatusFilter) => void;
}

/** Verlauf nach Paket (Topic samt Unterthemen) und Status filtern: offene Anfragen je Thema (DRV M2). */
export function SessionFilterBar({ theme, topics, topicId, onTopic, status, onStatus }: Props) {
  const { t } = useLanguage();
  const border = theme === 'dark' ? 'border-ds-zinc-800 bg-ds-zinc-900/60' : 'border-ds-zinc-200 bg-ds-white';
  return (
    <div className="flex items-center gap-1.5 px-3 pb-1 text-[0.625rem]">
      {topics.length > 0 && (
        <select
          aria-label={t('sidebar.sessionTopicFilter')}
          value={topicId ?? ''}
          onChange={event => onTopic(event.target.value ? Number(event.target.value) : null)}
          className={cn('min-w-0 flex-1 truncate rounded-md border px-1.5 py-1 outline-none', border)}
        >
          <option value="">{t('sidebar.sessionAllTopics')}</option>
          {orderTopicTree(topics).map(({ topic, depth }) => (
            <option key={topic.id} value={topic.id}>{`${' '.repeat(depth)}${topic.name}`}</option>
          ))}
        </select>
      )}
      <div role="group" aria-label={t('sidebar.sessionStatusFilter')} className={cn('flex shrink-0 overflow-hidden rounded-md border', border)}>
        {(['all', 'open', 'resolved'] as const).map(value => (
          <button
            key={value}
            type="button"
            aria-pressed={status === value}
            onClick={() => onStatus(value)}
            className={cn('px-1.5 py-1 transition-colors', status === value ? 'bg-ds-indigo-500/15 text-ds-indigo-500 font-semibold' : 'text-ds-zinc-500 hover:text-ds-zinc-300')}
          >
            {t(`sidebar.sessionStatus.${value}`)}
          </button>
        ))}
      </div>
    </div>
  );
}
