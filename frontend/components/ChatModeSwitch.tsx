"use client";
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

type ChatMode = 'normal' | 'evidence';

interface ChatModeSwitchProps {
  theme: string;
  /** Modus des laufenden Chats; gesetzt, sobald die erste Nachricht gesendet ist. */
  sessionChatMode: ChatMode | null;
  activeChatMode: ChatMode;
  onChange?: (mode: ChatMode) => void;
  disabled?: boolean;
}

const dot = (mode: ChatMode) => cn('h-1.5 w-1.5 shrink-0 rounded-full', mode === 'evidence' ? 'bg-ds-indigo-500' : 'bg-ds-zinc-500');

/**
 * Modus in der Eingabeleiste: vor der ersten Nachricht ein kleiner Umschalter, danach das
 * feste Abzeichen an derselben Stelle (der Modus eines Chats ändert sich nicht mehr).
 */
export function ChatModeSwitch({ theme, sessionChatMode, activeChatMode, onChange, disabled }: ChatModeSwitchProps) {
  const { t } = useLanguage();
  const isDark = theme === 'dark';
  const frame = cn(
    'inline-flex h-7 shrink-0 items-center rounded-lg border font-mono text-[0.625rem] font-semibold uppercase tracking-[0.16em] shadow-sm',
    isDark ? 'bg-ds-zinc-900/80 border-ds-zinc-800 text-ds-zinc-300' : 'bg-ds-white border-ds-zinc-200 text-ds-zinc-700'
  );

  if (sessionChatMode) {
    return (
      <span data-testid="chat-mode-badge" className={cn(frame, 'gap-1.5 px-2')}
        title={`${t('chatView.modeLabel')}: ${t(`chatView.mode.${sessionChatMode}Description`)}`}>
        <span aria-hidden="true" className={dot(sessionChatMode)} />
        <span className="sr-only">{t('chatView.modeLabel')}: </span>
        {t(`chatView.mode.${sessionChatMode}`)}
      </span>
    );
  }

  return (
    <div role="group" aria-label={t('chatView.modeLabel')} className={cn(frame, 'gap-0.5 p-0.5')}>
      {(['normal', 'evidence'] as const).map(mode => {
        const active = activeChatMode === mode;
        return (
          <button key={mode} type="button" aria-pressed={active} disabled={disabled}
            onClick={() => onChange?.(mode)} title={t(`chatView.mode.${mode}Description`)}
            className={cn(
              'inline-flex h-full items-center gap-1.5 rounded-md px-2 uppercase transition-colors disabled:opacity-60',
              'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ds-indigo-500',
              active
                ? (isDark ? 'bg-ds-zinc-800 text-ds-zinc-100' : 'bg-ds-zinc-100 text-ds-zinc-900')
                : (isDark ? 'text-ds-zinc-500 hover:text-ds-zinc-200' : 'text-ds-zinc-500 hover:text-ds-zinc-800')
            )}>
            {active && <span aria-hidden="true" className={dot(mode)} />}
            {t(`chatView.mode.${mode}`)}
          </button>
        );
      })}
    </div>
  );
}
