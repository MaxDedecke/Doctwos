"use client";
import { api } from '@/app/services/api';
import {
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui/dropdown-menu";
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from "@/lib/utils";
import type { KnowledgeSource } from '@/types/domain';
import { Check, X } from 'lucide-react';
import { useEffect, useState } from 'react';

type Filters = Record<string, string>;

/** Setzt oder entfernt (``value`` null) einen Filter; ohne Filter bleibt ``null``. */
export function withSourceFilter(filters: Filters | null | undefined, name: string, value: string | null): Filters | null {
  const { [name]: _previous, ...rest } = filters ?? {};
  const next = value ? { ...rest, [name]: value } : rest;
  return Object.keys(next).length ? next : null;
}

function useFilterLabels() {
  const { t } = useLanguage();
  const name = (filter: string) => t(`chatView.sourceFilterNames.${filter}`);
  const value = (filter: string, raw: string) => (filter === 'state' ? t(`chatView.sourceFilterState.${raw}`) : raw);
  return { t, name, value };
}

interface FilterValue { value: string; count: number | null }

/** Werte eines Filters: feste Werte direkt, sonst aus dem Index der Quelle (häufigste zuerst, durchsuchbar). */
function FilterValues({ source, filter, fixed, chosen, onChoose }: {
  source: KnowledgeSource; filter: string; fixed: string[]; chosen: string | null; onChoose: (value: string | null) => void;
}) {
  const { t, value: label } = useFilterLabels();
  const [query, setQuery] = useState('');
  const [values, setValues] = useState<FilterValue[] | null>(fixed.length ? fixed.map(value => ({ value, count: null })) : null);

  useEffect(() => {
    if (fixed.length) return;
    let current = true;
    const timer = setTimeout(() => {
      api.getSourceFilterValues(source.id, filter, query)
        .then(response => { if (current) setValues(response.data.values); })
        .catch(() => { if (current) setValues([]); });
    }, query ? 250 : 0);
    return () => { current = false; clearTimeout(timer); };
  }, [source.id, filter, query, fixed.length]);

  const item = (value: string | null, text: string, count?: number | null) => (
    <DropdownMenuItem key={value ?? '\u0000all'} className="text-xs gap-2" onClick={() => onChoose(value)}>
      <Check className={cn("w-3.5 h-3.5 shrink-0", chosen === value ? "opacity-100" : "opacity-0")} />
      <span className="truncate">{text}</span>
      {count != null && <span className="ml-auto pl-2 text-[0.625rem] text-ds-zinc-500 tabular-nums">{count}</span>}
    </DropdownMenuItem>
  );

  return (
    <>
      {!fixed.length && (
        <input
          type="search"
          value={query}
          onChange={event => setQuery(event.target.value)}
          // Das Menü wertet Tasten als Schnellsuche aus; im Suchfeld sollen sie nur tippen.
          onKeyDown={event => event.stopPropagation()}
          placeholder={t('chatView.sourceFilterSearch')}
          aria-label={t('chatView.sourceFilterSearch')}
          className="mx-1 mb-1 w-[calc(100%-0.5rem)] rounded border border-ds-zinc-500/30 bg-transparent px-2 py-1 text-xs outline-none"
        />
      )}
      {item(null, t('chatView.sourceFilterAll'))}
      {chosen && !values?.some(entry => entry.value === chosen) && item(chosen, label(filter, chosen))}
      {values === null ? (
        <div className="px-2 py-1.5 text-xs text-ds-zinc-500 italic">{t('chatView.sourceFilterLoading')}</div>
      ) : values.length === 0 ? (
        <div className="px-2 py-1.5 text-xs text-ds-zinc-500 italic max-w-56">{t('chatView.sourceFilterNoValues')}</div>
      ) : (
        values.map(entry => item(entry.value, label(filter, entry.value), entry.count))
      )}
    </>
  );
}

/** Filter der fokussierten Quelle im +-Menü des Chats; welche es gibt, meldet der Server je Quelle (document_filters). */
export function ChatSourceFilterMenu({ source, available, onChange }: {
  source: KnowledgeSource; available: Record<string, string[]>; onChange: (filters: Filters | null) => void;
}) {
  const { t, name, value } = useFilterLabels();
  const names = Object.keys(available);
  if (!names.length) return null;
  const chosen = source.filters ?? {};
  return (
    <>
      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-[0.5625rem] font-bold uppercase tracking-wider text-ds-zinc-500">
        {t('chatView.sourceFilterTitle', { name: source.name })}
      </DropdownMenuLabel>
      {names.map(filter => (
        <DropdownMenuSub key={filter}>
          <DropdownMenuSubTrigger className="text-xs gap-2" data-testid={`chat-source-filter-${filter}`}>
            <span className="truncate">{name(filter)}</span>
            <span className="ml-auto truncate max-w-28 pl-2 text-ds-zinc-500">
              {chosen[filter] ? value(filter, chosen[filter]) : t('chatView.sourceFilterAll')}
            </span>
          </DropdownMenuSubTrigger>
          <DropdownMenuSubContent className="max-h-80 w-60 overflow-y-auto text-xs">
            <FilterValues
              source={source}
              filter={filter}
              fixed={available[filter]}
              chosen={chosen[filter] ?? null}
              onChoose={next => onChange(withSourceFilter(source.filters, filter, next))}
            />
          </DropdownMenuSubContent>
        </DropdownMenuSub>
      ))}
    </>
  );
}

/** Gesetzte Filter als kleine Marken am Quellen-Chip, jede einzeln entfernbar. */
export function ChatSourceFilterChips({ source, onChange }: {
  source: KnowledgeSource; onChange: (filters: Filters | null) => void;
}) {
  const { t, name, value } = useFilterLabels();
  return (
    <>
      {Object.entries(source.filters ?? {}).map(([filter, raw]) => (
        <span key={filter} data-testid="chat-source-filter-chip" className="flex shrink-0 items-center gap-0.5 rounded-sm bg-ds-blue-500/15 px-1">
          <span className="truncate max-w-[140px]">{t('chatView.sourceFilterChip', { label: name(filter), value: value(filter, raw) })}</span>
          <button
            type="button"
            className="rounded p-0.5"
            aria-label={t('chatView.sourceFilterRemove', { label: name(filter) })}
            onClick={() => onChange(withSourceFilter(source.filters, filter, null))}
          >
            <X className="w-2 h-2" />
          </button>
        </span>
      ))}
    </>
  );
}
