import type { CodeEntity } from '@/types/domain';
import { ChevronRight, Layers, Link2, Sparkles } from 'lucide-react';
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

import type { CobolStatement } from '@/lib/cobolStatements';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from '@/lib/utils';

export type GutterMenuState = {
  x: number;
  y: number;
  lineNumber: number;
  lineContent: string;
  entity: CodeEntity | null;
};
export type EntityMenuState = {
  x: number;
  y: number;
  entity: CodeEntity;
  /** Verwendung (Aufruf, Typname, Import …) statt Deklaration: bietet zusätzlich „zur Definition“. */
  usage?: boolean;
};
// Menü zu einer angeklickten PERFORM-/MOVE-Anweisung: Anweisung anpinnen sowie die darin
// genannten Absätze bzw. Datenfelder (aus den vorhandenen Entities) erfragen oder ansteuern.
export type StatementMenuState = {
  x: number;
  y: number;
  statement: CobolStatement;
  entities: CodeEntity[];
};

/**
 * Zustand eines Kontextmenüs, das ein Klick außerhalb oder Escape schließt. Die Listener hängen erst im
 * nächsten Tick: das mousedown, das das Menü gerade geöffnet hat, läuft noch durch Monacos eigene
 * Ereignisbehandlung und erreicht `document` trotzdem — synchron angehängt, schlösse es das Menü sofort.
 */
function useDismissableMenu<T>() {
  const [menu, setMenu] = useState<T | null>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!menu) return;
    const handlePointerDown = (ev: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(ev.target as Node)) {
        setMenu(null);
      }
    };
    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setMenu(null);
    };
    const timer = setTimeout(() => {
      document.addEventListener('mousedown', handlePointerDown);
      document.addEventListener('keydown', handleKeyDown);
    }, 0);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [menu]);
  return [menu, setMenu, menuRef] as const;
}

/**
 * Menüs des Editors: Klick in den Rand (Zeile oder umschließendes Objekt als Chat-Kontext, statt zu raten,
 * was gemeint war), auf ein Code-Objekt und auf eine Anweisung mit den darin genannten Objekten.
 */
export function useEditorMenus() {
  const [gutterMenu, setGutterMenu, gutterMenuRef] = useDismissableMenu<GutterMenuState>();
  const [entityMenu, setEntityMenu, entityMenuRef] = useDismissableMenu<EntityMenuState>();
  const [statementMenu, setStatementMenu, statementMenuRef] = useDismissableMenu<StatementMenuState>();
  return {
    gutterMenu, setGutterMenu, gutterMenuRef,
    entityMenu, setEntityMenu, entityMenuRef,
    statementMenu, setStatementMenu, statementMenuRef,
  };
}

type CallbackRef<F> = { readonly current: F | undefined };

