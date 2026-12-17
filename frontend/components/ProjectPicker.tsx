"use client";
import type { Project } from '@/types/domain';
import { DEFAULT_PROJECT_COLOR } from '@/lib/designTokens';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { Check, ChevronsUpDown, Layers, Search } from 'lucide-react';
import React, { useEffect, useId, useMemo, useRef, useState } from 'react';

interface ProjectPickerProps {
  theme: string;
  projects: Project[];
  selectedProject: Project | null;
  onSelect: (project: Project | null) => void;
}

const GENERAL = 'general';

export function projectInitials(name: string): string {
  const words = name.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  if (words.length === 0) return '?';
  const letters = words.length > 1 ? words[0][0] + words[1][0] : words[0].slice(0, 2);
  return letters.toUpperCase();
}

const INK_LIGHT = 'rgb(var(--ds-white))';
const INK_DARK = 'rgb(var(--ds-neutral-950))';

/** Helle oder dunkle Schrift, je nachdem, was auf der Projektfarbe besser lesbar ist. */
function inkFor(hex: string): string {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return INK_LIGHT;
  const n = parseInt(m[1], 16);
  const [r, g, b] = [(n >> 16) & 255, (n >> 8) & 255, n & 255].map(v => {
    const c = v / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return lum > 0.4 ? INK_DARK : INK_LIGHT;
}

function ProjectBadge({ project, size = 'md' }: { project: Project | null; size?: 'sm' | 'md' }) {
  const box = size === 'sm' ? 'h-5 w-5 text-[0.5625rem] rounded-[5px]' : 'h-6 w-6 text-[0.625rem] rounded-md';
  if (!project) {
    return (
      <span aria-hidden="true" className={cn(box, 'flex shrink-0 items-center justify-center bg-ds-zinc-500/15 text-ds-zinc-500')}>
        <Layers className={size === 'sm' ? 'h-3 w-3' : 'h-3.5 w-3.5'} />
      </span>
    );
  }
  const color = project.color || DEFAULT_PROJECT_COLOR;
  return (
    <span aria-hidden="true" className={cn(box, 'flex shrink-0 items-center justify-center font-bold tracking-tight')}
      style={{ backgroundColor: color, color: inkFor(color) }}>
      {projectInitials(project.name)}
    </span>
  );
}

/**
 * Projektauswahl im Header als Combobox (ARIA 1.2): Suchfeld oben, „Allgemein“ abgesetzt, Projekte mit
 * Initialen in ihrer Farbe. Pfeiltasten bewegen die Markierung, Enter wählt, Escape schließt.
 */
export function ProjectPicker({ theme, projects, selectedProject, onSelect }: ProjectPickerProps) {
  const { t } = useLanguage();
  const isDark = theme === 'dark';
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const listId = useId();

  const visible = useMemo(() => projects.filter(p => !p.is_archived), [projects]);
  const matches = useMemo(() => {
    const q = query.trim().toLowerCase();
    return q ? visible.filter(p => p.name.toLowerCase().includes(q)) : visible;
  }, [visible, query]);
  const showGeneral = !query.trim();
  const options: Array<Project | null> = useMemo(() => (showGeneral ? [null, ...matches] : matches), [showGeneral, matches]);
  const showSearch = visible.length > 5;

  const close = (refocus = true) => {
    setOpen(false);
    setQuery('');
    if (refocus) triggerRef.current?.focus();
  };

  const openList = () => {
    const current = options.findIndex(o => (o?.id ?? null) === (selectedProject?.id ?? null));
    setActive(Math.max(0, current));
    setOpen(true);
  };

  useEffect(() => {
    if (!open) return;
    (showSearch ? inputRef.current : listRef.current)?.focus();
    const onDown = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) close(false);
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView?.({ block: 'nearest' });
  }, [active]);

  const choose = (project: Project | null) => {
    onSelect(project);
    close();
  };

  const onKeyDown = (event: React.KeyboardEvent) => {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive(i => Math.min(options.length - 1, i + 1)); }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive(i => Math.max(0, i - 1)); }
    else if (event.key === 'Home') { event.preventDefault(); setActive(0); }
    else if (event.key === 'End') { event.preventDefault(); setActive(options.length - 1); }
    else if (event.key === 'Enter') { event.preventDefault(); if (options[active] !== undefined) choose(options[active]); }
    else if (event.key === 'Escape') { event.preventDefault(); close(); }
    else if (event.key === 'Tab') close(false);
  };

  const label = selectedProject?.name ?? t('page.generalContext');
  const optionId = (index: number) => `${listId}-opt-${index}`;

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={triggerRef}
        type="button"
        id="project-selector"
        aria-label={t('page.projectSelectorLabel')}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        onClick={() => (open ? close() : openList())}
        onKeyDown={event => {
          if (!open && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) { event.preventDefault(); openList(); }
        }}
        className={cn(
          'flex h-9 w-full min-w-[160px] max-w-[240px] md:max-w-none items-center gap-2 rounded-lg border pl-1.5 pr-2 text-[0.8125rem] font-medium outline-none transition-colors',
          'focus-visible:ring-2 focus-visible:ring-ds-indigo-500/40',
          isDark
            ? 'border-ds-zinc-800 bg-ds-zinc-900 text-ds-zinc-100 hover:border-ds-zinc-700 hover:bg-ds-zinc-850'
            : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-900 hover:border-ds-zinc-300 hover:bg-ds-zinc-50',
          open && (isDark ? 'border-ds-zinc-700 bg-ds-zinc-850' : 'border-ds-zinc-300 bg-ds-zinc-50'),
        )}
      >
        <ProjectBadge project={selectedProject} />
        <span className="min-w-0 flex-1 truncate text-left">{label}</span>
        <ChevronsUpDown className={cn('h-3.5 w-3.5 shrink-0', isDark ? 'text-ds-zinc-500' : 'text-ds-zinc-400')} />
      </button>

      {open && (
        <div
          className={cn(
            'absolute left-0 top-[calc(100%+6px)] z-50 w-72 overflow-hidden rounded-xl border shadow-xl animate-in fade-in-0 zoom-in-95 slide-in-from-top-1 duration-100',
            isDark ? 'border-ds-zinc-800 bg-ds-zinc-900 text-ds-zinc-200 shadow-ds-black/40' : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-800 shadow-ds-zinc-900/10',
          )}
        >
          {showSearch && (
            <div className={cn('flex items-center gap-2 border-b px-3', isDark ? 'border-ds-zinc-800' : 'border-ds-zinc-100')}>
              <Search className="h-3.5 w-3.5 shrink-0 text-ds-zinc-500" />
              <input
                ref={inputRef}
                type="text"
                role="combobox"
                aria-label={t('page.projectSearch')}
                aria-expanded="true"
                aria-controls={listId}
                aria-autocomplete="list"
                aria-activedescendant={options.length > 0 ? optionId(active) : undefined}
                value={query}
                onChange={event => { setQuery(event.target.value); setActive(0); }}
                onKeyDown={onKeyDown}
                placeholder={t('page.projectSearch')}
                className={cn(
                  'h-10 w-full bg-transparent text-[0.8125rem] outline-none',
                  isDark ? 'placeholder:text-ds-zinc-500' : 'placeholder:text-ds-zinc-400',
                )}
              />
            </div>
          )}
          <ul
            ref={listRef}
            id={listId}
            role="listbox"
            aria-label={t('page.projectSelectorLabel')}
            tabIndex={showSearch ? -1 : 0}
            aria-activedescendant={!showSearch && options.length > 0 ? optionId(active) : undefined}
            onKeyDown={showSearch ? undefined : onKeyDown}
            className="max-h-[min(22rem,60vh)] overflow-y-auto p-1.5 outline-none"
          >
            {options.length === 0 && (
              <li className="px-2.5 py-6 text-center text-xs text-ds-zinc-500">{t('page.projectNoMatch')}</li>
            )}
            {options.map((project, index) => {
              const selected = (project?.id ?? null) === (selectedProject?.id ?? null);
              const isActive = index === active;
              return (
                <React.Fragment key={project?.id ?? GENERAL}>
                  {showGeneral && index === 1 && (
                    <li role="presentation" className="px-2.5 pb-1 pt-2.5 text-[0.625rem] font-semibold uppercase tracking-wider text-ds-zinc-500">
                      {t('page.projectsHeading')}
                    </li>
                  )}
                  <li
                    id={optionId(index)}
                    data-index={index}
                    role="option"
                    aria-selected={selected}
                    onMouseMove={() => setActive(index)}
                    onMouseDown={event => event.preventDefault()}
                    onClick={() => choose(project)}
                    className={cn(
                      'flex cursor-pointer items-center gap-2.5 rounded-md px-2 py-1.5 text-[0.8125rem]',
                      isActive && (isDark ? 'bg-ds-zinc-800 text-ds-zinc-50' : 'bg-ds-zinc-100 text-ds-zinc-950'),
                      selected && 'font-medium',
                    )}
                  >
                    <ProjectBadge project={project} size="sm" />
                    <span className="min-w-0 flex-1 truncate">{project?.name ?? t('page.generalContext')}</span>
                    {selected && <Check className="h-3.5 w-3.5 shrink-0 text-ds-indigo-500" />}
                  </li>
                </React.Fragment>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}
