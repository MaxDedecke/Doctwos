"use client";
import { api } from '@/app/services/api';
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
} from "@/components/ui/dropdown-menu";
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from "@/lib/utils";
import type { KnowledgeSource } from '@/types/domain';
import { Ban, Check, Filter, X } from 'lucide-react';
import { useEffect, useState } from 'react';

type Filters = Record<string, string[]>;

/** Auswahlwert „ohne Angabe“ (z. B. nicht zugewiesen); gleich ``NONE_VALUE`` in ``codena_models.document_filters``. */
export const NONE_VALUE = '__none__';

/** Vor dem Filternamen: der Filter schließt seine Werte aus („alle außer“); gleich ``EXCLUDE_PREFIX`` im Server. */
export const EXCLUDE_PREFIX = '!';

/** (Filtername, ausschließend) eines Schlüssels der Auswahl. */
export function sourceFilterKey(key: string): { name: string; exclude: boolean } {
  return key.startsWith(EXCLUDE_PREFIX) ? { name: key.slice(EXCLUDE_PREFIX.length), exclude: true } : { name: key, exclude: false };
}

/** Gewählte Werte eines Filters, gleich ob einschließend oder ausschließend gesetzt. */
export function sourceFilterValues(filters: Filters | null | undefined, name: string): string[] {
  return filters?.[name] ?? filters?.[EXCLUDE_PREFIX + name] ?? [];
}

export function isSourceFilterExcluded(filters: Filters | null | undefined, name: string): boolean {
  return Boolean(filters?.[EXCLUDE_PREFIX + name]?.length);
}

/** Setzt die Werte eines Filters (leer entfernt ihn); ohne Filter bleibt ``null``. */
export function withSourceFilter(
  filters: Filters | null | undefined, name: string, values: string[],
  exclude = isSourceFilterExcluded(filters, name),
): Filters | null {
  const { [name]: _included, [EXCLUDE_PREFIX + name]: _excluded, ...rest } = filters ?? {};
  const next = values.length ? { ...rest, [exclude ? EXCLUDE_PREFIX + name : name]: values } : rest;
  return Object.keys(next).length ? next : null;
}

/** Nimmt einen Wert in die Auswahl eines Filters auf oder wieder heraus (Mehrfachauswahl, „oder“ bzw. „weder … noch“). */
export function toggleSourceFilterValue(
  filters: Filters | null | undefined, name: string, value: string,
  exclude = isSourceFilterExcluded(filters, name),
): Filters | null {
  const current = sourceFilterValues(filters, name);
  const values = current.includes(value) ? current.filter(entry => entry !== value) : [...current, value];
  return withSourceFilter(filters, name, values, exclude);
}

function useFilterLabels() {
  const { t } = useLanguage();
  const name = (filter: string) => t(`chatView.sourceFilterNames.${filter}`);
  const value = (filter: string, raw: string) => {
    if (raw === NONE_VALUE) return t(filter === 'assignee' ? 'chatView.sourceFilterUnassigned' : 'chatView.sourceFilterNone');
    return filter === 'state' ? t(`chatView.sourceFilterState.${raw}`) : raw;
  };
  return { t, name, value };
}

interface FilterValue { value: string; count: number | null }

/** Werte eines Filters: feste Werte direkt, sonst aus dem Index der Quelle (häufigste zuerst, durchsuchbar).
 *  Oben wählt „Nur diese | Alle außer“, ob die gewählten Werte gelten oder ausgeschlossen werden. */
