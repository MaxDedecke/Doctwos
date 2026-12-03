"use client";
import { api } from '@/app/services/api';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { setChatTopics, toggleChatTopic, useChatTopics } from '@/lib/chatTopicFilter';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree } from '@/lib/topicTree';
import { cn } from "@/lib/utils";
import type { TopicTreeEntry } from '@/types/domain';
import { Check, Tag, X } from 'lucide-react';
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

/** Topic-Symbol neben den Quellenfiltern: grenzt den Abruf auf Topics samt Unterthemen ein (Mehrfachauswahl). */
export function ChatTopicFilterButton({ theme, projectId }: { theme: string; projectId: ProjectKey }) {
  const { t } = useLanguage();
  const topics = useTopicTree(projectId);
  const chosen = useChatTopics(projectId);
  if (!topics.length) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          id="chat-topic-filter-btn"
          title={t('chatView.topicFilterTitle')}
          aria-label={t('chatView.topicFilterTitle')}
          className={cn(
            "relative h-7 w-7 shrink-0 flex items-center justify-center rounded-lg border transition-all",
            chosen.length
              ? "border-ds-violet-500/40 bg-ds-violet-500/10 text-ds-violet-500"
              : theme === 'dark' ? "bg-ds-zinc-900/80 border-ds-zinc-800 text-ds-zinc-300 hover:bg-ds-zinc-800/40" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-700 hover:bg-ds-zinc-50"
          )}
        >
          <Tag className="w-3.5 h-3.5" />
          {chosen.length > 0 && (
            <span className="absolute -top-1 -right-1 min-w-[14px] h-[14px] px-0.5 rounded-full bg-ds-violet-500 text-ds-white text-[0.5625rem] font-bold leading-[14px] text-center">
              {chosen.length}
            </span>
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        className={cn("max-h-96 w-72 overflow-y-auto", theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800")}
      >
        <DropdownMenuLabel className="text-[0.5625rem] font-bold uppercase tracking-wider text-ds-zinc-500">
          {t('chatView.topicFilterTitle')}
        </DropdownMenuLabel>
        <p className="px-2 pb-1 text-[0.625rem] text-ds-zinc-500">{t('chatView.topicFilterHint')}</p>
        {orderTopicTree(topics).map(({ topic, depth }) => (
          <DropdownMenuItem
            key={topic.id}
            className="text-xs gap-2"
            role="menuitemcheckbox"
            aria-checked={chosen.some(entry => entry.id === topic.id)}
            onSelect={event => event.preventDefault()}
            onClick={() => toggleChatTopic(projectId, { id: topic.id, path: topic.path })}
            style={{ paddingLeft: `${0.5 + depth * 0.875}rem` }}
          >
            <Check className={cn("w-3.5 h-3.5 shrink-0", chosen.some(entry => entry.id === topic.id) ? "opacity-100" : "opacity-0")} />
            <span className="truncate">{topic.name}</span>
          </DropdownMenuItem>
        ))}
        {chosen.length > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="text-xs gap-2 text-ds-zinc-500" onClick={() => setChatTopics(projectId, [])}>
              <X className="w-3.5 h-3.5 shrink-0" />
              {t('chatView.sourceFilterReset')}
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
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
