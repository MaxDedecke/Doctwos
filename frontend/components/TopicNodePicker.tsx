"use client";

import React, { useEffect, useRef, useState } from 'react';
import { AlertCircle, Database, FileCode, FileText, GitBranch, Layers, Loader2, Search, Tag, X } from 'lucide-react';
import { api, API_URL } from '@/app/services/api';
import { getEntityTypeLabel } from '@/lib/graphTaxonomy';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { KnowledgeNodeIcon } from './KnowledgeNodeIcon';

export const NODE_TYPES = [
  { key: 'project',          labelKey: 'topicsPanel.nodeTypes.project',          Icon: GitBranch, iconCls: 'text-ds-sky-500'     },
  { key: 'entity',           labelKey: 'topicsPanel.nodeTypes.entity',           Icon: FileCode,  iconCls: 'text-ds-indigo-400'  },
  { key: 'document',         labelKey: 'topicsPanel.nodeTypes.document',         Icon: FileText,  iconCls: 'text-ds-emerald-500' },
  { key: 'knowledge_source', labelKey: 'topicsPanel.nodeTypes.knowledgeSource',  Icon: Database,  iconCls: 'text-ds-amber-500'   },
] as const;

type NodeTypeKey = typeof NODE_TYPES[number]['key'];
type PickerType = 'all' | NodeTypeKey;

export interface NodeSearchResult {
  node_type: string;
  node_id: number;
  node_label: string;
  node_url: string | null;
  node_meta: Record<string, unknown> | null;
}

const ALL_TYPES = NODE_TYPES.map(type => type.key).join(',');
const PER_TYPE_LIMIT = 15;
const DEBOUNCE_MS = 250;

/** Datei, Zeile bzw. Ordner und Quelltyp, damit gleichnamige Treffer unterscheidbar sind. */
export function resultContext(result: NodeSearchResult): { short: string; full: string } {
  const meta = result.node_meta ?? {};
  const path = typeof meta.file_path === 'string' ? meta.file_path : '';
  if (result.node_type === 'entity' && path) {
    const line = typeof meta.start_line === 'number' ? `:${meta.start_line}` : '';
    return { short: `${path.split('/').pop()}${line}`, full: `${path}${line}` };
  }
  if (result.node_type === 'document') {
    const folder = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '';
    const kind = typeof meta.source_type === 'string' ? meta.source_type : '';
    const short = [kind, folder].filter(Boolean).join(' · ');
    return { short, full: [kind, path].filter(Boolean).join(' · ') };
  }
  return { short: '', full: '' };
}

interface Props {
  theme: string;
  projectId?: number;
  topicId: number;
  onAttached: (node: NodeSearchResult & { id: number; topic_id: number }) => void;
  onClose: () => void;
}

