"use client";

import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';
import { WEB_FIND_MESSAGE, WEB_FIND_OPEN_MESSAGE, WEB_FIND_RESULT_MESSAGE } from '@/lib/webDocumentFind';
import { ChevronDown, ChevronUp, Search, X } from 'lucide-react';
import { useEffect, useRef, useState, type RefObject } from 'react';

interface Props {
  theme: string;
  frame: RefObject<HTMLIFrameElement | null>;
  /** Steigt bei jedem Neuladen des iframes; der Suchtext wird dann erneut gesendet. */
  frameLoads: number;
  /** Strg+F im Kopf der Ansicht öffnet die Leiste (Zähler steigt). */
  openRequests: number;
}

/** Suchleiste der Webansicht: Treffer im Dokument markieren, zählen und der Reihe nach anspringen. */
export function WebDocumentFindBar({ theme, frame, frameLoads, openRequests }: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [result, setResult] = useState<{ count: number; index: number } | null>(null);
  const [seenRequests, setSeenRequests] = useState(openRequests);
  const input = useRef<HTMLInputElement | null>(null);
  const dark = theme === 'dark';

  if (openRequests !== seenRequests) {
    setSeenRequests(openRequests);
    setOpen(true);
  }

  const send = (text: string, step = 0) => {
    frame.current?.contentWindow?.postMessage({ type: WEB_FIND_MESSAGE, query: text, step }, '*');
  };

  useEffect(() => {
    const handle = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow) return;
      if (event.data?.type === WEB_FIND_OPEN_MESSAGE) {
        setOpen(true);
        requestAnimationFrame(() => input.current?.select());
      } else if (event.data?.type === WEB_FIND_RESULT_MESSAGE) {
        setResult({ count: Number(event.data.count) || 0, index: Number(event.data.index) });
      }
    };
    window.addEventListener('message', handle);
    return () => window.removeEventListener('message', handle);
  }, [frame]);

  useEffect(() => {
    if (open) input.current?.focus();
  }, [open, openRequests]);

  // Nach dem Neuladen (Theme, Fundstelle) sind die Markierungen weg.
  useEffect(() => {
    if (open && query) send(query);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- nur beim Neuladen des iframes
  }, [frameLoads]);

  const close = () => {
    setOpen(false);
    setQuery('');
    setResult(null);
    send('');
  };

  if (!open) {
    return (
      <button type="button" onClick={() => setOpen(true)} title={t('webDocument.find.open')} aria-label={t('webDocument.find.open')}
        className={cn('rounded p-1', dark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800' : 'text-ds-zinc-600 hover:bg-ds-zinc-100')}>
        <Search className="h-3.5 w-3.5" />
      </button>
    );
  }

  const status = !query ? '' : result && result.count ? t('webDocument.find.count', { index: result.index + 1, count: result.count }) : t('webDocument.find.none');
  return (
    <div role="search" className={cn('flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[0.6875rem]', dark ? 'border-ds-zinc-700 bg-ds-zinc-900' : 'border-ds-zinc-300 bg-ds-white')}>
      <Search className="h-3 w-3 shrink-0 text-ds-zinc-500" aria-hidden />
      <input ref={input} value={query} maxLength={200} aria-label={t('webDocument.find.label')} placeholder={t('webDocument.find.placeholder')}
        onChange={event => { setQuery(event.target.value); send(event.target.value); }}
        onKeyDown={event => {
          if (event.key === 'Enter') { event.preventDefault(); send(query, event.shiftKey ? -1 : 1); }
          else if (event.key === 'Escape') { event.preventDefault(); close(); }
        }}
        className="w-36 bg-transparent outline-none" />
      <span className="min-w-[3.5rem] text-right tabular-nums text-ds-zinc-500" aria-live="polite">{status}</span>
      <button type="button" onClick={() => send(query, -1)} disabled={!result?.count} aria-label={t('webDocument.find.previous')} className="rounded p-0.5 disabled:opacity-40"><ChevronUp className="h-3.5 w-3.5" /></button>
      <button type="button" onClick={() => send(query, 1)} disabled={!result?.count} aria-label={t('webDocument.find.next')} className="rounded p-0.5 disabled:opacity-40"><ChevronDown className="h-3.5 w-3.5" /></button>
      <button type="button" onClick={close} aria-label={t('webDocument.find.close')} className="rounded p-0.5"><X className="h-3.5 w-3.5" /></button>
    </div>
  );
}
