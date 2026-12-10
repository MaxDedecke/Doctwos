"use client";

import { useLanguage } from '@/lib/i18n/LanguageContext';
import { sanitizeSvg } from '@/lib/sanitize';
import { cn } from '@/lib/utils';
import { AlertTriangle, Loader2, Maximize2, X } from 'lucide-react';
import type { MermaidConfig } from 'mermaid';
import React, { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

interface MermaidDiagramProps {
  code: string;
  theme: string;
  /** Was statt des Diagramms erscheint, wenn es sich nicht zeichnen lässt (der Quelltext als Codeblock). */
  fallback?: React.ReactNode;
}

interface MermaidSvgProps {
  code: string;
  theme: string;
  expanded?: boolean;
  onFailed: () => void;
}

/**
 * Wie lange ein Diagramm, das sich nicht zeichnen lässt, noch als „lädt“ gilt. Während eine Antwort
 * eingeblendet wird, ist der Mermaid-Block oft unvollständig; jeder neue Stand erzeugt eine frische
 * Instanz und beginnt die Frist von vorn, so blitzt kein Fehler auf.
 */
export const MERMAID_FAILURE_GRACE_MS = 800;

export function getMermaidRenderConfig(theme: string): MermaidConfig {
  return {
    startOnLoad: false,
    securityLevel: 'strict' as const,
    theme: theme === 'dark' ? 'dark' : 'default',
    fontFamily: 'Archivo, Arial, sans-serif',
    // Mermaid 11 evaluates the global setting before the deprecated
    // flowchart-local one. Setting it globally makes ordinary flowcharts use
    // native SVG <text> labels, which are reliable in both the compact chat
    // card and the large dialog.
    htmlLabels: false,
    // Kein eigenes Fehlerbild von Mermaid im Dokument; den Rückfall zeigt die Komponente.
    suppressErrorRendering: true,
  };
}

/**
 * Ältere Antworten tragen Zusätze wie „(Beziehung nicht im Index belegt)“ hinter Kantenzeilen des Diagramms
 * (die Antwortprüfung hat Mermaid-Zeilen früher als Kantenbehauptungen markiert). Er ist keine Mermaid-Syntax;
 * ohne Bereinigung schlägt das Rendern fehl.
 */
export function repairMermaidSource(code: string): string {
  return code.replace(
    /(?:[ \t]*\((?:Beziehung nicht im Index belegt|Beziehung nicht belegt|im Quelltext belegt, keine Index-Kante)\))+/g,
    '',
  );
}

/** Render Mermaid supplied by an agent answer without trusting its SVG output. */
function MermaidSvg({ code, theme, expanded = false, onFailed }: MermaidSvgProps) {
  const reactId = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const [svg, setSvg] = useState('');
  const onFailedRef = useRef(onFailed);
  useEffect(() => { onFailedRef.current = onFailed; });

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const renderId = `codena-mermaid-${reactId}`;

    void (async () => {
      try {
        const { default: mermaid } = await import('mermaid');
        mermaid.initialize(getMermaidRenderConfig(theme));
        const result = await mermaid.render(renderId, repairMermaidSource(code));
        if (!cancelled) setSvg(sanitizeSvg(result.svg));
      } catch {
        // Mermaid lässt bei einem Fehler seinen Arbeitsknoten im Dokument stehen.
        document.getElementById(`d${renderId}`)?.remove();
        if (!cancelled) timer = setTimeout(() => onFailedRef.current(), MERMAID_FAILURE_GRACE_MS);
      }
    })();

    return () => { cancelled = true; if (timer) clearTimeout(timer); };
  }, [code, reactId, theme]);

  return (
    <div className={cn(expanded ? 'flex h-full min-h-0 items-center justify-center overflow-auto' : 'min-h-16 overflow-x-auto')}>
      {svg ? <div className={cn(expanded ? 'h-full w-full [&>svg]:h-full [&>svg]:w-full' : 'min-w-max')} dangerouslySetInnerHTML={{ __html: svg }} /> : <div className="flex min-h-16 items-center justify-center"><Loader2 className="h-5 w-5 animate-spin text-ds-indigo-500" /></div>}
    </div>
  );
}

