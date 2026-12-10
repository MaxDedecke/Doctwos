"use client";
import { api } from '@/app/services/api';
import { toggleChatTopic, useChatTopics } from '@/lib/chatTopicFilter';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import type { TopicTreeEntry } from '@/types/domain';
import { Tag, X } from 'lucide-react';
import { useEffect, useState } from 'react';

type ProjectKey = number | string | null | undefined;

/** Topics des Projekts (und globale) für den Filter; leer, solange keine angelegt sind. */
export function useTopicTree(projectId: ProjectKey) {
  const [topics, setTopics] = useState<TopicTreeEntry[]>([]);
  useEffect(() => {
    let current = true;
    // Über Promise.resolve, damit auch ein synchroner Fehler beim leeren Filter endet statt beim Rendern.
    Promise.resolve().then(() => api.getTopicTree(projectId ?? null))
      .then(response => { if (current) setTopics(response.data); })
      .catch(() => { if (current) setTopics([]); });
    return () => { current = false; };
  }, [projectId]);
  return topics;
}

/** Gewählte Topics als Marken in der Fokuszeile, einzeln entfernbar. */
export function ChatTopicFilterChips({ projectId }: { projectId: ProjectKey }) {
  const { t } = useLanguage();
  const chosen = useChatTopics(projectId);
  return (
    <>
      {chosen.map(topic => (
        <span key={topic.id} data-testid="chat-topic-chip" title={topic.path}
          className="flex items-center gap-1 px-2.5 py-0.5 rounded-sm bg-ds-violet-500/10 border border-ds-violet-500/20 text-ds-violet-400 text-[0.625rem] font-semibold tracking-wide shadow-sm max-w-full">
          <Tag className="w-3 h-3 shrink-0" />
          <span className="truncate max-w-[180px]">{t('chatView.topicChip', { name: topic.path })}</span>
          <button type="button" className="ml-1 p-0.5 rounded" aria-label={t('chatView.topicRemove', { name: topic.path })}
            onClick={() => toggleChatTopic(projectId, topic)}>
            <X className="w-2.5 h-2.5" />
          </button>
        </span>
      ))}
    </>
  );
}
