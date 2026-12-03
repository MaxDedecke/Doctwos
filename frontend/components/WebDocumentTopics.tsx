"use client";

import { api, API_URL } from '@/app/services/api';
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { orderTopicTree } from '@/lib/topicTree';
import { cn } from '@/lib/utils';
import type { TopicTreeEntry } from '@/types/domain';
import { ListTree, Plus, Tag } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTopicTree } from './ChatTopicFilter';

let adminCheck: Promise<boolean> | null = null;
/** Einmal je Seitenaufruf: Topics pflegen nur Admins (api/topics.py). */
function isAdmin(): Promise<boolean> {
  adminCheck ??= api.getMe().then(response => Boolean(response.data.is_admin || response.data.role === 'superuser')).catch(() => false);
  return adminCheck;
}

interface Props {
  theme: string;
  sourceId: number | string;
  indexKey: string;
  title: string;
  projectId: number | null;
  topics: TopicTreeEntry[];
}

/** Klassifizierung einer Seite (DRV S3): ihre Topics; Admins ordnen sie hier zu, auf Wunsch mit Unterseiten. */
export function WebDocumentTopics({ theme, sourceId, indexKey, title, projectId, topics }: Props) {
  const { t } = useLanguage();
  // Nach einer Zuordnung gilt die neu geladene Liste, bis die Seite andere Topics mitbringt.
  const [refreshed, setRefreshed] = useState<{ base: TopicTreeEntry[]; list: TopicTreeEntry[] } | null>(null);
  const assigned = refreshed?.base === topics ? refreshed.list : topics;
  const [admin, setAdmin] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const all = useTopicTree(admin ? projectId : undefined);
  useEffect(() => { let active = true; void isAdmin().then(value => { if (active) setAdmin(value); }); return () => { active = false; }; }, []);

  const assign = async (topic: TopicTreeEntry, includeChildren: boolean) => {
    setMessage(null);
    const scope = topic.project_id ? `?project_id=${topic.project_id}` : '';
    const res = await api.fetch(`${API_URL}/topics/${topic.id}/nodes${scope}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ node_type: 'document', node_id: 0, node_label: title, node_meta: { source_id: Number(sourceId), file_path: indexKey, include_children: includeChildren } }),
    });
    if (res.status === 409) { setMessage(t('webDocument.topicAlready')); return; }
    if (!res.ok) { setMessage(t('webDocument.topicFailed')); return; }
    const reloaded = await api.getDocumentTopics(sourceId, indexKey).catch(() => null);
    if (reloaded) setRefreshed({ base: topics, list: reloaded.data });
  };

  if (!assigned.length && !admin) return null;
  const menu = theme === 'dark' ? 'bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200' : 'bg-ds-white border-ds-zinc-200 text-ds-zinc-800';
  return (
    <div className="flex flex-wrap items-center gap-1 text-[0.6875rem]" data-testid="web-document-topics">
      <span className={theme === 'dark' ? 'text-ds-zinc-400' : 'text-ds-zinc-600'}>{t('webDocument.topics')}:</span>
      {assigned.map(topic => (
        <span key={topic.id} className="flex items-center gap-1 rounded bg-ds-violet-500/15 px-1.5 py-0.5 font-medium text-ds-violet-400" title={topic.path}>
          <Tag className="h-3 w-3" aria-hidden />{topic.path}
        </span>
      ))}
      {admin && all.length > 0 && (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button type="button" className="flex items-center gap-0.5 rounded border border-dashed border-ds-zinc-500/40 px-1.5 py-0.5 text-ds-zinc-500 hover:text-ds-violet-400" aria-label={t('webDocument.topicAssign')}>
              <Plus className="h-3 w-3" />{t('webDocument.topicAssign')}
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className={cn('max-h-80 w-72 overflow-y-auto text-xs', menu)}>
            <DropdownMenuLabel className="text-[0.5625rem] font-bold uppercase tracking-wider text-ds-zinc-500">{t('webDocument.topicAssign')}</DropdownMenuLabel>
            {orderTopicTree(all).map(({ topic, depth }) => (
              <div key={topic.id} className="flex items-center" style={{ paddingLeft: `${depth * 0.875}rem` }}>
                <DropdownMenuItem className="flex-1 text-xs" onClick={() => void assign(topic, false)}>{topic.name}</DropdownMenuItem>
                <DropdownMenuItem className="text-[0.625rem] text-ds-zinc-500" title={t('topicsPanel.includeChildrenTitle')} onClick={() => void assign(topic, true)}>
                  <ListTree className="h-3 w-3" />{t('topicsPanel.includeChildren')}
                </DropdownMenuItem>
              </div>
            ))}
            <DropdownMenuSeparator />
            <p className="px-2 py-1 text-[0.625rem] text-ds-zinc-500">{t('webDocument.topicAssignHint')}</p>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      {message && <span role="status" className="text-ds-amber-400">{message}</span>}
    </div>
  );
}