/** A compact chat diagram with a large, distraction-free inspection dialog. */
export function MermaidDiagram({ code, theme, fallback }: MermaidDiagramProps) {
  const { t } = useLanguage();
  const [isExpanded, setIsExpanded] = useState(false);
  const [failed, setFailed] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    if (!isExpanded) return;
    const dialog = dialogRef.current;
    // showModal() moves the element into the browser's top layer. That layer
    // sits above every application stacking context, including the sidebar,
    // header, and any fixed workspace overlays.
    if (dialog && typeof dialog.showModal === 'function' && !dialog.open) dialog.showModal();
    return () => {
      if (dialog?.open) dialog.close();
    };
  }, [isExpanded]);

  const isDark = theme === 'dark';
  if (failed) {
    return (
      <div className="my-4 [&>div]:mb-0 [&>div]:mt-2">
        <p className={cn('flex items-center gap-1.5 text-xs', isDark ? 'text-ds-amber-300' : 'text-ds-amber-700')}>
          <AlertTriangle aria-hidden="true" className="h-3.5 w-3.5 shrink-0" />{t('mermaidDiagram.renderFailed')}
        </p>
        {fallback ?? <pre className="mt-2 overflow-x-auto rounded-lg border p-3 text-xs"><code>{code}</code></pre>}
      </div>
    );
  }
  return (
    <>
      <div className={cn('relative my-4 min-h-24 overflow-x-auto rounded-lg border p-4', isDark ? 'border-ds-zinc-800 bg-ds-zinc-950/80' : 'border-ds-zinc-200 bg-ds-zinc-50')}>
        <button
          type="button"
          onClick={() => setIsExpanded(true)}
          aria-label={t('mermaidDiagram.expand')}
          title={t('mermaidDiagram.expand')}
          className={cn('absolute right-2 top-2 z-10 rounded border p-1.5 shadow-sm transition-colors', isDark ? 'border-ds-zinc-700 bg-ds-zinc-900 text-ds-zinc-300 hover:text-ds-indigo-400' : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-600 hover:text-ds-indigo-600')}
        >
          <Maximize2 className="h-4 w-4" />
        </button>
        <MermaidSvg code={code} theme={theme} onFailed={() => setFailed(true)} />
      </div>

      {isExpanded && typeof document !== 'undefined' && createPortal(
        <dialog
          ref={dialogRef}
          role="dialog"
          aria-label={t('mermaidDiagram.dialogLabel')}
          className="fixed inset-0 z-[3000] m-0 h-screen max-h-none w-screen max-w-none border-0 bg-ds-black/80 p-3 backdrop:bg-ds-black/80 backdrop:backdrop-blur-sm sm:p-6"
          onCancel={(event) => { event.preventDefault(); setIsExpanded(false); }}
          onClose={() => setIsExpanded(false)}
          onMouseDown={(event) => { if (event.target === event.currentTarget) setIsExpanded(false); }}
        >
          <section className={cn('flex h-full w-full flex-col overflow-hidden rounded-xl border shadow-2xl', isDark ? 'border-ds-zinc-700 bg-ds-zinc-950 text-ds-zinc-100' : 'border-ds-zinc-200 bg-ds-white text-ds-zinc-900')}>
            <header className={cn('flex shrink-0 items-center justify-between border-b px-4 py-3', isDark ? 'border-ds-zinc-800' : 'border-ds-zinc-200')}>
              <h2 className="text-sm font-semibold">{t('mermaidDiagram.dialogTitle')}</h2>
              <button
                type="button"
                onClick={() => setIsExpanded(false)}
                aria-label={t('mermaidDiagram.close')}
                title={t('mermaidDiagram.closeHint')}
                className={cn('rounded p-1.5 transition-colors', isDark ? 'text-ds-zinc-400 hover:bg-ds-zinc-800 hover:text-ds-zinc-100' : 'text-ds-zinc-500 hover:bg-ds-zinc-100 hover:text-ds-zinc-900')}
              >
                <X className="h-5 w-5" />
              </button>
            </header>
            <div className={cn('min-h-0 flex-1 p-4 sm:p-6', isDark ? 'bg-ds-zinc-950' : 'bg-ds-zinc-50')}>
              <MermaidSvg code={code} theme={theme} expanded onFailed={() => setFailed(true)} />
            </div>
          </section>
        </dialog>,
        document.body,
      )}
    </>
  );
}
