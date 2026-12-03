"use client";

import { useLanguage } from '@/lib/i18n/LanguageContext';
import type { LinkFocus } from '@/lib/linkManagerFocus';
import { cn } from '@/lib/utils';
import { BookOpen, FileCode, Link2, Unlink } from 'lucide-react';

interface Props {
  isDark: boolean;
  /** Auswahl in Code- oder Dokument-Panel; ohne Auswahl bleibt der Chip weg. */
  focus: LinkFocus | null;
  coupled: boolean;
  onToggle: () => void;
}

/** Zeigt, an welche Auswahl der Link-Manager gekoppelt ist, und koppelt ab oder wieder an (D-5). */
export function LinkManagerFocusChip({ isDark, focus, coupled, onToggle }: Props) {
  const { t } = useLanguage();
  if (!focus) return null;
  const Icon = focus.kind === 'code' ? FileCode : BookOpen;
  return (
    <div data-testid="link-manager-focus" className={cn('flex shrink-0 items-center gap-2 border-b px-3 py-1.5 text-xs @lg/linkmgr:px-4', isDark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
      <span className={cn('flex min-w-0 items-center gap-1.5', coupled ? 'text-ds-indigo-400' : isDark ? 'text-ds-zinc-500' : 'text-ds-zinc-500')}>
        <Icon className="h-3.5 w-3.5 shrink-0" aria-hidden />
        <span className="truncate" title={focus.filePath}>
          {coupled ? t('linkManagerView.focus.coupled', { name: focus.label }) : t('linkManagerView.focus.decoupled', { name: focus.label })}
        </span>
      </span>
      <button type="button" onClick={onToggle} aria-pressed={coupled}
        className={cn('ml-auto flex shrink-0 items-center gap-1 rounded-md px-2 py-1', isDark ? 'hover:bg-ds-zinc-800' : 'hover:bg-ds-zinc-100')}>
        {coupled ? <Unlink className="h-3 w-3" aria-hidden /> : <Link2 className="h-3 w-3" aria-hidden />}
        {coupled ? t('linkManagerView.focus.decouple') : t('linkManagerView.focus.couple')}
      </button>
    </div>
  );
}