function FilterValues({ source, filter, fixed, chosen, exclude, onToggle, onClear, onMode }: {
  source: KnowledgeSource; filter: string; fixed: string[]; chosen: string[]; exclude: boolean;
  onToggle: (value: string) => void; onClear: () => void; onMode: (exclude: boolean) => void;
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

  // Gewählte Werte bleiben sichtbar, auch wenn die Suche sie gerade nicht trifft.
  const listed = values ?? [];
  const missing = chosen.filter(value => !listed.some(entry => entry.value === value)).map(value => ({ value, count: null }));

  const MarkIcon = exclude ? Ban : Check;
  return (
    <>
      <div role="radiogroup" aria-label={t('chatView.sourceFilterModeLabel')} className="mx-1 mb-1 grid grid-cols-2 gap-0.5 rounded border border-ds-zinc-500/30 p-0.5">
        {[false, true].map(mode => (
          <button
            key={String(mode)}
            type="button"
            role="radio"
            aria-checked={exclude === mode}
            data-testid={`chat-source-filter-mode-${mode ? 'exclude' : 'include'}`}
            onClick={() => onMode(mode)}
            onKeyDown={event => event.stopPropagation()}
            className={cn(
              "rounded px-1.5 py-0.5 text-[0.6875rem] transition-colors",
              exclude === mode ? "bg-ds-blue-500/15 text-ds-blue-500 font-medium" : "text-ds-zinc-500 hover:text-ds-zinc-300",
            )}
          >
            {t(mode ? 'chatView.sourceFilterModeExclude' : 'chatView.sourceFilterModeInclude')}
          </button>
        ))}
      </div>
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
      {/* Mehrfachauswahl: Das Menü bleibt nach einem Klick offen (preventDefault in onSelect). */}
      <DropdownMenuItem className="text-xs gap-2" onSelect={event => event.preventDefault()} onClick={onClear}>
        <Check className={cn("w-3.5 h-3.5 shrink-0", chosen.length ? "opacity-0" : "opacity-100")} />
        <span className="truncate">{t('chatView.sourceFilterAll')}</span>
      </DropdownMenuItem>
      {[...missing, ...listed].map(entry => (
        <DropdownMenuItem
          key={entry.value}
          className="text-xs gap-2"
          role="menuitemcheckbox"
          aria-checked={chosen.includes(entry.value)}
          onSelect={event => event.preventDefault()}
          onClick={() => onToggle(entry.value)}
        >
          <MarkIcon className={cn("w-3.5 h-3.5 shrink-0", chosen.includes(entry.value) ? "opacity-100" : "opacity-0", exclude && "text-ds-red-500")} />
          <span className="truncate">{label(filter, entry.value)}</span>
          {entry.count != null && <span className="ml-auto pl-2 text-[0.625rem] text-ds-zinc-500 tabular-nums">{entry.count}</span>}
        </DropdownMenuItem>
      ))}
      {values === null ? (
        <div className="px-2 py-1.5 text-xs text-ds-zinc-500 italic">{t('chatView.sourceFilterLoading')}</div>
      ) : values.length === 0 && !missing.length ? (
        <div className="px-2 py-1.5 text-xs text-ds-zinc-500 italic max-w-56">{t('chatView.sourceFilterNoValues')}</div>
      ) : null}
    </>
  );
}

/** Filter-Symbol neben dem +: erscheint nur bei angehefteter Quelle mit Filtern; welche es gibt, meldet der
 *  Server je Quelle (document_filters). Je Filter eine Zeile: Name links, gewählte Werte rechtsbündig. */
export function ChatSourceFilterButton({ theme, source, available, onChange }: {
  theme: string; source: KnowledgeSource; available: Record<string, string[]>; onChange: (filters: Filters | null) => void;
}) {
  const { t, name, value } = useFilterLabels();
  // Modus eines Filters, solange er noch keinen Wert hat (mit Werten steht er im Schlüssel der Auswahl).
  const [pendingExclude, setPendingExclude] = useState<Record<string, boolean>>({});
  const names = Object.keys(available);
  if (!names.length) return null;
  const chosen = source.filters ?? {};
  const active = Object.values(chosen).filter(values => values.length).length;
  const excluded = (filter: string) =>
    sourceFilterValues(chosen, filter).length ? isSourceFilterExcluded(chosen, filter) : Boolean(pendingExclude[filter]);
  const summary = (filter: string) => {
    const values = sourceFilterValues(chosen, filter);
    if (!values.length) return t('chatView.sourceFilterAll');
    const shown = values.length === 1 ? value(filter, values[0]) : t('chatView.sourceFilterMore', { value: value(filter, values[0]), count: values.length - 1 });
    return isSourceFilterExcluded(chosen, filter) ? t('chatView.sourceFilterExcept', { value: shown }) : shown;
  };
  const setMode = (filter: string, exclude: boolean) => {
    setPendingExclude(previous => ({ ...previous, [filter]: exclude }));
    const values = sourceFilterValues(chosen, filter);
    if (values.length && exclude !== isSourceFilterExcluded(chosen, filter)) onChange(withSourceFilter(source.filters, filter, values, exclude));
  };
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          id="chat-source-filter-btn"
          title={t('chatView.sourceFilterTitle', { name: source.name })}
          aria-label={t('chatView.sourceFilterTitle', { name: source.name })}
          className={cn(
            "relative h-7 w-7 shrink-0 flex items-center justify-center rounded-lg border transition-all",
            active
              ? "border-ds-blue-500/40 bg-ds-blue-500/10 text-ds-blue-500"
              : theme === 'dark' ? "bg-ds-zinc-900/80 border-ds-zinc-800 text-ds-zinc-300 hover:bg-ds-zinc-800/40" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-700 hover:bg-ds-zinc-50"
          )}
        >
          <Filter className="w-3.5 h-3.5" />
          {active > 0 && (
            <span data-testid="chat-source-filter-count" className="absolute -top-1 -right-1 min-w-[14px] h-[14px] px-0.5 rounded-full bg-ds-blue-500 text-ds-white text-[0.5625rem] font-bold leading-[14px] text-center">
              {active}
            </span>
          )}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        className={cn("w-72", theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800")}
      >
        <DropdownMenuLabel className="text-[0.5625rem] font-bold uppercase tracking-wider text-ds-zinc-500 truncate">
          {t('chatView.sourceFilterTitle', { name: source.name })}
        </DropdownMenuLabel>
        {names.map(filter => (
          <DropdownMenuSub key={filter}>
            <DropdownMenuSubTrigger className="text-xs gap-3" data-testid={`chat-source-filter-${filter}`}>
              <span className="flex-1 truncate">{name(filter)}</span>
              <span className={cn("max-w-32 truncate text-right", sourceFilterValues(chosen, filter).length ? "text-ds-blue-500 font-medium" : "text-ds-zinc-500")}>
                {summary(filter)}
              </span>
            </DropdownMenuSubTrigger>
            <DropdownMenuSubContent className={cn("max-h-80 w-64 overflow-y-auto text-xs", theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-200" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800")}>
              <FilterValues
                source={source}
                filter={filter}
                fixed={available[filter]}
                chosen={sourceFilterValues(chosen, filter)}
                exclude={excluded(filter)}
                onToggle={next => onChange(toggleSourceFilterValue(source.filters, filter, next, excluded(filter)))}
                onClear={() => onChange(withSourceFilter(source.filters, filter, []))}
                onMode={mode => setMode(filter, mode)}
              />
            </DropdownMenuSubContent>
          </DropdownMenuSub>
        ))}
        {active > 0 && (
          <>
            <DropdownMenuSeparator />
            <DropdownMenuItem className="text-xs gap-2 text-ds-zinc-500" onClick={() => onChange(null)}>
              <X className="w-3.5 h-3.5 shrink-0" />
              {t('chatView.sourceFilterReset')}
            </DropdownMenuItem>
          </>
        )}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Gesetzte Filter als kleine Marken am Quellen-Chip, jede einzeln entfernbar. */
export function ChatSourceFilterChips({ source, onChange }: {
  source: KnowledgeSource; onChange: (filters: Filters | null) => void;
}) {
  const { t, name, value } = useFilterLabels();
  return (
    <>
      {Object.entries(source.filters ?? {}).map(([key, values]) => {
        const { name: filter, exclude } = sourceFilterKey(key);
        const listed = values.map(raw => value(filter, raw));
        const shown = exclude
          ? t('chatView.sourceFilterExcept', { value: listed.join(', ') })
          : listed.join(t('chatView.sourceFilterOr'));
        return (
          <span key={key} data-testid="chat-source-filter-chip" title={shown} className={cn("flex shrink-0 items-center gap-0.5 rounded-sm px-1", exclude ? "bg-ds-red-500/15" : "bg-ds-blue-500/15")}>
            <span className="truncate max-w-[160px]">{t('chatView.sourceFilterChip', { label: name(filter), value: shown })}</span>
            <button
              type="button"
              className="rounded p-0.5"
              aria-label={t('chatView.sourceFilterRemove', { label: name(filter) })}
              onClick={() => onChange(withSourceFilter(source.filters, filter, []))}
            >
              <X className="w-2 h-2" />
            </button>
          </span>
        );
      })}
    </>
  );
}
