"use client";
import type { KnowledgeSource, Project } from '@/types/domain';

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useTopicTree } from '@/components/ChatTopicFilter';
import { setChatTopics, toggleChatTopic, useChatTopics } from '@/lib/chatTopicFilter';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree } from '@/lib/topicTree';
import { cn } from '@/lib/utils';
import { Bookmark, Check, Database, Paperclip, Plus, Tag, X } from 'lucide-react';
import { SourceIcon } from './SourceIcon';

interface ChatComposerMenuProps {
  theme: string;
  selectedProject: Project | null;
  selectedSource: KnowledgeSource | null;
  sources: KnowledgeSource[];
  onSourceChange: (source: KnowledgeSource | null) => void;
  onAttach: () => void;
  onSavedQueries: () => void;
}

/**
 * Alles, was man nur gelegentlich braucht, hinter einem „+“: Datei anhängen, Wissensquelle,
 * Topics und gespeicherte Abfragen. Aktive Auswahl bleibt als Chip über dem Eingabefeld sichtbar;
 * der Punkt am „+“ sagt, dass etwas gewählt ist. Untermenüs hängen an der Unterkante ihres Eintrags und wachsen
 * nur nach oben, weil die Leiste am unteren Bildschirmrand sitzt.
 */
export function ChatComposerMenu({ theme, selectedProject, selectedSource, sources, onSourceChange, onAttach, onSavedQueries }: ChatComposerMenuProps) {
  const { t } = useLanguage();
  const projectId = selectedProject?.id;
  const topics = useTopicTree(projectId);
  const chosenTopics = useChatTopics(projectId);
  const isDark = theme === 'dark';
  const panel = isDark ? 'bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200' : 'bg-ds-white border-ds-zinc-200 text-ds-zinc-800';
  const active = Boolean(selectedSource) || chosenTopics.length > 0;

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button type="button" id="chat-focus-more-btn" title={t('chatView.composerMenu')} aria-label={t('chatView.composerMenu')}
          className={cn(
            'relative flex h-7 w-7 shrink-0 items-center justify-center rounded-lg transition-colors',
            isDark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800 hover:text-ds-zinc-100' : 'text-ds-zinc-500 hover:bg-ds-zinc-100 hover:text-ds-zinc-900'
          )}>
          <Plus className="h-4 w-4" />
          {active && <span data-testid="chat-menu-active" className="absolute right-0.5 top-0.5 h-1.5 w-1.5 rounded-full bg-ds-indigo-500" />}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top" className={cn('w-72', panel)}>
        <DropdownMenuItem className="gap-2 text-xs" onClick={onAttach}>
          <Paperclip className="h-3.5 w-3.5 shrink-0" />
          {t('chatView.attachFiles')}
        </DropdownMenuItem>

        <DropdownMenuSub>
          <DropdownMenuSubTrigger className="gap-2 text-xs">
            <Database className="h-3.5 w-3.5 shrink-0" />
            <span className="truncate">{selectedSource ? t('chatView.menuSourceChosen', { name: selectedSource.name }) : t('chatView.menuSource')}</span>
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent align="end" className={cn('max-h-[min(24rem,var(--radix-dropdown-menu-content-available-height))] w-64 overflow-y-auto', panel)}>
            <DropdownMenuLabel className="text-[0.5625rem] font-bold uppercase tracking-wider text-ds-zinc-500">
              {selectedProject ? t('chatView.sourcesForProject', { name: selectedProject.name }) : t('chatView.globalSources')}
            </DropdownMenuLabel>
            <DropdownMenuItem className="gap-2 text-xs" onClick={() => onSourceChange(null)}>
              <Check className={cn('h-3.5 w-3.5 shrink-0', selectedSource ? 'opacity-0' : 'opacity-100')} />
              {t('chatView.noKnowledgeSource')}
            </DropdownMenuItem>
            {sources.map(source => (
              <DropdownMenuItem key={source.id} className="gap-2 text-xs" onClick={() => onSourceChange(source)}>
                <Check className={cn('h-3.5 w-3.5 shrink-0', selectedSource?.id === source.id ? 'opacity-100' : 'opacity-0')} />
                <SourceIcon type={source.type} iconUrl={source.instance_icon} className="h-3.5 w-3.5" />
                <span className="truncate">{source.name} ({source.type})</span>
              </DropdownMenuItem>
            ))}
          </DropdownMenuSubContent>
        </DropdownMenuSub>

        {topics.length > 0 && (
          <DropdownMenuSub>
            <DropdownMenuSubTrigger className="gap-2 text-xs">
              <Tag className="h-3.5 w-3.5 shrink-0" />
              <span className="truncate">{t('chatView.topicFilterTitle')}</span>
              {chosenTopics.length > 0 && <span className="ml-1 rounded-full bg-ds-violet-500 px-1.5 text-[0.5625rem] font-bold text-ds-white">{chosenTopics.length}</span>}
            </DropdownMenuSubTrigger>
            <DropdownMenuSubContent align="end" className={cn('max-h-[min(24rem,var(--radix-dropdown-menu-content-available-height))] w-72 overflow-y-auto', panel)}>
              <p className="px-2 py-1 text-[0.625rem] text-ds-zinc-500">{t('chatView.topicFilterHint')}</p>
              {orderTopicTree(topics).map(({ topic, depth }) => {
                const checked = chosenTopics.some(entry => entry.id === topic.id);
                return (
                  <DropdownMenuItem key={topic.id} role="menuitemcheckbox" aria-checked={checked} className="gap-2 text-xs"
                    onSelect={event => event.preventDefault()}
                    onClick={() => toggleChatTopic(projectId, { id: topic.id, path: topic.path })}
                    style={{ paddingLeft: `${0.5 + depth * 0.875}rem` }}>
                    <Check className={cn('h-3.5 w-3.5 shrink-0', checked ? 'opacity-100' : 'opacity-0')} />
                    <span className="truncate">{topic.name}</span>
                  </DropdownMenuItem>
                );
              })}
              {chosenTopics.length > 0 && (
                <>
                  <DropdownMenuSeparator />
                  <DropdownMenuItem className="gap-2 text-xs text-ds-zinc-500" onClick={() => setChatTopics(projectId, [])}>
                    <X className="h-3.5 w-3.5 shrink-0" />
                    {t('chatView.sourceFilterReset')}
                  </DropdownMenuItem>
                </>
              )}
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        )}

        <DropdownMenuSeparator />
        <DropdownMenuItem id="chat-saved-queries-btn" className="gap-2 text-xs" onClick={onSavedQueries}>
          <Bookmark className="h-3.5 w-3.5 shrink-0" />
          {t('savedQueries.title')}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