export function EditorContextMenus({
  theme,
  menus,
  onGutterClickRef,
  onGutterAskEntityRef,
  handleEntitySelectRef,
  handleEntitySelectAndOpen,
  onOpenReferences,
}: {
  theme: string;
  menus: ReturnType<typeof useEditorMenus>;
  onGutterClickRef: CallbackRef<(lineNumber: number, lineContent: string) => void>;
  onGutterAskEntityRef: CallbackRef<(entity: CodeEntity) => void>;
  handleEntitySelectRef: CallbackRef<(ent: CodeEntity) => Promise<void> | void>;
  handleEntitySelectAndOpen?: (ent: CodeEntity) => Promise<void> | void;
  /** „Referenzen öffnen“ im Objektmenü: das Objekt war beim Öffnen fokussiert, das Referenzen-Menü zeigt es. */
  onOpenReferences: (entity: CodeEntity) => void;
}) {
  const { t } = useLanguage();
  const {
    gutterMenu, setGutterMenu, gutterMenuRef,
    entityMenu, setEntityMenu, entityMenuRef,
    statementMenu, setStatementMenu, statementMenuRef,
  } = menus;
  return (
    <>
        {gutterMenu && typeof document !== 'undefined' && createPortal(
          <div
            ref={gutterMenuRef}
            style={{ position: 'fixed', left: gutterMenu.x + 10, top: gutterMenu.y - 8, zIndex: 10000 }}
            className={cn(
              "min-w-[220px] rounded-[3px] text-xs shadow-lg border py-1 overflow-hidden",
              theme === 'dark' ? "bg-ds-zinc-900 text-ds-zinc-300 border-ds-zinc-700 shadow-ds-black" : "bg-ds-white text-ds-zinc-800 border-ds-zinc-200 shadow-ds-zinc-300"
            )}
          >
            <button
              onClick={() => {
                onGutterClickRef.current?.(gutterMenu.lineNumber, gutterMenu.lineContent);
                setGutterMenu(null);
              }}
              className={cn(
                "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
              )}
            >
              <Sparkles className="w-3.5 h-3.5 text-ds-emerald-400 shrink-0" />
              <span className="truncate">{t('splitPane.askAboutLineMenuItem', { line: gutterMenu.lineNumber })}</span>
            </button>
            {gutterMenu.entity && (
              <button
                onClick={() => {
                  if (gutterMenu.entity) onGutterAskEntityRef.current?.(gutterMenu.entity);
                  setGutterMenu(null);
                }}
                className={cn(
                  "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                  theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
                )}
              >
                <Layers className="w-3.5 h-3.5 text-ds-indigo-400 shrink-0" />
                <span className="truncate">{t('splitPane.askAboutEntityMenuItem', { name: gutterMenu.entity.name })}</span>
              </button>
            )}
          </div>,
          document.body
        )}
        {statementMenu && typeof document !== 'undefined' && createPortal(
          <div
            ref={statementMenuRef}
            style={{ position: 'fixed', left: statementMenu.x + 10, top: statementMenu.y - 8, zIndex: 10000 }}
            className={cn(
              "min-w-[220px] max-w-[320px] rounded-[3px] text-xs shadow-lg border py-1 overflow-hidden",
              theme === 'dark' ? "bg-ds-zinc-900 text-ds-zinc-300 border-ds-zinc-700 shadow-ds-black" : "bg-ds-white text-ds-zinc-800 border-ds-zinc-200 shadow-ds-zinc-300"
            )}
          >
            <button
              onClick={() => {
                onGutterClickRef.current?.(statementMenu.statement.startLine, statementMenu.statement.text);
                setStatementMenu(null);
              }}
              className={cn(
                "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
              )}
            >
              <Sparkles className="w-3.5 h-3.5 text-ds-emerald-400 shrink-0" />
              <span className="truncate">{t('splitPane.askAboutStatementMenuItem', { verb: statementMenu.statement.verb, line: statementMenu.statement.startLine })}</span>
            </button>
            {statementMenu.entities.map((entity) => (
              <React.Fragment key={entity.id ?? `${entity.file_path}:${entity.start_line}:${entity.name}`}>
                <button
                  onClick={() => {
                    onGutterAskEntityRef.current?.(entity);
                    setStatementMenu(null);
                  }}
                  className={cn(
                    "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                    theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
                  )}
                >
                  <Layers className="w-3.5 h-3.5 text-ds-indigo-400 shrink-0" />
                  <span className="truncate">{t('splitPane.askAboutEntityMenuItem', { name: entity.name })}</span>
                </button>
                {entity.type !== 'data_item' && (
                  <button
                    onClick={() => {
                      handleEntitySelectRef.current?.(entity);
                      setStatementMenu(null);
                    }}
                    className={cn(
                      "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                      theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
                    )}
                  >
                    <ChevronRight className="w-3.5 h-3.5 text-ds-zinc-500 shrink-0" />
                    <span className="truncate">{t('splitPane.jumpToEntityMenuItem', { name: entity.name })}</span>
                  </button>
                )}
              </React.Fragment>
            ))}
          </div>,
          document.body
        )}
        {entityMenu && typeof document !== 'undefined' && createPortal(
          <div
            ref={entityMenuRef}
            style={{ position: 'fixed', left: entityMenu.x + 10, top: entityMenu.y - 8, zIndex: 10000 }}
            className={cn(
              "min-w-[220px] rounded-[3px] text-xs shadow-lg border py-1 overflow-hidden",
              theme === 'dark' ? "bg-ds-zinc-900 text-ds-zinc-300 border-ds-zinc-700 shadow-ds-black" : "bg-ds-white text-ds-zinc-800 border-ds-zinc-200 shadow-ds-zinc-300"
            )}
          >
            <button
              onClick={() => {
                onGutterAskEntityRef.current?.(entityMenu.entity);
                setEntityMenu(null);
              }}
              className={cn(
                "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
              )}
            >
              <Sparkles className="w-3.5 h-3.5 text-ds-emerald-400 shrink-0" />
              <span className="truncate">{t('splitPane.askAboutEntityMenuItem', { name: entityMenu.entity.name })}</span>
            </button>
            {entityMenu.usage && handleEntitySelectAndOpen && (
              <button
                onClick={() => {
                  handleEntitySelectAndOpen(entityMenu.entity);
                  setEntityMenu(null);
                }}
                className={cn(
                  "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                  theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
                )}
              >
                <ChevronRight className="w-3.5 h-3.5 text-ds-zinc-500 shrink-0" />
                <span className="truncate">{t('splitPane.jumpToEntityMenuItem', { name: entityMenu.entity.name })}</span>
              </button>
            )}
            <button
              onClick={() => {
                onOpenReferences(entityMenu.entity);
                setEntityMenu(null);
              }}
              className={cn(
                "w-full text-left px-2.5 py-1.5 flex items-center gap-2 transition-colors",
                theme === 'dark' ? "hover:bg-ds-zinc-800" : "hover:bg-ds-zinc-100"
              )}
            >
              <Link2 className="w-3.5 h-3.5 text-ds-indigo-400 shrink-0" />
              <span className="truncate">{t('splitPane.openReferencesMenuItem')}</span>
            </button>
          </div>,
          document.body
        )}
    </>
  );
}
