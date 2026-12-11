"use client";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { topicDotClass } from '@/components/topicColors';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree } from '@/lib/topicTree';
import { cn } from '@/lib/utils';
import type { TopicTreeEntry } from '@/types/domain';
import { Check, ChevronDown, Tag } from 'lucide-react';

interface Props {
  theme: string;
  topics: TopicTreeEntry[];
  topicId: number | null;
  onTopic: (topicId: number | null) => void;
}

// Einrückung der Unterthemen; tiefer als vier Ebenen bleibt es bei der letzten Stufe.
const INDENT = ['', 'pl-3', 'pl-6', 'pl-9', 'pl-12'];

/** Verlauf nach Paket filtern (Topic samt Unterthemen, DRV M2). */
export function SessionFilterBar({ theme, topics, topicId, onTopic }: Props) {
  const { t } = useLanguage();
  const dark = theme === 'dark';
  const chosen = topics.find(topic => topic.id === topicId) ?? null;
  const item = 'text-xs gap-2 cursor-pointer';
  return (
    <div className="px-3 pb-1">
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={t('sidebar.sessionTopicFilter')}
            title={chosen?.path ?? t('sidebar.sessionTopicFilter')}
            data-testid="session-topic-filter"
            className={cn(
              'flex w-full min-w-0 items-center gap-1.5 rounded-md border px-2 py-1 text-[0.6875rem] transition-colors outline-none',
              'focus-visible:ring-2 focus-visible:ring-ds-indigo-500/40',
              chosen
                ? 'border-ds-indigo-500/30 bg-ds-indigo-500/10 text-ds-indigo-500'
                : dark
                  ? 'border-ds-zinc-800 bg-ds-zinc-900/60 text-ds-zinc-400 hover:text-ds-zinc-200 hover:bg-ds-zinc-800/60'
                  : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-500 hover:text-ds-zinc-800 hover:bg-ds-zinc-50',
            )}
          >
            {chosen
              ? <span className={cn('h-2 w-2 shrink-0 rounded-full', topicDotClass(chosen.color))} />
              : <Tag className="h-3 w-3 shrink-0" />}
            <span className="min-w-0 flex-1 truncate text-left">{chosen?.name ?? t('sidebar.sessionAllTopics')}</span>
            <ChevronDown className="h-3 w-3 shrink-0 opacity-60" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="start"
          className={cn(
            'max-h-80 w-[var(--radix-dropdown-menu-trigger-width)] min-w-56 overflow-y-auto',
            dark ? 'bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200' : 'bg-ds-white border-ds-zinc-200 text-ds-zinc-800',
          )}
        >
          <DropdownMenuItem className={item} onSelect={() => onTopic(null)}
            role="menuitemradio" aria-checked={topicId == null}>
            <Check className={cn('h-3.5 w-3.5 shrink-0', topicId == null ? 'opacity-100' : 'opacity-0')} />
            <span className="truncate">{t('sidebar.sessionAllTopics')}</span>
          </DropdownMenuItem>
          {topics.length > 0 && <DropdownMenuSeparator />}
          {orderTopicTree(topics).map(({ topic, depth }) => (
            <DropdownMenuItem key={topic.id} className={item} onSelect={() => onTopic(topic.id)}
              role="menuitemradio" aria-checked={topic.id === topicId} title={topic.path}>
              <Check className={cn('h-3.5 w-3.5 shrink-0', topic.id === topicId ? 'opacity-100' : 'opacity-0')} />
              <span className={cn('flex min-w-0 items-center gap-2', INDENT[Math.min(depth, INDENT.length - 1)])}>
                <span className={cn('h-2 w-2 shrink-0 rounded-full', topicDotClass(topic.color))} />
                <span className="truncate">{topic.name}</span>
              </span>
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}
