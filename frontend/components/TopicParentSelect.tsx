"use client";

import React from 'react';
import { cn } from '@/lib/utils';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree, topicWithDescendants, type TreeTopic } from '@/lib/topicTree';

interface Props {
  topics: TreeTopic[];
  value: number | null;
  onChange: (parentId: number | null) => void;
  /** Das bearbeitete Topic: es selbst und seine Unterthemen sind als Eltern ausgeschlossen. */
  editingId?: number | null;
  className?: string;
}

/** Auswahl des übergeordneten Topics; ein leerer Wert legt das Topic auf die oberste Stufe. */
export function TopicParentSelect({ topics, value, onChange, editingId, className }: Props) {
  const { t } = useLanguage();
  const excluded = editingId != null ? topicWithDescendants(topics, editingId) : new Set<number>();
  return (
    <select
      aria-label={t('topicsPanel.parentLabel')}
      value={value ?? ''}
      onChange={event => onChange(event.target.value ? Number(event.target.value) : null)}
      className={cn('w-full text-xs rounded-md px-2 py-1.5 border focus:outline-none', className)}
    >
      <option value="">{t('topicsPanel.parentNone')}</option>
      {orderTopicTree(topics).filter(({ topic }) => !excluded.has(topic.id)).map(({ topic, depth }) => (
        <option key={topic.id} value={topic.id}>{`${' '.repeat(depth)}${topic.name}`}</option>
      ))}
    </select>
  );
}