/** Projekte, Code-Objekte, Dokumente und Quellen suchen und einem Topic zuordnen. */
export function TopicNodePicker({ theme, projectId, topicId, onAttached, onClose }: Props) {
  const isDark = theme === 'dark';
  const { t, language } = useLanguage();
  const [type, setType] = useState<PickerType>('all');
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<NodeSearchResult[]>([]);
  const [hidden, setHidden] = useState(0);
  const [state, setState] = useState<'idle' | 'searching' | 'done' | 'failed'>('idle');
  const [error, setError] = useState('');
  const requestRef = useRef(0);
  const scope = projectId ? `?project_id=${projectId}` : '';

  // Ohne Suchtext nur dort listen, wo die Menge klein ist (Projekte, Quellen).
  const browsable = type === 'project' || type === 'knowledge_source';
  useEffect(() => {
    const request = ++requestRef.current;
    const timer = setTimeout(async () => {
      if (!query.trim() && !browsable) {
        setResults([]); setHidden(0); setState('idle');
        return;
      }
      setState('searching');
      const params = new URLSearchParams({
        q: query, types: type === 'all' ? ALL_TYPES : type, limit: String(PER_TYPE_LIMIT), with_counts: 'true',
      });
      if (projectId) params.set('project_id', String(projectId));
      try {
        const res = await api.fetch(`${API_URL}/topics/search-nodes?${params}`);
        if (!res.ok) throw new Error(String(res.status));
        const body = await res.json();
        if (request !== requestRef.current) return;
        const items: NodeSearchResult[] = Array.isArray(body) ? body : body.items ?? [];
        const counts: Record<string, number> = Array.isArray(body) ? {} : body.counts ?? {};
        const total = Object.values(counts).reduce((sum, count) => sum + count, 0);
        setResults(items);
        setHidden(Math.max(0, total - items.length));
        setState('done');
      } catch {
        if (request !== requestRef.current) return;
        setResults([]); setHidden(0); setState('failed');
      }
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [query, type, browsable, projectId]);

  const attach = async (result: NodeSearchResult) => {
    setError('');
    try {
      const res = await api.fetch(`${API_URL}/topics/${topicId}/nodes${scope}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          node_type: result.node_type, node_id: result.node_id, node_label: result.node_label,
          node_url: result.node_url, node_meta: result.node_meta,
        }),
      });
      if (res.status === 409) { setError(t('topicsPanel.errors.alreadyLinked')); return; }
      if (!res.ok) { setError(t('topicsPanel.errors.linkFailed')); return; }
      onAttached(await res.json());
      setResults(current => current.filter(item => !(item.node_type === result.node_type && item.node_id === result.node_id)));
    } catch { setError(t('topicsPanel.errors.networkError')); }
  };

  const subText = 'text-ds-zinc-500';
  const chip = (active: boolean) => cn(
    'flex items-center gap-1 text-[0.6875rem] px-2 py-1 rounded-md border transition-colors',
    active
      ? isDark ? 'bg-ds-zinc-700 border-ds-zinc-500 text-ds-zinc-100' : 'bg-ds-zinc-200 border-ds-zinc-400 text-ds-zinc-900'
      : isDark ? 'border-ds-zinc-700 text-ds-zinc-500 hover:bg-ds-zinc-800' : 'border-ds-zinc-200 text-ds-zinc-500 hover:bg-ds-zinc-100',
  );
  const placeholder = type === 'all'
    ? t('topicsPanel.searchAllPlaceholder')
    : t('topicsPanel.searchTypePlaceholder', { type: t(NODE_TYPES.find(n => n.key === type)!.labelKey) });

  return (
    <div className="pb-1 space-y-2">
      <div className="flex gap-1.5 flex-wrap">
        <button type="button" aria-pressed={type === 'all'} onClick={() => setType('all')} className={chip(type === 'all')}>
          <Layers className="w-3 h-3" />{t('topicsPanel.nodeTypes.all')}
        </button>
        {NODE_TYPES.map(({ key, labelKey, Icon, iconCls }) => (
          <button key={key} type="button" aria-pressed={type === key} onClick={() => setType(key)} className={chip(type === key)}>
            <Icon className={cn('w-3 h-3', type === key ? iconCls : '')} />{t(labelKey)}
          </button>
        ))}
        <button type="button" aria-label={t('topicsPanel.cancelButton')} onClick={onClose}
          className={cn('ml-auto p-1 rounded-md', isDark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800' : 'text-ds-zinc-500 hover:bg-ds-zinc-100')}>
          <X className="w-3.5 h-3.5" />
        </button>
      </div>

      <div className="relative">
        <Search className={cn('absolute left-2 top-1/2 -translate-y-1/2 w-3 h-3', subText)} />
        <input
          type="text" placeholder={placeholder} value={query} autoFocus
          onChange={event => setQuery(event.target.value)}
          onKeyDown={event => { if (event.key === 'Escape') onClose(); }}
          className={cn('w-full text-xs rounded-md pl-7 pr-3 py-1.5 border focus:outline-none', isDark
            ? 'bg-ds-zinc-800 border-ds-zinc-700 text-ds-zinc-200 placeholder:text-ds-zinc-600 focus:border-ds-zinc-500'
            : 'bg-ds-white border-ds-zinc-300 text-ds-zinc-900 placeholder:text-ds-zinc-400 focus:border-ds-zinc-400')}
        />
        {state === 'searching' && <Loader2 className={cn('absolute right-2 top-1/2 -translate-y-1/2 w-3 h-3 animate-spin', subText)} />}
      </div>

      {results.length > 0 && (
        <ul className={cn('max-h-64 overflow-y-auto rounded-md border', isDark ? 'border-ds-zinc-700 bg-ds-zinc-800' : 'border-ds-zinc-200 bg-ds-white')}>
          {results.map(result => {
            const nodeType = NODE_TYPES.find(n => n.key === result.node_type);
            const Icon = nodeType?.Icon ?? Tag;
            const context = resultContext(result);
            const kind = typeof result.node_meta?.type === 'string' && result.node_type === 'entity'
              ? getEntityTypeLabel(result.node_meta.type, language) : '';
            return (
              <li key={`${result.node_type}-${result.node_id}`}>
                <button type="button" onClick={() => void attach(result)} title={context.full || undefined}
                  className={cn('w-full text-left px-3 py-1.5 text-xs flex items-center gap-2 border-b last:border-0',
                    isDark ? 'border-ds-zinc-700 text-ds-zinc-300 hover:bg-ds-zinc-700' : 'border-ds-zinc-100 text-ds-zinc-700 hover:bg-ds-zinc-100')}>
                  {result.node_type === 'project'
                    ? <Icon className={cn('w-3.5 h-3.5 shrink-0', nodeType?.iconCls)} />
                    : <KnowledgeNodeIcon node={result} className={cn('w-3.5 h-3.5 shrink-0', nodeType?.iconCls)} />}
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">{result.node_label}</span>
                    {context.short && <span className={cn('block truncate text-[0.625rem]', subText)}>{context.short}</span>}
                  </span>
                  {kind && <span className={cn('text-[0.625rem] shrink-0', subText)}>{kind}</span>}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {state === 'done' && results.length === 0 && (
        <p className={cn('text-[0.625rem]', subText)}>{t('topicsPanel.noResults')}</p>
      )}
      {hidden > 0 && <p className={cn('text-[0.625rem]', subText)}>{t('topicsPanel.moreResults', { count: hidden })}</p>}
      {state === 'failed' && (
        <p className="text-[0.625rem] text-ds-red-500 flex items-center gap-1"><AlertCircle className="w-3 h-3" />{t('topicsPanel.searchFailed')}</p>
      )}
      {error && (
        <p className="text-[0.625rem] text-ds-red-500 flex items-center gap-1"><AlertCircle className="w-3 h-3" />{error}</p>
      )}
    </div>
  );
}
