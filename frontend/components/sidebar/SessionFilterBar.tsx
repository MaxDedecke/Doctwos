"use client";

import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree } from '@/lib/topicTree';
import { cn } from '@/lib/utils';
import type { TopicTreeEntry } from '@/types/domain';

interface Props {
  theme: string;
  topics: TopicTreeEntry[];
  topicId: number | null;
  onTopic: (topicId: number | null) => void;
}

/** Verlauf nach Paket filtern (Topic samt Unterthemen, DRV M2). */
export function SessionFilterBar({ theme, topics, topicId, onTopic }: Props) {
  const { t } = useLanguage();
  const border = theme === 'dark' ? 'border-ds-zinc-800 bg-ds-zinc-900/60' : 'border-ds-zinc-200 bg-ds-white';
  return (
    <div className="flex items-center gap-1.5 px-3 pb-1 text-[0.625rem]">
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
    </div>
  );
}
