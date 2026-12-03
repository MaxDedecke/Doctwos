import type { AgentGraphViewAction, CodeEntity, EntityNeighbor, FileReference, NeighborGroupPage, Project, WorkspaceDocument } from '@/types/domain';
import Editor, { loader } from '@monaco-editor/react';
import { AnimatePresence } from 'framer-motion';
import type { editor as MonacoEditor } from 'monaco-editor';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

// In air-gapped / on-premise environments, prevent Monaco loader from attempting
// to reach cdn.jsdelivr.net by loading pre-bundled static assets from the local server.
if (typeof window !== 'undefined') {
  loader.config({ paths: { vs: '/monaco/vs' } });
}

import { AlertTriangle,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  ExternalLink,
  Globe,
  Layers,
  ListOrdered,
  Link2,
  Loader2,
  Sparkles,
  Terminal,
  X
} from 'lucide-react';
import { KnowledgeGraphView } from './KnowledgeGraphView';
import { KnowledgeNodeIcon } from './KnowledgeNodeIcon';
import { ChangePackageAction } from './ChangePackageAction';
import { InsightDraftAction } from './InsightDraftAction';
import { EntityAnalysisDetails } from './EntityAnalysisDetails';

import { api, API_URL } from '@/app/services/api';
import { REFERENCE_PAGE_SIZE, usePagedReferenceList } from '@/hooks/usePagedReferenceList';
import { MarkdownContent } from "@/components/MarkdownContent";
import { PathHoverCard } from "@/components/PathHoverCard";
import { useDocumentLocator } from '@/hooks/useDocumentLocator';
import { getEdgeTypeLabel, getEntityTypeLabel } from '@/lib/graphTaxonomy';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { sanitizeHtml } from "@/lib/sanitize";
import { cn } from "@/lib/utils";
import type { WebDocumentData } from '@/lib/webDocumentHtml';
import type { ChatPinnedFocus } from '@/lib/chatFocus';
import { isWebSourceType } from '@/lib/webSources';
import { WebDocumentView } from './WebDocumentView';
import { computeEntityAnchor, FILE_LEVEL_TYPES, pickFileLevelEntity, type EntityAnchor } from '@/lib/entityAnchors';
import { computeUsageAnchor, type UsageReference } from '@/lib/usageAnchors';
import { findStatementKeywords, keywordAtColumn, matchStatementEntities, readStatement, statementEntityTypes, type CobolStatement } from '@/lib/cobolStatements';

const RULER_COLUMNS = Array.from({ length: 160 }, (_, i) => i + 1);

// Help detect file extensions in Monaco editor
/** Map the ingestion language families to Monaco ids.  This is deliberately
 * independent from the COBOL parser: a Java repository commonly contains
 * XSLT, JSP and launch scripts as first-class, navigable source files. */
export const detectLanguage = (filename: string | null) => {
  if (!filename) return 'text';
  const ext = filename.split('.').pop()?.toLowerCase();
  switch(ext) {
    case 'py':
    case 'pyw': return 'python';
    case 'cob':
    case 'cbl':
    case 'cpy': return 'cobol';
    case 'js':
    case 'jsx':
    case 'mjs':
    case 'cjs': return 'javascript';
    case 'ts':
    case 'tsx':
    case 'mts':
    case 'cts': return 'typescript';
    case 'json': return 'json';
    case 'md': return 'markdown';
    case 'html': return 'html';
    case 'htm':
    case 'xhtml':
    case 'jsp':
    case 'jspx':
    case 'jspf':
    case 'tag':
    case 'tagx': return 'html';
    case 'xml':
    case 'xsd':
    case 'wsdl':
    case 'xjb':
    case 'xsl':
    case 'xslt': return 'xml';
    case 'properties': return 'ini';
    case 'sql': return 'sql';
    case 'css': return 'css';
    case 'sh': return 'shell';
    case 'bash':
    case 'zsh':
    case 'fish': return 'shell';
    case 'yml':
    case 'yaml': return 'yaml';
    case 'java':
    // Groovy hat im Editor keine eigene Grammatik; die Java-Hervorhebung passt syntaktisch am besten.
    case 'groovy':
    case 'gvy': return 'java';
    case 'c': return 'c';
    case 'cpp':
    case 'cc':
    case 'cxx':
    case 'hxx':
    case 'h':
    case 'hpp': return 'cpp';
    case 'cs': return 'csharp';
    default: return 'text';
  }
};

interface SplitPaneWorkspaceProps {
  theme: string;
  selectedFile: string | null;
  selectedDoc: WorkspaceDocument | null;
  activeRightTab: 'code' | 'doc' | 'weborigin' | 'graph';
  setActiveRightTab: (tab: 'code' | 'doc' | 'weborigin' | 'graph') => void;
  selectedProject?: Project | null;
  isEditorMaximized: boolean;
  setIsEditorMaximized: (max: boolean) => void;
  setSelectedFile: (file: string | null) => void;
  setSelectedDoc: (doc: WorkspaceDocument | null) => void;
  fileContent?: string;
  fileContentFormat?: string;
  handleFileSelect: (path: string, line?: number | null, sourceId?: number | string | null, openIfMissing?: boolean, focusedEntity?: CodeEntity | null) => Promise<void>;
  isLoadingFile?: boolean;

  // Monaco ref passed from parent to allow scrolling & decorations from page.tsx
  editorRef?: React.MutableRefObject<MonacoEditor.IStandaloneCodeEditor | null>;

  // References Tab Props
  fileReferences?: FileReference[];
  isLoadingReferences?: boolean;
  isReferencesDropdownOpen: boolean;
  setIsReferencesDropdownOpen: (open: boolean) => void;
  referencesTab: 'code' | 'docs';
  setReferencesTab: (tab: 'code' | 'docs') => void;
  selectedEntity: CodeEntity | null;
  splitClasses: { chat: string; editor: string };
  activeLlmModel: string;
  activeEmbeddingModel: string;
  editorFontSize: number;
  editorFontFamily: string;
  editorMinimap: boolean;
  projectEntities?: CodeEntity[];
  /** `projectEntities` enthält nur die offenen Dateien (sehr großes Projekt). */
  entityListPartial?: boolean;
  handleEntitySelect?: (ent: CodeEntity) => Promise<void> | void;
  handleEntitySelectAndOpen?: (ent: CodeEntity) => Promise<void> | void;
  onGutterClick?: (lineNumber: number, lineContent: string) => void;
  onGutterAskEntity?: (entity: CodeEntity) => void;
  fileNavStack?: Array<{file: string|null, doc: WorkspaceDocument|null, tab: string}>;
  onNavigateBack?: () => void;
  selectedLine?: number | null;
  onDocFocus?: (filePath: string, sourceId: number | string | null, locator?: Partial<WorkspaceDocument>) => void;
  /** Chat-Fokus auf das offene Dokument oder den Web-Eintrag, wie der Dateiname im Code-Editor. */
  pinnedCode?: ChatPinnedFocus | null;
  onFocusDocument?: (filePath: string, sourceId: number | string | null, label: string) => void;
  // How many panels are currently open in the workspace grid — lets the graph
  // view swap its detail sidebar for a space-saving bottom drawer once 3+ panels
  // are open (see KnowledgeGraphView's layoutMode prop).
  layoutMode?: '1-pane' | 'split' | '3-col' | '4-grid';
  agentGraphFocus?: AgentGraphViewAction['target'] | null;
}

export const SplitPaneWorkspace: React.FC<SplitPaneWorkspaceProps> = ({
  theme,
  selectedFile,
  selectedDoc,
  activeRightTab,
  setActiveRightTab,
  isEditorMaximized,
  setIsEditorMaximized,
  setSelectedFile,
  setSelectedDoc,
  fileContent,
  fileContentFormat,
  handleFileSelect,
  isLoadingFile,
  editorRef,
  fileReferences,
  isLoadingReferences,
  isReferencesDropdownOpen,
  setIsReferencesDropdownOpen,
  referencesTab,
  setReferencesTab,
  selectedEntity,
  splitClasses,
  activeLlmModel,
  activeEmbeddingModel,
  editorFontSize,
  editorFontFamily,
  editorMinimap,
  selectedProject = null,
  projectEntities = [],
  entityListPartial = false,
  handleEntitySelect,
  handleEntitySelectAndOpen,
  onGutterClick,
  onGutterAskEntity,
  fileNavStack = [],
  onNavigateBack,
  selectedLine = null,
  onDocFocus,
  pinnedCode = null,
  onFocusDocument,
  layoutMode,
  agentGraphFocus
}) => {
  const { t, language } = useLanguage();
  const [cursorColumn, setCursorColumn] = useState<number>(1);
  const [editorContentLeft, setEditorContentLeft] = useState<number>(53);
  const [isReferencesModalMode, setIsReferencesModalMode] = useState<boolean>(false);
  const referencesButtonRef = useRef<HTMLButtonElement | null>(null);
  const referencesPanelRef = useRef<HTMLDivElement | null>(null);
  const [referencesMenuPosition, setReferencesMenuPosition] = useState<React.CSSProperties>({});
  const updateReferencesMenuPosition = React.useCallback((modal = false) => {
    if (typeof window === 'undefined') return;
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;
    const button = referencesButtonRef.current?.getBoundingClientRect();
    const panel = referencesPanelRef.current?.getBoundingClientRect();
    if (!button || !panel) return;
    if (!window.matchMedia('(min-width: 640px)').matches) {
      setReferencesMenuPosition({ position: 'fixed', zIndex: 1000, left: '5vw', top: '10vh', width: '90vw', height: '80vh' });
      return;
    }
    if (modal) {
      const width = Math.min(viewportWidth - 32, viewportWidth * 0.7);
      const height = Math.min(viewportHeight - 32, viewportHeight * 0.85);
      setReferencesMenuPosition({ position: 'fixed', zIndex: 1000, left: (viewportWidth - width) / 2, top: (viewportHeight - height) / 2, width, height });
      return;
    }
    const width = Math.max(180, Math.min(384, panel.width - 16, viewportWidth - 32));
    const left = Math.max(16, Math.min(button.right - width, viewportWidth - width - 16));
    const below = viewportHeight - button.bottom - 16;
    const above = button.top - 16;
    const openAbove = below < 260 && above > below;
    const height = Math.max(120, Math.min(450, (openAbove ? above : below) - 8));
    const top = openAbove ? Math.max(8, button.top - height - 8) : button.bottom + 8;
    setReferencesMenuPosition({ position: 'fixed', zIndex: 1000, left, top, width, height });
  }, []);
  const [focusedRefNode, setFocusedRefNode] = useState<FileReference | null>(null);
  // Referenzen des angeklickten Eintrags (Dialog) und der Datei (Dokument-Tab): seitenweise, nie automatisch nachgeladen.
  const focusRefs = usePagedReferenceList();
  const docRefs = usePagedReferenceList();
  const focusedRefReferences = focusRefs.items;
  const isLoadingFocusedRefRefs = focusRefs.isLoading;
  const [entityNeighborGroups, setEntityNeighborGroups] = useState<Record<string, EntityNeighbor[]>>({});
  // Seiteninfo je Nachbargruppe (Gesamtzahl, weitere vorhanden, Cursor) und die Gruppe, die gerade nachlädt.
  const [entityNeighborPage, setEntityNeighborPage] = useState<Record<string, NeighborGroupPage>>({});
  const [loadingNeighborGroup, setLoadingNeighborGroup] = useState<string | null>(null);
  const neighborRequestRef = useRef(0);
  const [isLoadingEntityNeighbors, setIsLoadingEntityNeighbors] = useState(false);

  // Bumped from handleEditorDidMountLocal so the effects below also re-run once
  // the (async-mounting) Monaco editor/ref actually becomes available —
  // selectedFile/selectedLine/projectEntities alone can settle before mount
  // finishes, in which case an effect used to bail out once and never retry.
  const [editorMountTick, setEditorMountTick] = useState(0);

  const [localFileContent, setLocalFileContent] = useState<string>("");
  const [localFileContentFormat, setLocalFileContentFormat] = useState<string>("text");
  const [webDocument, setWebDocument] = useState<WebDocumentData | null>(null);
  const [webDocumentError, setWebDocumentError] = useState<string | null>(null);
  const [localIsLoadingFile, setLocalIsLoadingFile] = useState<boolean>(false);
  const [showDocumentLineNumbers, setShowDocumentLineNumbers] = useState(false);

  const contentToUse = fileContent !== undefined ? fileContent : localFileContent;
  const formatToUse = fileContentFormat !== undefined ? fileContentFormat : localFileContentFormat;
  const isLoadingToUse = isLoadingFile !== undefined ? isLoadingFile : localIsLoadingFile;
  const documentContentRef = useDocumentLocator(activeRightTab, selectedDoc, contentToUse, formatToUse, isLoadingToUse);
  useEffect(() => {
    if (!isReferencesDropdownOpen) return;
    const reposition = () => updateReferencesMenuPosition(isReferencesModalMode);
    window.addEventListener('resize', reposition);
    window.addEventListener('scroll', reposition, true);
    return () => {
      window.removeEventListener('resize', reposition);
      window.removeEventListener('scroll', reposition, true);
    };
  }, [isReferencesDropdownOpen, isReferencesModalMode, updateReferencesMenuPosition]);

  const openKnownWebDocument = useCallback((url: string, sourceId: number) => {
    void handleFileSelect(url, null, sourceId, true);
  }, [handleFileSelect]);
  const referencesToUse = fileReferences !== undefined ? fileReferences : docRefs.items;
  const isLoadingRefsToUse = isLoadingReferences !== undefined ? isLoadingReferences : docRefs.isLoading;
  // Nur die selbst geladene Liste ist seitenweise; eine vom Elternbauteil gelieferte Liste ist vollständig.
  const docRefsHaveMore = fileReferences === undefined && docRefs.hasMore;
  const docRefsTotal = fileReferences !== undefined ? fileReferences.length : docRefs.total;
  // Die Dropdown-Liste zeigt im Code-Tab entityNeighborGroups (pro Fokusobjekt),
  // nicht referencesToUse (das ist nur der Inhalt des Doc-Tabs) — das Badge muss
  // dieselbe Quelle zählen, sonst bleibt die Ziffer beim Wechsel des im Code
  // angeklickten Objekts auf dem Dateistand stehen.
  // Bei seitenweise geladenen Listen zählt die Gesamtzahl vom Server; ist sie unbekannt (Dokument-Gruppe)
  // und es folgen weitere Einträge, wird die geladene Zahl mit "+" gekennzeichnet.
  const neighborBadge = Object.entries(entityNeighborGroups).reduce(
    (acc, [group, items]) => {
      const info = entityNeighborPage[group];
      return {
        count: acc.count + Math.max(items.length, info?.total ?? 0),
        approximate: acc.approximate || Boolean(info?.has_more && info.total === null),
      };
    },
    { count: 0, approximate: false },
  );
  const referenceBadgeCount = activeRightTab === 'code' ? neighborBadge.count : Math.max(referencesToUse.length, docRefsTotal);
  const referenceBadgeApproximate = activeRightTab === 'code' && neighborBadge.approximate;
  const referenceBadgeText = `${referenceBadgeCount}${referenceBadgeApproximate ? '+' : ''}`;

  useEffect(() => {
    if (!selectedEntity?.id || activeRightTab !== 'code') {
      // queueMicrotask: a direct setState call here reads as synchronous
      // setState-in-effect to the compiler's analysis.
      queueMicrotask(() => { setEntityNeighborGroups({}); setEntityNeighborPage({}); });
      return;
    }
    let cancelled = false;
    neighborRequestRef.current += 1;
    // queueMicrotask: a direct setState call here reads as synchronous
    // setState-in-effect to the compiler's analysis.
    queueMicrotask(() => { setIsLoadingEntityNeighbors(true); setLoadingNeighborGroup(null); });
    api.getEntityNeighbors(selectedEntity.id, { projectId: selectedProject?.id, limit: REFERENCE_PAGE_SIZE })
      .then((response) => {
        if (cancelled) return;
        setEntityNeighborGroups(response.data?.groups || {});
        setEntityNeighborPage(response.data?.page || {});
      })
      .catch((error) => {
        console.error('Failed to load entity neighbors:', error);
        if (!cancelled) { setEntityNeighborGroups({}); setEntityNeighborPage({}); }
      })
      .finally(() => {
        if (!cancelled) setIsLoadingEntityNeighbors(false);
      });
    return () => { cancelled = true; };
  }, [selectedEntity?.id, activeRightTab, selectedProject?.id]);

  /** Lädt die nächste Seite genau einer Nachbargruppe nach; Antworten für ein inzwischen anderes Objekt werden verworfen. */
  const loadMoreNeighbors = async (group: string) => {
    const info = entityNeighborPage[group];
    if (!selectedEntity?.id || !info?.has_more || loadingNeighborGroup !== null) return;
    const request = neighborRequestRef.current;
    setLoadingNeighborGroup(group);
    try {
      const response = await api.getEntityNeighbors(selectedEntity.id, {
        projectId: selectedProject?.id,
        limit: REFERENCE_PAGE_SIZE,
        group,
        after: info.next_after,
      });
      if (request !== neighborRequestRef.current) return;
      const more = response.data?.groups?.[group] ?? [];
      setEntityNeighborGroups((previous) => {
        const known = new Set((previous[group] ?? []).map((item) => item.edge_id));
        return { ...previous, [group]: [...(previous[group] ?? []), ...more.filter((item) => !known.has(item.edge_id))] };
      });
      const nextInfo = response.data?.page?.[group];
      setEntityNeighborPage((previous) => ({ ...previous, [group]: nextInfo ?? { ...info, has_more: false } }));
    } catch (error) {
      console.error('Failed to load more neighbors:', error);
      if (request === neighborRequestRef.current) {
        setEntityNeighborPage((previous) => ({ ...previous, [group]: { ...info, has_more: false } }));
      }
    } finally {
      if (request === neighborRequestRef.current) setLoadingNeighborGroup(null);
    }
  };

  const neighborGroupLabels: Record<string, string> = {
    'CALL:in': t('splitPane.neighborGroupLabels.callIn'),
    'CALL:out': t('splitPane.neighborGroupLabels.callOut'),
    'COPY:out': t('splitPane.neighborGroupLabels.copyOut'),
    'COPY:in': t('splitPane.neighborGroupLabels.copyIn'),
    'READS:out': t('splitPane.neighborGroupLabels.readsOut'),
    'WRITES:out': t('splitPane.neighborGroupLabels.writesOut'),
    'PERFORM:out': t('splitPane.neighborGroupLabels.performOut'),
    'PERFORM:in': t('splitPane.neighborGroupLabels.performIn'),
    'GOTO:out': t('splitPane.neighborGroupLabels.gotoOut'),
    'USES:out': t('splitPane.neighborGroupLabels.usesOut'),
    'USES:in': t('splitPane.neighborGroupLabels.usesIn'),
    'DOC:out': t('splitPane.neighborGroupLabels.docOut'),
    'CALLS:in': t('splitPane.neighborGroupLabels.callsIn'),
    'CALLS:out': t('splitPane.neighborGroupLabels.callsOut'),
    'INSTANTIATES:in': t('splitPane.neighborGroupLabels.instantiatesIn'),
    'INSTANTIATES:out': t('splitPane.neighborGroupLabels.instantiatesOut'),
    'EXTENDS:in': t('splitPane.neighborGroupLabels.extendsIn'),
    'EXTENDS:out': t('splitPane.neighborGroupLabels.extendsOut'),
    'IMPLEMENTS:in': t('splitPane.neighborGroupLabels.implementsIn'),
    'IMPLEMENTS:out': t('splitPane.neighborGroupLabels.implementsOut'),
    'USES_TYPE:in': t('splitPane.neighborGroupLabels.usesTypeIn'),
    'USES_TYPE:out': t('splitPane.neighborGroupLabels.usesTypeOut'),
    'CONTAINS:in': t('splitPane.neighborGroupLabels.containsIn'),
    'DOCUMENTS:in': t('splitPane.neighborGroupLabels.documentsIn'),
    'DOCUMENTS:out': t('splitPane.neighborGroupLabels.documentsOut'),
    'INCLUDES:in': t('splitPane.neighborGroupLabels.includesIn'),
    'INCLUDES:out': t('splitPane.neighborGroupLabels.includesOut'),
  };

  const localEditorRef = useRef<MonacoEditor.IStandaloneCodeEditor | null>(null);
  const activeEditorRef = editorRef || localEditorRef;

  // Local file loading effect — the graph pane renders KnowledgeGraphView straight
  // off selectedFile/selectedDoc/selectedEntity and never touches contentToUse, so
  // skip fetching content for it entirely rather than syncing something unused.
  useEffect(() => {
    if (activeRightTab === 'graph') return;

    // Wechselt die Auswahl schneller, als der Inhalt lädt, darf die ältere Antwort nichts mehr setzen.
    let cancelled = false;
    const loadContent = async () => {
      let path = selectedFile;
      let docId = selectedDoc?.id;
      let isDoc = !!selectedDoc;

      if (!path && !selectedDoc) {
        setLocalFileContent("");
        setLocalFileContentFormat("text");
        return;
      }

      // Images are rendered directly via the /raw endpoint (see render below) —
      // reading them as text through /content would just yield garbled bytes.
      const documentPath = selectedDoc?.name.split('#')[0] || path || "";
      const isImage = /\.(png|jpe?g)$/i.test(documentPath);
      if (isDoc && isImage) {
        setLocalFileContent("");
        setLocalFileContentFormat("image");
        setLocalIsLoadingFile(false);
        return;
      }

      setLocalIsLoadingFile(true);
      setLocalFileContent("");
      setWebDocument(null);
      setWebDocumentError(null);
      try {
        if (isDoc && selectedDoc && docId != null) {
          if (selectedDoc.indexedExcerpt) {
            setLocalFileContent(selectedDoc.excerpt || "");
            setLocalFileContentFormat("text");
            return;
          }
          if (selectedDoc.isWebOrigin || isWebSourceType(selectedDoc.type)) {
            try {
              const res = await api.resolveWebOrigin(docId, selectedDoc.url || selectedDoc.name, selectedDoc.startLine);
              if (cancelled) return;
              setWebDocument({ ...res.data.document, locator: res.data.locator, topics: res.data.topics, index_key: res.data.index_key, source_id: docId, project_id: selectedProject?.id ?? null });
            } catch (err) {
              if (cancelled) return;
              const detail = (err as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
              setWebDocumentError(typeof detail === 'string' ? detail : '');
            }
          } else {
            const res = await api.getKnowledgeSourceContent(docId, documentPath);
            if (cancelled) return;
            setLocalFileContent(res.data.content);
            setLocalFileContentFormat(res.data.format || "text");
          }
        } else if (path && selectedEntity?.source_id) {
          // Code aus einer eigenständigen Git-Wissensquelle liegt im
          // source-spezifischen Worktree. Referenzsprünge tragen die Ziel-
          // Entity (und damit source_id), aber nicht zwingend ein klassisches
          // Project.repo_id. Ohne diesen Zweig blieb der Editor nach einem
          // Sprung aus dem Referenzen-Menü leer.
          const res = await api.getKnowledgeSourceContent(selectedEntity.source_id, path);
          if (cancelled) return;
          setLocalFileContent(res.data.content);
          setLocalFileContentFormat(res.data.format || "text");
        } else if (path && selectedProject?.repo_id) {
          // selectedProject.repo_id ist die KnowledgeSource-id der Git-Quelle
          // (siehe serialize_project) -- es gibt keinen eigenen
          // "/repositories/.../file-content"-Endpunkt, siehe handleFileSelect
          // in app/page.tsx für denselben Fix.
          const res = await api.getKnowledgeSourceContent(selectedProject.repo_id, path);
          if (cancelled) return;
          setLocalFileContent(res.data.content);
          setLocalFileContentFormat(res.data.format || "text");
        }
      } catch (err) {
        if (!cancelled) console.error("Failed to load file content inside panel:", err);
      } finally {
        if (!cancelled) setLocalIsLoadingFile(false);
      }
    };

    loadContent();
    return () => { cancelled = true; };
    // Only selectedEntity's source_id actually affects which content gets
    // fetched (see the branch above) — depending on the whole entity object
    // meant picking a *different* code object in the *same* file (a new
    // object reference, same source_id) re-fetched the file from scratch.
  }, [selectedFile, selectedDoc, selectedEntity?.source_id, selectedProject, activeRightTab]);



  // Local references loading effect — the "Referenzen" dropdown that consumes this
  // only exists on code/doc panels, so don't fetch it for graph/webview panels.
  // Es wird nur die erste Seite geladen; weitere Seiten kommen per "Weitere laden".
  const { load: loadDocRefs, reset: resetDocRefs } = docRefs;
  useEffect(() => {
    const wantsReferences = activeRightTab === 'code' || activeRightTab === 'doc';
    if (!wantsReferences || !selectedFile || !selectedProject) {
      resetDocRefs();
      return;
    }
    const projectId = selectedProject.id;
    void loadDocRefs(async (offset, limit) => (await api.getProjectReferencesPage(projectId, selectedFile, { offset, limit })).data);
  }, [selectedFile, selectedProject, activeRightTab, loadDocRefs, resetDocRefs]);

  const selectedLineDecorationsRef = useRef<string[]>([]);
  const selectedLineClearTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Local scroll-to-line effect
  useEffect(() => {
    if (activeEditorRef.current && selectedLine) {
      const timer = setTimeout(() => {
        const editor = activeEditorRef.current;
        if (editor) {
          editor.revealLineInCenter(selectedLine);
          editor.setPosition({ lineNumber: selectedLine, column: 1 });
          if (editor.deltaDecorations) {
            const range = {
              startLineNumber: selectedLine,
              startColumn: 1,
              endLineNumber: selectedLine,
              endColumn: 100
            };
            // Clear any highlight left over from a previous click before adding
            // the new one — reusing the prior decoration IDs (instead of `[]`)
            // is what makes this a *replace*. Without it, clicking another
            // object before the old highlight's 4s auto-clear fires stacks a
            // fresh translucent overlay on top of the still-present one, and
            // a few clicks in quick succession compound into an opaque block
            // that hides the line's text.
            selectedLineDecorationsRef.current = editor.deltaDecorations(
              selectedLineDecorationsRef.current,
              [
                {
                  range: range,
                  options: {
                    isWholeLine: true,
                    className: 'codena-line-flash'
                  }
                }
              ]
            );
            if (selectedLineClearTimeoutRef.current) {
              clearTimeout(selectedLineClearTimeoutRef.current);
            }
            selectedLineClearTimeoutRef.current = setTimeout(() => {
              if (activeEditorRef.current) {
                selectedLineDecorationsRef.current = activeEditorRef.current.deltaDecorations(
                  selectedLineDecorationsRef.current,
                  []
                );
              }
            }, 4000);
          }
        }
      }, 150);
      return () => clearTimeout(timer);
    }
    // editorMountTick + contentToUse gehoeren zwingend dazu: wird eine Datei
    // zum ersten Mal geoeffnet (Suchtreffer, Quellenverweis aus dem Chat), ist
    // Monaco zum Zeitpunkt des ersten Laufs noch gar nicht montiert und das
    // Modell noch leer -- der Effekt lief dann genau einmal ins Leere und der
    // Editor blieb in Zeile 1 stehen, statt zur Zielzeile zu springen. Der
    // Ref-Zuweisung in handleEditorDidMountLocal folgt keine Neuauswertung,
    // deshalb der explizite Zaehler (dasselbe Muster wie beim
    // Entity-Dekorations-Effekt weiter unten).
  }, [selectedLine, selectedFile, activeEditorRef, editorMountTick, contentToUse]);

  const handleReferenceItemClick = async (refItem: FileReference) => {
    setFocusedRefNode(refItem);
    if (!selectedProject) return;
    const projectId = selectedProject.id;
    await focusRefs.load(async (offset, limit) => (await api.getProjectReferencesPage(projectId, refItem.file_path, { offset, limit })).data);
  };

  const rulerRef = useRef<HTMLDivElement>(null);
  const monacoRef = useRef<typeof import('monaco-editor') | null>(null);
  const handleEntitySelectRef = useRef(handleEntitySelect);
  const onGutterClickRef = useRef(onGutterClick);
  const onGutterAskEntityRef = useRef(onGutterAskEntity);
  const projectEntitiesRef = useRef(projectEntities);
  const entityLookupProjectIdRef = useRef<number | null>(null);
  const selectedFileRef = useRef(selectedFile);

  // Popover opened by clicking the gutter (glyph icon / line number): lets the
  // user pick whether to pin the clicked line or the enclosing code object as
  // chat context, instead of guessing which one they meant.
  const [gutterMenu, setGutterMenu] = useState<{
    x: number;
    y: number;
    lineNumber: number;
    lineContent: string;
    entity: CodeEntity | null;
  } | null>(null);
  const gutterMenuRef = useRef<HTMLDivElement>(null);
  const [entityMenu, setEntityMenu] = useState<{
    x: number;
    y: number;
    entity: CodeEntity;
    /** Verwendung (Aufruf, Typname, Import …) statt Deklaration: bietet zusätzlich „zur Definition“. */
    usage?: boolean;
  } | null>(null);
  const entityMenuRef = useRef<HTMLDivElement>(null);
  // Menü zu einer angeklickten PERFORM-/MOVE-Anweisung: Anweisung anpinnen sowie die darin
  // genannten Absätze bzw. Datenfelder (aus den vorhandenen Entities) erfragen oder ansteuern.
  const [statementMenu, setStatementMenu] = useState<{
    x: number;
    y: number;
    statement: CobolStatement;
    entities: CodeEntity[];
  } | null>(null);
  const statementMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    onGutterClickRef.current = onGutterClick;
  }, [onGutterClick]);

  useEffect(() => {
    onGutterAskEntityRef.current = onGutterAskEntity;
  }, [onGutterAskEntity]);

  useEffect(() => {
    handleEntitySelectRef.current = handleEntitySelect;
  }, [handleEntitySelect]);

  useEffect(() => {
    if (!gutterMenu) return;
    const handlePointerDown = (ev: MouseEvent) => {
      if (gutterMenuRef.current && !gutterMenuRef.current.contains(ev.target as Node)) {
        setGutterMenu(null);
      }
    };
    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setGutterMenu(null);
    };
    // Attach on the next tick: the mousedown that just opened this menu is
    // still working its way through Monaco's own event handling when this
    // effect runs, and reaches `document` regardless — attaching synchronously
    // here would let it immediately close the menu it just opened.
    const timer = setTimeout(() => {
      document.addEventListener('mousedown', handlePointerDown);
      document.addEventListener('keydown', handleKeyDown);
    }, 0);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [gutterMenu]);

  useEffect(() => {
    if (!statementMenu) return;
    const handlePointerDown = (ev: MouseEvent) => {
      if (statementMenuRef.current && !statementMenuRef.current.contains(ev.target as Node)) {
        setStatementMenu(null);
      }
    };
    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setStatementMenu(null);
    };
    // Attach after the opening click has finished propagating through Monaco.
    const timer = setTimeout(() => {
      document.addEventListener('mousedown', handlePointerDown);
      document.addEventListener('keydown', handleKeyDown);
    }, 0);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [statementMenu]);

  useEffect(() => {
    if (!entityMenu) return;
    const handlePointerDown = (ev: MouseEvent) => {
      if (entityMenuRef.current && !entityMenuRef.current.contains(ev.target as Node)) {
        setEntityMenu(null);
      }
    };
    const handleKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setEntityMenu(null);
    };
    // Attach after the opening click has finished propagating through Monaco.
    const timer = setTimeout(() => {
      document.addEventListener('mousedown', handlePointerDown);
      document.addEventListener('keydown', handleKeyDown);
    }, 0);
    return () => {
      clearTimeout(timer);
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [entityMenu]);

  useEffect(() => {
    projectEntitiesRef.current = projectEntities;
  }, [projectEntities]);

  useEffect(() => {
    entityLookupProjectIdRef.current = entityListPartial ? selectedProject?.id ?? null : null;
  }, [entityListPartial, selectedProject?.id]);

  useEffect(() => {
    selectedFileRef.current = selectedFile;
  }, [selectedFile]);

  // Verwendungen in der geöffneten Datei (Aufrufe, Typnamen, Imports, COPY, Feldzugriffe …) aus den
  // Kanten des Projekts; sie werden im Editor zusätzlich zu den Deklarationen klickbar.
  const [fileUsages, setFileUsages] = useState<{ file: string; references: UsageReference<CodeEntity>[] } | null>(null);
  useEffect(() => {
    if (!selectedProject?.id || !selectedFile) return;
    let cancelled = false;
    api.getFileReferences(selectedProject.id, selectedFile)
      .then((res) => { if (!cancelled) setFileUsages({ file: selectedFile, references: res.data.references }); })
      .catch(() => { if (!cancelled) setFileUsages({ file: selectedFile, references: [] }); });
    return () => { cancelled = true; };
  }, [selectedProject?.id, selectedFile]);

  // Dateiobjekt der geöffneten Datei (Compilation-Unit, Copybook, JCL-Datei, Properties …).
  const fileLevelEntity = useMemo(() => {
    if (!selectedFile || !projectEntities) return null;
    const fileEntities = projectEntities.filter((ent: CodeEntity) => ent.file_path === selectedFile);
    return pickFileLevelEntity(fileEntities)
      ?? fileEntities.find((ent: CodeEntity) => ent.type && FILE_LEVEL_TYPES.has(ent.type))
      ?? fileEntities.find((ent: CodeEntity) => ent.start_line === 1)
      ?? fileEntities[0]
      ?? null;
  }, [selectedFile, projectEntities]);

  const isFileFocused = Boolean(
    activeRightTab === 'code' &&
    selectedEntity &&
    ((fileLevelEntity && selectedEntity.id === fileLevelEntity.id) ||
      (selectedEntity.file_path === selectedFile && selectedEntity.type && FILE_LEVEL_TYPES.has(selectedEntity.type)))
  );
  const documentLabel = activeRightTab === 'weborigin' && webDocument
    ? [webDocument.identifier, webDocument.title].filter(Boolean).join(' ')
    : selectedDoc?.name?.split('#')[0].split('/').pop() || selectedDoc?.name || '';
  const isDocumentFocused = Boolean(
    selectedDoc && pinnedCode &&
    pinnedCode.filepath === selectedDoc.name &&
    String(pinnedCode.sourceId ?? '') === String(selectedDoc.id)
  );
  const focusDocument = () => {
    if (selectedDoc && documentLabel) onFocusDocument?.(selectedDoc.name, selectedDoc.id, documentLabel);
  };
  // Beim Öffnen setzt die Navigation den Fokus ohne Titel ("1:0"); sobald der Eintrag geladen ist, trägt er seinen Namen.
  useEffect(() => {
    if (activeRightTab === 'weborigin' && webDocument && isDocumentFocused && !pinnedCode?.label) focusDocument();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [webDocument, isDocumentFocused]);
  const entityDecorationsRef = useRef<string[]>([]);
  const entityAnchorsRef = useRef<Array<{ ent: CodeEntity; anchor: EntityAnchor }>>([]);
  const usageAnchorsRef = useRef<Array<{ ent: CodeEntity; anchor: EntityAnchor }>>([]);
  useEffect(() => {
    const editor = activeEditorRef.current;
    const monaco = monacoRef.current;
    if (!editor || !monaco || !selectedFile || !projectEntities) return;

    const fileEntities = projectEntities.filter((ent: CodeEntity) => ent.file_path === selectedFile);
    const model = editor.getModel();
    if (!model) return;

    const newDecorations: MonacoEditor.IModelDeltaDecoration[] = [];
    // Entities usually carry a stable id, but selections coming from places
    // that only pass a lightweight { file_path, start_line, name } shape
    // (e.g. search results) don't — fall back to that triple so the focused
    // object still gets recognized as "selected" instead of silently
    // matching nothing.
    const selectedKey = selectedEntity
      ? (selectedEntity.id ?? `${selectedEntity.file_path}:${selectedEntity.start_line}:${selectedEntity?.name}`)
      : null;

    const anchors: Array<{ ent: CodeEntity; anchor: EntityAnchor }> = [];
    fileEntities.forEach((ent: CodeEntity) => {
      const lineNum = ent.start_line;
      if (!lineNum || lineNum > model.getLineCount()) return;
      // Dateiobjekte (Compilation-Unit, Copybook, JCL-Datei …) haben keine Textstelle; sie sind
      // über die Kopfzeile der Datei erreichbar.
      if (ent.type && FILE_LEVEL_TYPES.has(ent.type)) return;

      const anchor = computeEntityAnchor(ent, (n) => model.getLineContent(n), model.getLineCount());
      if (anchor) anchors.push({ ent, anchor });

      const entKey = ent.id ?? `${ent.file_path}:${ent.start_line}:${ent.name}`;
      const isSelected = selectedKey !== null && entKey === selectedKey;

      // The currently focused object gets its own persistent style (solid
      // fill + whole-line wash) instead of the plain dashed-underline used
      // for merely-clickable entities — otherwise, once the 4s scroll-flash
      // fades, there's no lasting cue for which object is actually selected.
      if (isSelected) {
        newDecorations.push({
          range: new monaco.Range(lineNum, 1, lineNum, 1),
          options: {
            isWholeLine: true,
            className: 'codena-selected-entity-line'
          }
        });
      }

      // Kein eigener Hover-Text: Die Randmarke der Zeile zeigt schon „Anpinnen“ (siehe unten); zwei
      // Texte würden als doppeltes Menü übereinanderliegen. Das Menü öffnet erst der Klick.
      const glyph = { glyphMarginClassName: 'codena-entity-glyph-margin' };
      if (anchor) {
        newDecorations.push({
          range: new monaco.Range(anchor.line, anchor.startColumn, anchor.line, anchor.endColumn),
          options: {
            inlineClassName: isSelected ? 'codena-selected-entity' : 'codena-clickable-entity',
            hoverMessage: {
              value: `**${ent.name}** (${getEntityTypeLabel(ent.type, language)})\n\n${t('splitPane.clickToSelectReferences')}`
            },
            ...glyph
          }
        });
      } else {
        // Ohne Textstelle (z. B. Name nur implizit): nur die Randmarke, über sie öffnet das Menü.
        newDecorations.push({ range: new monaco.Range(lineNum, 1, lineNum, 1), options: glyph });
      }
    });
    entityAnchorsRef.current = anchors;

    // Verwendungen: nur dort markieren, wo nicht schon eine Deklaration liegt.
    const usageAnchors: Array<{ ent: CodeEntity; anchor: EntityAnchor }> = [];
    const taken = new Set(anchors.map(({ anchor }) => `${anchor.line}:${anchor.startColumn}`));
    if (fileUsages && fileUsages.file === selectedFile) {
      for (const reference of fileUsages.references) {
        const anchor = computeUsageAnchor(reference, (n) => model.getLineContent(n), model.getLineCount());
        if (!anchor) continue;
        const key = `${anchor.line}:${anchor.startColumn}`;
        if (taken.has(key)) continue;
        taken.add(key);
        usageAnchors.push({ ent: reference.target, anchor });
        newDecorations.push({
          range: new monaco.Range(anchor.line, anchor.startColumn, anchor.line, anchor.endColumn),
          options: {
            inlineClassName: 'codena-usage-reference',
            hoverMessage: {
              value: `**${reference.target.name}** (${getEntityTypeLabel(reference.target.type, language)}) · ${getEdgeTypeLabel(reference.type, t)}\n\n${t('splitPane.clickToSelectReferences')}`
            },
          },
        });
      }
    }
    usageAnchorsRef.current = usageAnchors;

    entityDecorationsRef.current = editor.deltaDecorations(
      entityDecorationsRef.current,
      newDecorations
    );

    return () => {
      // Use the editor captured when this effect ran, not a fresh read of
      // activeEditorRef.current — the active editor may have already changed
      // by the time this cleanup runs.
      if (editor && entityDecorationsRef.current.length > 0) {
        try {
          editor.deltaDecorations(entityDecorationsRef.current, []);
        } catch (e) {
          // Ignore
        }
        entityDecorationsRef.current = [];
      }
      entityAnchorsRef.current = [];
      usageAnchorsRef.current = [];
    };
  }, [selectedFile, contentToUse, projectEntities, fileUsages, activeEditorRef, editorMountTick, t, selectedEntity]);

  // PERFORM-/MOVE-Schlüsselwörter in COBOL-Dateien als klickbare Anweisungen markieren.
  const statementDecorationsRef = useRef<string[]>([]);
  useEffect(() => {
    const editor = activeEditorRef.current;
    const monaco = monacoRef.current;
    if (!editor || !monaco || !selectedFile || detectLanguage(selectedFile) !== 'cobol') return;
    const model = editor.getModel();
    if (!model) return;

    const decorations: MonacoEditor.IModelDeltaDecoration[] = [];
    for (let lineNumber = 1; lineNumber <= model.getLineCount(); lineNumber++) {
      for (const keyword of findStatementKeywords(model.getLineContent(lineNumber))) {
        decorations.push({
          range: new monaco.Range(lineNumber, keyword.startColumn, lineNumber, keyword.endColumn),
          options: {
            inlineClassName: 'codena-statement-keyword',
            hoverMessage: { value: t('splitPane.statementHover', { verb: keyword.verb }) },
          },
        });
      }
    }
    statementDecorationsRef.current = editor.deltaDecorations(statementDecorationsRef.current, decorations);

    return () => {
      try {
        editor.deltaDecorations(statementDecorationsRef.current, []);
      } catch {
        // Editor bereits entsorgt.
      }
      statementDecorationsRef.current = [];
    };
  }, [selectedFile, contentToUse, activeEditorRef, editorMountTick, t]);

  const handleEditorDidMountLocal = (editor: MonacoEditor.IStandaloneCodeEditor, monaco: typeof import('monaco-editor')) => {
    // Assign through the concrete ref rather than the `editorRef || localEditorRef`
    // merge (activeEditorRef) — the merge isn't statically provable as a ref by
    // the compiler, which then treats writing through it as mutating a plain value.
    if (editorRef) {
      editorRef.current = editor;
    } else {
      localEditorRef.current = editor;
    }
    monacoRef.current = monaco;
    // activeEditorRef.current is a ref mutation — doesn't retrigger the entity
    // decoration effect above by itself, hence the explicit state bump here.
    setEditorMountTick((tick) => tick + 1);

    // Register COBOL language in Monaco
    if (monaco && monaco.languages && !monaco.languages.getLanguages().some(lang => lang.id === 'cobol')) {
      monaco.languages.register({ id: 'cobol' });
      monaco.languages.setMonarchTokensProvider('cobol', {
        ignoreCase: true,
        defaultToken: '',
        keywords: [
          'ACCEPT', 'ADD', 'ALTER', 'AND', 'ARE', 'AREA', 'AREAS', 'ASCENDING', 'ASSIGN', 'AUTHOR',
          'BEFORE', 'BY', 'CALL', 'CANCEL', 'CD', 'CF', 'CH', 'CHARACTER', 'CHARACTERS', 'CLASS',
          'CLOCK-UNITS', 'CLOSE', 'COBOL', 'CODE', 'CODE-SET', 'COLLATING', 'COLUMN', 'COMMA',
          'COMMUNICATION', 'COMP', 'COMP-1', 'COMP-2', 'COMP-3', 'COMP-4', 'COMP-5', 'COMPUTATIONAL',
          'COMPUTATIONAL-1', 'COMPUTATIONAL-2', 'COMPUTATIONAL-3', 'COMPUTATIONAL-4', 'COMPUTATIONAL-5',
          'COMPUTE', 'CONFIGURATION', 'CONTAINS', 'CONTENT', 'CONTINUE', 'CONTROL', 'CONTROLS',
          'COPY', 'CORR', 'CORRESPONDING', 'COUNT', 'CURRENCY', 'DATA', 'DATE', 'DATE-COMPILED',
          'DATE-WRITTEN', 'DAY', 'DAY-OF-WEEK', 'DE', 'DEBUG-CONTENTS', 'DEBUG-ITEM', 'DEBUG-LINE',
          'DEBUG-NAME', 'DEBUG-SUB-1', 'DEBUG-SUB-2', 'DEBUG-SUB-3', 'DEBUGGING', 'DECIMAL-POINT',
          'DECLARATIVES', 'DELETE', 'DELIMITED', 'DELIMITER', 'DEPENDING', 'DESCENDING', 'DESTINATION',
          'DETAIL', 'DISABLE', 'DISPLAY', 'DIVIDE', 'DIVISION', 'DOWN', 'DUPLICATES', 'DYNAMIC',
          'EGI', 'ELSE', 'EMI', 'ENABLE', 'END', 'END-ADD', 'END-CALL', 'END-COMPUTE', 'END-DELETE',
          'END-DIVIDE', 'END-EVALUATE', 'END-IF', 'END-MULTIPLY', 'END-OF-PAGE', 'END-PERFORM',
          'END-READ', 'END-RECEIVE', 'END-RETURN', 'END-REWRITE', 'END-SEARCH', 'END-START',
          'END-STRING', 'END-SUBTRACT', 'END-UNSTRING', 'END-WRITE', 'ENTER', 'ENVIRONMENT', 'EOP',
          'EQUAL', 'ERROR', 'ESI', 'EVALUATE', 'EVERY', 'EXCEPTION', 'EXIT', 'EXTEND', 'FD', 'FILE',
          'FILE-CONTROL', 'FILLER', 'FINAL', 'FIRST', 'FOOTING', 'FOR', 'FROM', 'GENERATE', 'GIVING',
          'GLOBAL', 'GO', 'GOBACK', 'GREATER', 'GROUP', 'HEADING', 'HIGH-VALUE', 'HIGH-VALUES',
          'I-O', 'I-O-CONTROL', 'IDENTIFICATION', 'IF', 'IN', 'INDEX', 'INDEXED', 'INDICATE',
          'INITIAL', 'INITIALIZE', 'INITIATE', 'INPUT', 'INPUT-OUTPUT', 'INSPECT', 'INSTALLATION',
          'INTO', 'INVALID', 'IS', 'JUST', 'JUSTIFIED', 'KEY', 'LABEL', 'LAST', 'LEADING', 'LEFT',
          'LENGTH', 'LESS', 'LIMIT', 'LIMITS', 'LINAGE', 'LINAGE-COUNTER', 'LINE', 'LINE-COUNTER',
          'LINES', 'LINKAGE', 'LOCK', 'LOW-VALUE', 'LOW-VALUES', 'MEMORY', 'MERGE', 'MESSAGE',
          'MODE', 'MODULES', 'MOVE', 'MULTIPLE', 'MULTIPLY', 'NATIVE', 'NEGATIVE', 'NEXT', 'NO',
          'NOT', 'NUMBER', 'NUMERIC', 'NUMERIC-EDITED', 'OBJECT-COMPUTER', 'OCCURS', 'OF', 'OFF',
          'OMITTED', 'ON', 'OPEN', 'OPTIONAL', 'OR', 'ORDER', 'ORGANIZATION', 'OTHER', 'OUTPUT',
          'OVERFLOW', 'PACKED-DECIMAL', 'PAGE', 'PAGE-COUNTER', 'PERFORM', 'PF', 'PH', 'PIC',
          'PICTURE', 'PLUS', 'POINTER', 'POSITION', 'POSITIVE', 'PRINTING', 'PROCEDURE', 'PROCEDURES',
          'PROCEED', 'PROGRAM', 'PROGRAM-ID', 'QUEUE', 'QUOTE', 'QUOTES', 'RANDOM', 'RD', 'READ',
          'RECEIVE', 'RECORD', 'RECORDS', 'REDEFINES', 'REEL', 'REFERENCE', 'REFERENCES', 'RELATIVE',
          'RELEASE', 'RELOAD', 'REMAINDER', 'REMOVAL', 'RENAMES', 'REPLACE', 'REPLACING', 'REPORT',
          'REPORTING', 'REPORTS', 'RERUN', 'RESERVE', 'RESET', 'RETURN', 'RETURN-CODE', 'RETURNING',
          'REVERSED', 'REWIND', 'REWRITE', 'RF', 'RH', 'RIGHT', 'ROUNDED', 'RUN', 'SAME', 'SD',
          'SEARCH', 'SECTION', 'SECURITY', 'SEGMENT', 'SEGMENT-LIMIT', 'SELECT', 'SEND', 'SENTENCE',
          'SEPARATE', 'SEQUENCE', 'SEQUENTIAL', 'SET', 'SHARED', 'SIGN', 'SIZE', 'SORT', 'SORT-MERGE',
          'SOURCE', 'SOURCE-COMPUTER', 'SPACE', 'SPACES', 'SPECIAL-NAMES', 'STANDARD', 'STANDARD-1',
          'STANDARD-2', 'START', 'STATUS', 'STOP', 'STRING', 'SUB-QUEUE-1', 'SUB-QUEUE-2',
          'SUB-QUEUE-3', 'SUB-SUBTRACT', 'SUBTRACT', 'SUM', 'SUPPRESS', 'SYMBOLIC', 'SYNC',
          'SYNCHRONIZED', 'TABLE', 'TALLYING', 'TAPE', 'TERMINAL', 'TERMINATE', 'TEST', 'TEXT', 'THAN',
          'THEN', 'THROUGH', 'THRU', 'TIME', 'TIMES', 'TO', 'TOP', 'TRACKS', 'TRANSACTION', 'TRANSFER',
          'TRUE', 'TYPE', 'UNIT', 'UNSTRING', 'UNTIL', 'UP', 'UPON', 'USAGE', 'USE', 'USING', 'VALUE',
          'VALUES', 'VARYING', 'WHEN', 'WITH', 'WORDS', 'WORKING-STORAGE', 'WRITE', 'ZERO', 'ZEROES',
          'ZEROS'
        ],
        tokenizer: {
          root: [
            [/^.{6}[*\/].*$/, 'comment'],
            [/\*>.*/, 'comment'],
            [/(IDENTIFICATION|ENVIRONMENT|DATA|PROCEDURE)\s+DIVISION\b/, 'keyword.division'],
            [/(FILE|WORKING-STORAGE|LOCAL-STORAGE|LINKAGE|SCREEN|INPUT-OUTPUT|CONFIGURATION)\s+SECTION\b/, 'keyword.section'],
            [/[a-zA-Z\-]+/, {
              cases: {
                '@keywords': 'keyword',
                '@default': 'identifier'
              }
            }],
            [/"([^"\\]|\\.)*$/, 'string.invalid'],
            [/'([^'\\]|\\.)*$/, 'string.invalid'],
            [/"/, 'string', '@stringDouble'],
            [/'/, 'string', '@stringSingle'],
            [/\d*\.\d+([eE][\-+]?\d+)?/, 'number.float'],
            [/\d+/, 'number'],
          ],
          stringDouble: [
            [/[^"\\]+/, 'string'],
            [/\\./, 'string.escape'],
            [/"/, 'string', '@pop']
          ],
          stringSingle: [
            [/[^'\\]+/, 'string'],
            [/\\./, 'string.escape'],
            [/'/, 'string', '@pop']
          ]
        }
      });
    }

    let hoveredLineDecorations: string[] = [];

    editor.onMouseMove((e) => {
      const position = e.target.position;
      const lineNumber = position?.lineNumber;
      if (lineNumber) {
        hoveredLineDecorations = editor.deltaDecorations(hoveredLineDecorations, [
          {
            range: new monaco.Range(lineNumber, 1, lineNumber, 1),
            options: {
              glyphMarginClassName: 'codena-ask-glyph-margin',
              glyphMarginHoverMessage: { value: t('splitPane.pinGlyphHover') }
            }
          }
        ]);
      } else {
        hoveredLineDecorations = editor.deltaDecorations(hoveredLineDecorations, []);
      }
    });

    editor.onMouseLeave(() => {
      hoveredLineDecorations = editor.deltaDecorations(hoveredLineDecorations, []);
    });

    editor.onDidChangeModel(() => {
      hoveredLineDecorations = [];
    });

    editor.onDidScrollChange((e) => {
      if (e.scrollLeft !== undefined && rulerRef.current) {
        rulerRef.current.style.transform = `translateX(-${e.scrollLeft}px)`;
      }
      // Monaco fires this on any layout recompute, not just real scrolling
      // (e.g. right after opening the gutter menu below) — only close the
      // menu when the scroll offset actually moved, or it never gets a
      // chance to stay open.
      if (e.scrollTopChanged || e.scrollLeftChanged) {
        setGutterMenu(null);
      }
    });

    editor.onDidChangeCursorPosition((e) => {
      setCursorColumn(e.position.column);
    });

    editor.onDidChangeModelContent(() => {
      if (rulerRef.current) {
        rulerRef.current.style.transform = `translateX(0px)`;
      }
    });

    // Was liegt unter dem Mauszeiger? Ein Objekt (Deklaration oder Verwendung) oder eine
    // PERFORM-/MOVE-Anweisung. Linksklick wechselt nur den Fokus, das Menü gibt es per Rechtsklick.
    type CodeHit =
      | { kind: 'entity'; entity: CodeEntity; usage: boolean }
      | { kind: 'statement'; statement: CobolStatement; entities: CodeEntity[] };
    const hitTest = (lineNumber: number, column: number): CodeHit | null => {
      const width = (a: EntityAnchor) => a.endColumn - a.startColumn;
      const declared = entityAnchorsRef.current
        .filter(({ anchor }) => anchor.line === lineNumber && column >= anchor.startColumn && column <= anchor.endColumn)
        .sort((x, y) => width(x.anchor) - width(y.anchor))[0];
      if (declared) return { kind: 'entity', entity: declared.ent, usage: false };

      const used = usageAnchorsRef.current
        .filter(({ anchor }) => anchor.line === lineNumber && column >= anchor.startColumn && column <= anchor.endColumn)
        .sort((x, y) => width(x.anchor) - width(y.anchor))[0];
      if (used) return { kind: 'entity', entity: used.ent, usage: true };

      if (detectLanguage(selectedFileRef.current) === 'cobol') {
        const model = editor.getModel();
        const keyword = model ? keywordAtColumn(model.getLineContent(lineNumber), column) : null;
        if (model && keyword) {
          const lines = Array.from({ length: model.getLineCount() }, (_, i) => model.getLineContent(i + 1));
          const statement = readStatement(lines, lineNumber, keyword);
          const entities = matchStatementEntities(statement, projectEntitiesRef.current || [], selectedFileRef.current);
          return { kind: 'statement', statement, entities };
        }
      }
      return null;
    };

    const openObjectMenu = (hit: CodeHit, x: number, y: number) => {
      if (hit.kind === 'entity') setEntityMenu({ x, y, entity: hit.entity, usage: hit.usage });
      else {
        const { statement } = hit;
        setStatementMenu({ x, y, statement, entities: hit.entities });
        // Die Liste kennt nur die offenen Dateien; Ziele etwa in einem Copybook nennt der Server.
        const projectId = entityLookupProjectIdRef.current;
        if (projectId == null || !statement.names.length) return;
        api.getProjectEntitiesByName(projectId, statement.names, statementEntityTypes(statement.verb))
          .then((res) => setStatementMenu((current) => current?.statement === statement
            ? { ...current, entities: matchStatementEntities(statement, res.data, selectedFileRef.current) }
            : current))
          .catch((error) => console.error('Failed to look up statement targets:', error));
      }
    };

    // Rechtsklick: Menü. Im Capture-Handler, damit Monacos eigenes Kontextmenü nur dort entfällt,
    // wo ein Objekt getroffen wurde; sonst bleibt es (Kopieren usw.).
    const dom = editor.getDomNode();
    const onContextMenu = (ev: MouseEvent) => {
      const target = editor.getTargetAtClientPoint(ev.clientX, ev.clientY);
      if (!target?.position || target.type === 2 || target.type === 3 || target.type === 4) return;
      const hit = hitTest(target.position.lineNumber, target.position.column);
      if (!hit) return;
      ev.preventDefault();
      ev.stopPropagation();
      openObjectMenu(hit, ev.clientX, ev.clientY);
    };
    dom?.addEventListener('contextmenu', onContextMenu, true);
    editor.onDidDispose(() => dom?.removeEventListener('contextmenu', onContextMenu, true));

    editor.onMouseDown((e) => {
      const position = e.target.position;
      if (!position) return;

      const lineNumber = position.lineNumber;
      const column = position.column;

      const fileEntities = (projectEntitiesRef.current || []).filter(
        (ent: CodeEntity) => ent.file_path === selectedFileRef.current
      );

      // Gutter click detection: type 2 (glyph margin), type 3 (line numbers), type 4 (line decorations)
      const isGutterClick = e.target.type === 2 || e.target.type === 3 || e.target.type === 4;

      // Linksklick auf Text: nur das Fokusobjekt wechseln (kein Menü). Gutter-Klicks melden
      // ebenfalls eine Spalte (oft 1) und würden sonst Objekte ab Spalte 1 treffen.
      if (!isGutterClick) {
        if (!e.event.leftButton) return;
        const hit = hitTest(lineNumber, column);
        if (hit?.kind === 'entity') {
          handleEntitySelectRef.current?.(hit.entity);
          return;
        }
        if (hit?.kind === 'statement') {
          // PERFORM: zum genannten Absatz wechseln; MOVE hat kein einzelnes Fokusobjekt.
          if (hit.statement.verb === 'PERFORM' && hit.entities[0]) handleEntitySelectRef.current?.(hit.entities[0]);
          return;
        }
      }

      if (isGutterClick) {
        // Smallest enclosing entity (paragraph/section/program …) wins — it's
        // the most specific "code object" for this line.
        const enclosingEntity = fileEntities
          .filter((ent: CodeEntity) => ent.start_line != null && ent.start_line <= lineNumber && (ent.end_line ?? ent.start_line) >= lineNumber)
          .sort((a, b) => ((a.end_line ?? a.start_line ?? 0) - (a.start_line ?? 0)) - ((b.end_line ?? b.start_line ?? 0) - (b.start_line ?? 0)))[0] || null;
        const native = e.event?.browserEvent;
        setGutterMenu({
          x: native?.clientX ?? e.event?.posx ?? 0,
          y: native?.clientY ?? e.event?.posy ?? 0,
          lineNumber,
          lineContent: editor.getModel()?.getLineContent(lineNumber) || '',
          entity: enclosingEntity,
        });
      }
    });
  };

  const exportNeo4j = async () => {
    const params = new URLSearchParams({ status: 'approved' });
    if (selectedProject?.id) params.set('project_id', String(selectedProject.id));
    const res = await api.fetch(`${API_URL}/graph/export/neo4j?${params}`);
    const data = await res.json();
    const blob = new Blob([data.cypher], { type: 'text/plain' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `knowledge_graph_${selectedProject?.name ?? 'all'}.cypher`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <>
    <AnimatePresence>
      {(selectedFile || selectedDoc || activeRightTab === 'graph') && (
        <div className={cn(
          "h-full border-l flex flex-col transition-all duration-300 ease-in-out bg-ds-zinc-950",
          splitClasses.editor,
          theme === 'dark' ? "border-ds-zinc-800/80 bg-ds-zinc-950" : "border-ds-zinc-200 bg-ds-white"
        )} ref={referencesPanelRef}>
          {/* Graph View — full pane when activeRightTab === 'graph' */}
          {activeRightTab === 'graph' && (
            <div className="flex-1 min-w-0 min-h-0">
              <KnowledgeGraphView
                theme={theme}
                selectedProject={selectedProject}
                selectedEntity={selectedEntity}
                selectedFile={selectedFile}
                selectedDoc={selectedDoc}
                projectEntities={projectEntities}
                onEntitySelect={handleEntitySelect}
                onFileSelect={handleFileSelect}
                layoutMode={layoutMode}
                agentGraphFocus={agentGraphFocus}
              />
            </div>
          )}

          {/* Header Editor Pane — only when NOT in graph mode */}
          {activeRightTab !== 'graph' && <div className={cn(
            "px-5 py-3 flex items-center justify-between transition-colors",
            theme === 'dark' ? "bg-ds-zinc-900/30" : "bg-ds-zinc-50/80"
          )}>
            <div className={cn(
              "flex items-center gap-1.5 text-xs font-mono text-ds-zinc-500 min-w-0 overflow-hidden transition-all duration-350",
              isEditorMaximized ? "pl-14" : "pl-0"
            )}>
              {/* Back button + breadcrumb when navigating through history */}
              {fileNavStack.length > 0 && onNavigateBack && (
                <>
                  <button
                    onClick={onNavigateBack}
                    className={cn(
                      "flex items-center gap-0.5 h-6 px-1.5 rounded-md border text-[0.625rem] font-semibold shrink-0 transition-colors",
                      theme === 'dark'
                        ? "border-ds-zinc-700 text-ds-zinc-400 hover:text-ds-zinc-100 hover:bg-ds-zinc-800"
                        : "border-ds-zinc-300 text-ds-zinc-500 hover:text-ds-zinc-900 hover:bg-ds-zinc-100"
                    )}
                    title={t('splitPane.backToPreviousFileTitle')}
                  >
                    <ChevronLeft className="w-3 h-3" />
                    <span>{t('splitPane.back')}</span>
                  </button>
                  <div className="flex items-center gap-1 min-w-0 overflow-hidden">
                    {fileNavStack.map((entry, i) => {
                      const name = entry.file
                        ? entry.file.split('/').pop()
                        : (entry.doc?.name?.split('/').pop() || t('splitPane.docFallback'));
                      return (
                        <React.Fragment key={i}>
                          <span
                            className="text-ds-zinc-600 shrink-0 max-w-[70px] truncate"
                            title={entry.file || entry.doc?.name}
                          >
                            {name}
                          </span>
                          <ChevronRight className="w-3 h-3 text-ds-zinc-700 shrink-0" />
                        </React.Fragment>
                      );
                    })}
                  </div>
                </>
              )}
              {activeRightTab === 'code' ? (
                <Terminal className="w-4 h-4 text-ds-blue-500 shrink-0" />
              ) : activeRightTab === 'weborigin' ? (
                <Globe className="w-4 h-4 text-ds-emerald-500 shrink-0" />
              ) : (
                <BookOpen className="w-4 h-4 text-ds-orange-500 shrink-0" />
              )}
              {activeRightTab === 'code' ? (
                <PathHoverCard
                  path={selectedFile || ''}
                  theme={theme}
                  note={fileLevelEntity ? t('splitPane.fileObjectTitle', { name: fileLevelEntity.name, type: getEntityTypeLabel(fileLevelEntity.type, language) || t('splitPane.fileFallbackType') }) : undefined}
                >
                  {(trigger) => (
                    <button
                      {...trigger}
                      type="button"
                      onClick={() => {
                        const targetEntity = fileLevelEntity || projectEntities?.find((ent: CodeEntity) => ent.file_path === selectedFile);
                        if (targetEntity) {
                          handleEntitySelectRef.current?.(targetEntity);
                        }
                      }}
                      onContextMenu={(event) => {
                        if (fileLevelEntity) {
                          event.preventDefault();
                          const rect = event.currentTarget.getBoundingClientRect();
                          setEntityMenu({ x: rect.left, y: rect.bottom + 8, entity: fileLevelEntity });
                        }
                      }}
                      aria-label={fileLevelEntity ? t('splitPane.fileObjectTitle', { name: fileLevelEntity.name, type: getEntityTypeLabel(fileLevelEntity.type, language) || t('splitPane.fileFallbackType') }) : (selectedFile || '')}
                      className={cn(
                        "truncate font-semibold text-left transition-colors cursor-pointer rounded px-1.5 py-0.5 -mx-1.5",
                        isFileFocused
                          ? (theme === 'dark'
                              ? "text-ds-indigo-400 bg-ds-indigo-500/15"
                              : "text-ds-indigo-600 bg-ds-indigo-50")
                          : (theme === 'dark'
                              ? "text-ds-zinc-300 hover:text-ds-zinc-100 hover:bg-ds-zinc-800/60"
                              : "text-ds-zinc-700 hover:text-ds-zinc-900 hover:bg-ds-zinc-100")
                      )}
                    >
                      {selectedFile?.split('/').pop()}
                    </button>
                  )}
                </PathHoverCard>
              ) : (
                <PathHoverCard path={selectedDoc?.name || ''} theme={theme}>
                  {(trigger) => (
                    <button
                      {...trigger}
                      type="button"
                      onClick={focusDocument}
                      aria-pressed={isDocumentFocused}
                      title={t('splitPane.focusDocumentTitle', { name: documentLabel })}
                      className={cn(
                        "truncate font-semibold text-left transition-colors cursor-pointer rounded px-1.5 py-0.5 -mx-1.5",
                        isDocumentFocused
                          ? (theme === 'dark' ? "text-ds-indigo-400 bg-ds-indigo-500/15" : "text-ds-indigo-600 bg-ds-indigo-50")
                          : (theme === 'dark'
                              ? "text-ds-zinc-300 hover:text-ds-zinc-100 hover:bg-ds-zinc-800/60"
                              : "text-ds-zinc-700 hover:text-ds-zinc-900 hover:bg-ds-zinc-100")
                      )}
                    >
                      {documentLabel || t('splitPane.documentFallback')}
                    </button>
                  )}
                </PathHoverCard>
              )}
            </div>
            <div className="flex items-center gap-1.5 shrink-0">
              {activeRightTab === 'doc' && selectedDoc && !selectedDoc.name.split('#')[0].toLowerCase().endsWith('.pdf') && formatToUse !== 'image' && (
                <button
                  type="button"
                  onClick={() => setShowDocumentLineNumbers(value => !value)}
                  className={cn(
                    'inline-flex h-7 w-7 items-center justify-center rounded-md border transition-colors',
                    showDocumentLineNumbers
                      ? 'border-ds-indigo-500/40 bg-ds-indigo-500/10 text-ds-indigo-400'
                      : theme === 'dark'
                        ? 'border-ds-zinc-800 text-ds-zinc-500 hover:border-ds-zinc-700 hover:text-ds-zinc-300'
                        : 'border-ds-zinc-200 text-ds-zinc-500 hover:border-ds-zinc-300 hover:text-ds-zinc-700',
                  )}
                  title={t(showDocumentLineNumbers ? 'splitPane.hideDocumentLineNumbers' : 'splitPane.showDocumentLineNumbers')}
                  aria-label={t(showDocumentLineNumbers ? 'splitPane.hideDocumentLineNumbers' : 'splitPane.showDocumentLineNumbers')}
                  aria-pressed={showDocumentLineNumbers}
                >
                  <ListOrdered className="h-3.5 w-3.5" />
                </button>
              )}
              {activeRightTab === 'code' && selectedFile && selectedProject && (
                <InsightDraftAction
                  projectId={selectedProject.id}
                  origin="code"
                  evidence={[{ entity_id: selectedEntity?.file_path === selectedFile ? selectedEntity.id : undefined, source_id: selectedEntity?.source_id, file: selectedFile, start_line: selectedEntity?.start_line }]}
                  defaultTitle={selectedEntity?.file_path === selectedFile ? (selectedEntity.qualified_name || selectedEntity.name) : selectedFile}
                  theme={theme}
                />
              )}
              {activeRightTab === 'code' && selectedFile && selectedProject && (
                <ChangePackageAction
                  projectId={selectedProject.id}
                  target={{
                    entityId: selectedEntity?.file_path === selectedFile ? Number(selectedEntity.id) : undefined,
                    filePath: selectedEntity?.file_path === selectedFile ? undefined : selectedFile,
                    sourceId: selectedEntity?.source_id,
                    label: selectedEntity?.file_path === selectedFile
                      ? (selectedEntity.qualified_name || selectedEntity.name)
                      : selectedFile,
                  }}
                  theme={theme}
                  onOpenCode={(path, line, sourceId) => { void handleFileSelect(path, line, sourceId, true); }}
                  onOpenDoc={onDocFocus}
                />
              )}
              {activeRightTab === 'weborigin' && (webDocument?.url || selectedDoc?.url?.startsWith('http')) && (
                <a
                  href={(webDocument?.url || selectedDoc?.url) ?? undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1 text-ds-indigo-400 hover:text-ds-indigo-300 font-semibold text-xs mr-2 transition-colors"
                >
                  <span>{t('splitPane.openInBrowser')}</span>
                  <ExternalLink className="w-3.5 h-3.5" />
                </a>
              )}

              {/* References Dropdown */}
              <div className="relative shrink-0">
                {(activeRightTab === 'code' || activeRightTab === 'doc') && (
                  <button
                    ref={referencesButtonRef}
                    type="button"
                    onClick={() => {
                      if (!isReferencesDropdownOpen) {
                        setIsReferencesModalMode(false);
                        updateReferencesMenuPosition(false);
                      }
                      setIsReferencesDropdownOpen(!isReferencesDropdownOpen);
                    }}
                    className={cn(
                      "inline-flex h-7 min-w-7 items-center justify-center gap-1 rounded-md border px-1.5 transition-colors duration-150 cursor-pointer",
                      isReferencesDropdownOpen
                        ? "bg-ds-indigo-500/10 border-ds-indigo-500/30 text-ds-indigo-400 hover:bg-ds-indigo-500/20"
                        : (theme === 'dark'
                            ? "bg-transparent border-ds-zinc-800 text-ds-zinc-500 hover:text-ds-zinc-300 hover:border-ds-zinc-700"
                            : "bg-transparent border-ds-zinc-200 text-ds-zinc-405 hover:text-ds-zinc-700 hover:border-ds-zinc-300")
                    )}
                    title={t('splitPane.referencesPanelTitle')}
                    aria-label={referenceBadgeCount > 0 ? `${t('splitPane.references')} (${referenceBadgeText})` : t('splitPane.references')}
                    aria-expanded={isReferencesDropdownOpen}
                  >
                    <Link2 className="h-3.5 w-3.5 text-ds-indigo-400" />
                    {referenceBadgeCount > 0 && (
                      <span
                        data-testid="references-count"
                        className={cn(
                          "px-1 py-0.5 text-[0.5625rem] font-bold rounded-sm leading-none",
                          theme === 'dark' ? "bg-ds-indigo-500/20 text-ds-indigo-300" : "bg-ds-indigo-100 text-ds-indigo-700"
                        )}
                      >
                        {referenceBadgeText}
                      </span>
                    )}
                  </button>
                )}

                {isReferencesDropdownOpen && (
                  <>
                    {/* Mobile Backdrop/Overlay & Desktop Modal Backdrop */}
                    {typeof document !== 'undefined' && createPortal(
                      <div
                        className={cn("fixed inset-0 bg-ds-black/60 backdrop-blur-sm z-[999]", !isReferencesModalMode && "sm:hidden")}
                        onClick={() => {
                          setIsReferencesDropdownOpen(false);
                          setIsReferencesModalMode(false);
                        }}
                      />,
                      document.body,
                    )}

                    {typeof document !== 'undefined' && createPortal(
                    <div
                      style={referencesMenuPosition}
                      className={cn(
                        "min-h-0 max-w-[calc(100vw-2rem)] overflow-hidden rounded-lg border shadow-2xl flex flex-col",
                        theme === 'dark'
                          ? "bg-ds-zinc-950 border-ds-zinc-800 text-ds-zinc-300 shadow-ds-black/80"
                          : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800 shadow-ds-zinc-200"
                    )}>
                    {/* Header */}
                    <div className={cn(
                      "px-4 py-3 border-b text-[0.625rem] font-bold uppercase tracking-wider shrink-0 flex items-center justify-between",
                      theme === 'dark' ? "border-ds-zinc-800 text-ds-zinc-400" : "border-ds-zinc-200 text-ds-zinc-550"
                    )}>
                      <div className="flex items-center gap-1.5">
                        <Layers className="w-3.5 h-3.5 text-ds-indigo-500" />
                        <span>{t('splitPane.docCodeReferencesHeading')}</span>
                      </div>
                      <div className="flex items-center gap-2">
                        {!isReferencesModalMode && (
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              setIsReferencesModalMode(true);
                              updateReferencesMenuPosition(true);
                            }}
                            className="hover:text-ds-indigo-400 transition-colors hidden sm:block"
                            title={t('splitPane.openAsDialogTitle')}
                          >
                            <ExternalLink className="w-3.5 h-3.5" />
                          </button>
                        )}
                        <button
                          onClick={() => {
                            setIsReferencesDropdownOpen(false);
                            setIsReferencesModalMode(false);
                          }}
                          className="hover:text-ds-red-400 transition-colors"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </div>

                    {/* Unified References List */}
                    <div className={cn(
                      "min-h-0 flex-1 overflow-y-auto"
                    )}>
                      {activeRightTab === 'code' && !selectedEntity ? (
                        <div className="p-8 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                          <Layers className="w-8 h-8 text-ds-zinc-650 opacity-50" />
                          <span>{t('splitPane.noParsedFocusObject')}</span>
                        </div>
                      ) : activeRightTab === 'code' && isLoadingEntityNeighbors ? (
                        <div className="p-8 flex flex-col items-center justify-center gap-2.5 text-xs text-ds-zinc-500">
                          <Loader2 className="w-5 h-5 animate-spin text-ds-indigo-500" />
                          <span>{t('splitPane.loadingReferences')}</span>
                        </div>
                      ) : activeRightTab === 'code' ? (
                        Object.keys(entityNeighborGroups).length === 0 ? (
                          <div className="p-8 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                            <Layers className="w-8 h-8 text-ds-zinc-650 opacity-50" />
                            <span>{t('splitPane.noDirectReferencesFor', { name: selectedEntity?.name || '' })}</span>
                          </div>
                        ) : (
                          <div className="py-2">
                            {Object.entries(entityNeighborGroups).map(([group, neighbors]) => (
                              <section key={group} aria-labelledby={`neighbor-group-${group}`}>
                                <h3
                                  id={`neighbor-group-${group}`}
                                  className="px-4 pt-3 pb-1 text-[0.625rem] font-bold uppercase tracking-wider text-ds-zinc-500"
                                >
                                  {neighborGroupLabels[group] || group.replace(':', ' · ')}
                                </h3>
                                {neighbors.map((neighbor) => {
                                  const entity = neighbor.entity;
                                  const document = neighbor.document;
                                  const reference = neighbor.reference;
                                  const externalMeta = neighbor.meta?.external;
                                  const externalCategory = externalMeta && typeof externalMeta === 'object' ? String((externalMeta as { category?: unknown }).category ?? '') : '';
                                  const canOpenTarget = !!entity || !!document?.file_path || !!document?.url;
                                  const openNeighbor = () => {
                                    if (entity) {
                                      if (handleEntitySelectAndOpen) {
                                        handleEntitySelectAndOpen(entity);
                                      } else {
                                        handleFileSelect(entity.file_path, entity.start_line, entity.source_id);
                                      }
                                    } else if (document?.file_path || document?.url) {
                                      // This panel is pinned to the code/doc view (activeRightTab is a fixed
                                      // prop here, see page.tsx renderPanel) — routing a document through the
                                      // generic handleFileSelect would also null out the global selectedEntity,
                                      // which every open callgraph panel unconditionally mirrors (see page.tsx's
                                      // unfrozen-panel sync) and would blank to "Bitte zuerst fokussieren".
                                      // onDocFocus opens/targets a 'doc' panel without touching it. This is the
                                      // last caller of that path -- the Graph View decides its target view once,
                                      // inside handlePanelFileSelect (O-091), and no longer routes here.
                                      if (onDocFocus && document.source_id) {
                                        const sourceType = document.source_type?.toLowerCase();
                                        const isWebOrigin = isWebSourceType(sourceType);
                                        const documentPath = document.file_path || document.url || '';
                                        const viewerPath = isWebOrigin && document.url
                                          ? document.url
                                          : documentPath;
                                        onDocFocus(viewerPath, document.source_id, {
                                          chunkId: document.chunk_id ?? undefined,
                                          excerpt: document.excerpt || undefined,
                                          page: document.page,
                                          section: document.section,
                                          startLine: document.start_line,
                                          endLine: document.end_line,
                                          url: document.url,
                                          urlAnchor: document.url_anchor,
                                          sourceRevision: document.source_revision,
                                          locatorPrecision: document.locator_precision,
                                          type: document.source_type,
                                          isWebOrigin,
                                        });
                                      } else {
                                        handleFileSelect(document.file_path || document.url || '', null, document.source_id || selectedEntity?.source_id);
                                      }
                                    }
                                    setIsReferencesDropdownOpen(false);
                                  };
                                  return (
                                    <div
                                      key={neighbor.edge_id}
                                      className="w-full flex items-stretch"
                                    >
                                      <button
                                        className={cn(
                                          "min-w-0 flex-1 px-4 py-2.5 text-left flex items-center gap-2 transition-colors",
                                          theme === 'dark' ? "hover:bg-ds-zinc-900/60" : "hover:bg-ds-zinc-50"
                                        )}
                                        disabled={!canOpenTarget}
                                        onClick={openNeighbor}
                                      >
                                      <KnowledgeNodeIcon
                                        node={document
                                          ? { type: 'document', source_type: document.source_type }
                                          : { type: 'entity' }}
                                        className={cn('w-4 h-4 shrink-0', document ? 'text-ds-emerald-400' : 'text-ds-indigo-400')}
                                      />
                                      <span className="min-w-0 flex-1">
                                        <span className="block truncate text-xs font-semibold font-mono">
                                          {entity?.name || document?.title || neighbor.dst_name}
                                        </span>
                                        <span className="block truncate text-[0.625rem] text-ds-zinc-500 font-mono">
                                          {entity?.file_path || document?.file_path || document?.url || document?.source_type || (externalCategory ? t('splitPane.externalLabel', { category: externalCategory }) : t('splitPane.unresolvedLabel'))}
                                        </span>
                                      </span>
                                      {document?.section && (
                                        <span className="max-w-28 truncate text-[0.5625rem] text-ds-zinc-500 font-mono" title={document.section}>
                                          {document.section}
                                        </span>
                                      )}
                                      {document?.page != null && (
                                        <span className="text-[0.5625rem] text-ds-zinc-500 font-mono">S.{document.page}</span>
                                      )}
                                      {entity?.start_line && (
                                        <span className="text-[0.5625rem] text-ds-zinc-500 font-mono">L{entity.start_line}</span>
                                      )}
                                      </button>
                                      {reference?.file_path && reference.start_line != null && (
                                        <button
                                          type="button"
                                          className={cn(
                                            "shrink-0 px-2 text-[0.5625rem] font-mono transition-colors",
                                            theme === 'dark'
                                              ? "text-ds-zinc-500 hover:bg-ds-zinc-900/80 hover:text-ds-indigo-300"
                                              : "text-ds-zinc-500 hover:bg-ds-zinc-100 hover:text-ds-indigo-600"
                                          )}
                                          title={t('splitPane.openReferenceAtLine', {
                                            file: reference.file_path,
                                            line: reference.start_line,
                                          })}
                                          aria-label={t('splitPane.openReferenceAtLine', {
                                            file: reference.file_path,
                                            line: reference.start_line,
                                          })}
                                          onClick={(event) => {
                                            event.stopPropagation();
                                            handleFileSelect(
                                              reference.file_path!,
                                              reference.start_line,
                                              reference.source_id,
                                            );
                                            setIsReferencesDropdownOpen(false);
                                          }}
                                        >
                                          ↗ L{reference.start_line}
                                        </button>
                                      )}
                                    </div>
                                  );
                                })}
                                {entityNeighborPage[group]?.has_more && (
                                  <LoadMoreButton
                                    testId={`neighbors-more-${group}`}
                                    theme={theme}
                                    loading={loadingNeighborGroup === group}
                                    disabled={loadingNeighborGroup !== null}
                                    remaining={entityNeighborPage[group].total === null ? null : Math.max(0, (entityNeighborPage[group].total as number) - neighbors.length)}
                                    onClick={() => { void loadMoreNeighbors(group); }}
                                  />
                                )}
                              </section>
                            ))}
                          </div>
                        )
                      ) : isLoadingRefsToUse ? (
                        <div className="p-8 flex flex-col items-center justify-center gap-2.5 text-xs text-ds-zinc-500">
                          <Loader2 className="w-5 h-5 animate-spin text-ds-indigo-500" />
                          <span>{t('splitPane.searchingCodeReferences') || "Suche Referenzen..."}</span>
                        </div>
                      ) : referencesToUse.length === 0 ? (
                        <div className="p-8 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                          <Layers className="w-8 h-8 text-ds-zinc-650 opacity-50" />
                          <span>{t('splitPane.noCodeReferences') || "Keine Referenzen vorhanden"}</span>
                        </div>
                      ) : (
                        <div className={cn("divide-y", theme === 'dark' ? "divide-zinc-900 border-ds-zinc-900" : "divide-zinc-200")}>
                          {referencesToUse.map((ref, idx) => {
                            const isEntity = ref.node_type === 'entity';
                            const parts = (ref.file_path || "").split('/');
                            const filename = parts.pop();
                            const folderPath = parts.join('/');

                            return (
                              <button
                                key={idx}
                                id={`ref-item-${idx}`}
                                className={cn(
                                  "w-full text-left px-4 py-3 text-xs flex flex-col gap-2 transition-colors cursor-pointer block",
                                  theme === 'dark'
                                    ? "hover:bg-ds-zinc-900/50 text-ds-zinc-300"
                                    : "hover:bg-ds-zinc-50 text-ds-zinc-800"
                                )}
                                onClick={() => handleReferenceItemClick(ref)}
                              >
                                <div className="flex items-start justify-between gap-2">
                                  <div className="flex items-center gap-2 overflow-hidden">
                                    <KnowledgeNodeIcon
                                      node={isEntity ? { type: 'entity' } : ref}
                                      className={cn('w-4 h-4 shrink-0', isEntity ? 'text-ds-indigo-400' : 'text-ds-emerald-400')}
                                    />
                                    <div className="flex flex-col truncate">
                                      <span className={cn(
                                        "font-semibold font-mono",
                                        theme === 'dark' ? "text-ds-zinc-200" : "text-ds-zinc-800"
                                      )}>
                                        {ref.name || ref.title}
                                      </span>
                                      {folderPath && (
                                        <span className="text-[0.625rem] text-ds-zinc-500 font-mono truncate">
                                          {folderPath}/
                                        </span>
                                      )}
                                    </div>
                                  </div>
                                  <span className={cn(
                                    "px-2 py-0.5 text-[0.5625rem] font-bold rounded font-mono shrink-0 border uppercase tracking-wider",
                                    ref.line
                                      ? (theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-400" : "bg-ds-zinc-100 border-ds-zinc-200 text-ds-zinc-605")
                                      : (theme === 'dark' ? "bg-ds-emerald-500/10 border-ds-emerald-500/20 text-ds-emerald-400" : "bg-ds-emerald-50 border-ds-emerald-200 text-ds-emerald-700")
                                  )}>
                                    {ref.line ? t('splitPane.lineLabel', { line: ref.line }) : (ref.source || "Document")}
                                  </span>
                                </div>

                                {ref.preview && (
                                  <div className={cn(
                                    "p-2 rounded-lg font-mono text-[0.625rem] border-l-2 transition-colors overflow-x-auto w-full",
                                    theme === 'dark'
                                      ? "bg-ds-zinc-900/80 border-ds-indigo-500 text-ds-zinc-350"
                                      : "bg-ds-zinc-50 border-ds-indigo-600 text-ds-zinc-600"
                                  )}>
                                    <pre className="whitespace-pre overflow-x-auto select-none">
                                      {ref.preview}
                                    </pre>
                                  </div>
                                )}
                              </button>
                            );
                          })}
                          {docRefsHaveMore && (
                            <LoadMoreButton
                              testId="references-more"
                              theme={theme}
                              loading={docRefs.isLoadingMore}
                              disabled={docRefs.isLoadingMore}
                              remaining={Math.max(0, docRefs.total - referencesToUse.length)}
                              onClick={() => { void docRefs.loadMore(); }}
                            />
                          )}
                        </div>
                      )}
                    </div>

                    {/* Detailed Drilldown Dialog for Clicked Reference Item */}
                    {focusedRefNode && (
                      <div className="fixed inset-0 bg-ds-black/70 backdrop-blur-sm z-[2000] flex items-center justify-center p-4 animate-in fade-in duration-200">
                        <div className={cn(
                          "w-full max-w-3xl max-h-[80vh] rounded-lg border shadow-2xl flex flex-col overflow-hidden animate-in zoom-in-95 duration-200",
                          theme === 'dark' ? "bg-ds-zinc-950 border-ds-zinc-800 text-ds-zinc-300 shadow-ds-black" : "bg-ds-white border-ds-zinc-200 text-ds-zinc-800 shadow-ds-zinc-300"
                        )}>
                          {/* Header */}
                          <div className={cn(
                            "px-4 py-3 border-b flex items-center justify-between font-semibold shrink-0 text-sm",
                            theme === 'dark' ? "border-ds-zinc-800" : "border-ds-zinc-200"
                          )}>
                            <div className="flex items-center gap-2">
                              <Layers className="w-4 h-4 text-ds-indigo-500 animate-pulse" />
                              <span>{t('splitPane.referencesForPrefix')} <strong className="font-mono text-ds-indigo-400">{focusedRefNode.name || focusedRefNode.title}</strong></span>
                            </div>
                            <button
                              onClick={() => setFocusedRefNode(null)}
                              className="p-1 rounded-lg hover:bg-ds-zinc-800/20 text-ds-zinc-550 hover:text-ds-zinc-300 transition-colors"
                            >
                              <X className="w-4.5 h-4.5" />
                            </button>
                          </div>

                          {/* Body */}
                          <div className="flex-1 overflow-y-auto p-4 space-y-3">
                            {isLoadingFocusedRefRefs ? (
                              <div className="p-12 flex flex-col items-center justify-center gap-3 text-xs text-ds-zinc-500">
                                <Loader2 className="w-6 h-6 animate-spin text-ds-indigo-500" />
                                <span>{t('splitPane.loadingLinkedReferences')}</span>
                              </div>
                            ) : focusedRefReferences.length === 0 ? (
                              <div className="p-12 text-center text-xs text-ds-zinc-500 italic flex flex-col items-center gap-2">
                                <Layers className="w-8 h-8 text-ds-zinc-650 opacity-40" />
                                <span>{t('splitPane.noDirectLinksInGraph')}</span>
                              </div>
                            ) : (
                              <div className="space-y-3">
                                {focusedRefReferences.map((ref, idx) => {
                                  const isEntity = ref.node_type === 'entity';

                                  return (
                                    <div
                                      key={idx}
                                      onClick={() => {
                                        if (ref.url && ref.url !== "#") {
                                          window.open(ref.url, '_blank', 'noopener,noreferrer');
                                        } else {
                                          handleFileSelect(ref.file_path, ref.line, ref.source_id);
                                        }
                                        setFocusedRefNode(null);
                                        setIsReferencesDropdownOpen(false);
                                        setIsReferencesModalMode(false);
                                      }}
                                      className={cn(
                                        "p-4 rounded-lg border text-xs flex flex-col gap-2 transition-all cursor-pointer hover:scale-[1.01] duration-150",
                                        theme === 'dark'
                                          ? "bg-ds-zinc-900/60 border-ds-zinc-805 hover:bg-ds-zinc-900 hover:border-ds-indigo-500/40"
                                          : "bg-ds-zinc-50 border-ds-zinc-200 hover:bg-ds-zinc-100 hover:border-ds-indigo-650/40"
                                      )}
                                    >
                                      <div className="flex items-start justify-between gap-2">
                                        <div className="flex items-center gap-2.5 overflow-hidden">
                                          <KnowledgeNodeIcon
                                            node={isEntity ? { type: 'entity' } : ref}
                                            className={cn('w-4 h-4 shrink-0', isEntity ? 'text-ds-indigo-400' : 'text-ds-emerald-400')}
                                          />
                                          <div className="flex flex-col truncate">
                                            <span className={cn(
                                              "font-semibold font-mono",
                                              theme === 'dark' ? "text-ds-zinc-200" : "text-ds-zinc-805"
                                            )}>
                                              {ref.name || ref.title}
                                            </span>
                                            {ref.file_path && (
                                              <span className="text-[0.625rem] text-ds-zinc-500 font-mono truncate">
                                                {ref.file_path}
                                              </span>
                                            )}
                                          </div>
                                        </div>

                                        <div className="flex items-center gap-1.5 shrink-0">
                                          {ref.line ? (
                                            <span className={cn(
                                              "px-2 py-0.5 text-[0.5625rem] font-bold rounded font-mono border uppercase tracking-wider",
                                              theme === 'dark' ? "bg-ds-zinc-900 border-ds-zinc-800 text-ds-zinc-400" : "bg-ds-zinc-100 border-ds-zinc-200 text-ds-zinc-600"
                                            )}>
                                              {t('splitPane.lineLabel', { line: ref.line })}
                                            </span>
                                          ) : (
                                            <span className={cn(
                                              "px-2 py-0.5 text-[0.5625rem] font-bold rounded border uppercase tracking-wider",
                                              theme === 'dark' ? "bg-ds-emerald-500/10 border-ds-emerald-500/20 text-ds-emerald-400" : "bg-ds-emerald-50 border-ds-emerald-200 text-ds-emerald-700"
                                            )}>
                                              {ref.source || t('splitPane.localSourceBadge')}
                                            </span>
                                          )}
                                        </div>
                                      </div>

                                      {ref.preview && (
                                        <div className={cn(
                                          "p-3 rounded-lg font-mono text-[0.625rem] border-l-2 overflow-x-auto w-full",
                                          theme === 'dark'
                                            ? "bg-ds-zinc-950/80 border-ds-indigo-500 text-ds-zinc-350"
                                            : "bg-ds-white border-ds-indigo-650 text-ds-zinc-600"
                                        )}>
                                          {ref.preview}
                                        </div>
                                      )}
                                    </div>
                                  );
                                })}
                                {focusRefs.hasMore && (
                                  <LoadMoreButton
                                    testId="focused-references-more"
                                    theme={theme}
                                    loading={focusRefs.isLoadingMore}
                                    disabled={focusRefs.isLoadingMore}
                                    remaining={Math.max(0, focusRefs.total - focusedRefReferences.length)}
                                    onClick={() => { void focusRefs.loadMore(); }}
                                  />
                                )}
                              </div>
                            )}
                          </div>
                        </div>
                      </div>
                    )}
                  </div>,
                    document.body,
                    )}
                </>
                )}
              </div>

            </div>
          </div>}

          {/* Editor wrapper — only when NOT in graph mode */}
          {activeRightTab === 'code' && <EntityAnalysisDetails key={`${selectedProject?.id}:${selectedFile}`} entity={selectedEntity} fileEntity={fileLevelEntity} entities={projectEntities} filePath={selectedFile} projectId={selectedProject?.id} theme={theme} onOpenFile={(path, line, sourceId) => { void handleFileSelect(path, line, sourceId, true); }} />}
          {activeRightTab !== 'graph' && <div className="flex-1 overflow-hidden relative flex flex-col">
            {isLoadingToUse ? (
              <div className={cn(
                "flex-1 flex flex-col items-center justify-center gap-3",
                theme === 'dark' ? "bg-ds-zinc-950 text-ds-zinc-400" : "bg-ds-zinc-50 text-ds-zinc-655"
              )}>
                <div className="relative">
                  <div className={cn(
                    "w-12 h-12 rounded-full border-2 animate-spin",
                    activeRightTab === 'code' ? (theme === 'dark' ? "border-ds-blue-500/20 border-t-blue-500" : "border-ds-blue-600/20 border-t-blue-600") :
                    activeRightTab === 'weborigin' ? (theme === 'dark' ? "border-ds-emerald-500/20 border-t-emerald-500" : "border-ds-emerald-600/20 border-t-emerald-600") :
                    (theme === 'dark' ? "border-ds-orange-500/20 border-t-orange-500" : "border-ds-orange-600/20 border-t-orange-600")
                  )} />
                  {activeRightTab === 'code' ? (
                    <Terminal className={cn("w-5 h-5 absolute inset-0 m-auto animate-pulse", theme === 'dark' ? "text-ds-blue-500" : "text-ds-blue-600")} />
                  ) : activeRightTab === 'weborigin' ? (
                    <Globe className={cn("w-5 h-5 absolute inset-0 m-auto animate-pulse", theme === 'dark' ? "text-ds-emerald-500" : "text-ds-emerald-600")} />
                  ) : (
                    <BookOpen className={cn("w-5 h-5 absolute inset-0 m-auto animate-pulse", theme === 'dark' ? "text-ds-orange-500" : "text-ds-orange-600")} />
                  )}
                </div>
                <div className="flex flex-col items-center gap-1">
                  <span className="text-sm font-semibold tracking-wide">
                    {activeRightTab === 'code' ? t('splitPane.loadingCodeFile') :
                     activeRightTab === 'weborigin' ? t('splitPane.loadingWebOrigin') :
                     t('splitPane.loadingDocument')}
                  </span>
                  <span className={cn(
                    "text-xs font-mono max-w-md truncate px-4",
                    theme === 'dark' ? "text-ds-zinc-550" : "text-ds-zinc-400"
                  )}>
                    {selectedDoc?.name || selectedFile}
                  </span>
                </div>
              </div>
            ) : activeRightTab === 'weborigin' && selectedDoc ? (
              <div className={cn("flex-1 overflow-hidden flex flex-col", theme === 'dark' ? "bg-ds-zinc-950" : "bg-ds-white")}>
                {selectedDoc.excerpt && (
                  <div className={cn(
                    'shrink-0 border-b px-4 py-3',
                    theme === 'dark' ? 'border-ds-indigo-500/20 bg-ds-indigo-950/25' : 'border-ds-indigo-200 bg-ds-indigo-50',
                  )}>
                    <div className="flex items-center gap-2 mb-1 text-[0.625rem] font-bold uppercase tracking-wider text-ds-indigo-400">
                      <BookOpen className="w-3.5 h-3.5" />
                      <span>{selectedDoc.section || (selectedDoc.page ? t('chatView.walkthroughPage', { page: selectedDoc.page }) : t('splitPane.documentViewerLabel'))}</span>
                    </div>
                    <p className={cn(
                      'text-xs leading-relaxed line-clamp-3 max-w-5xl',
                      theme === 'dark' ? 'text-ds-zinc-300' : 'text-ds-zinc-700',
                    )}>{selectedDoc.excerpt}</p>
                  </div>
                )}
                <div className="min-h-0 flex-1 overflow-hidden">
                  {webDocument ? (
                    <WebDocumentView
                      document={webDocument}
                      theme={theme}
                      locator={{ anchor: selectedDoc.urlAnchor, section: selectedDoc.section || webDocument.locator?.section, excerpt: webDocument.locator?.excerpt || selectedDoc.excerpt }}
                      onOpenKnown={openKnownWebDocument}
                      onOpenCode={(path, line, sourceId) => { void handleFileSelect(path, line, sourceId, true); }}
                    />
                  ) : webDocumentError !== null && (
                    <p role="alert" className="flex items-center justify-center gap-1.5 p-6 text-center text-xs text-ds-red-400">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0" aria-hidden />{webDocumentError || t('webDocument.loadError')}
                    </p>
                  )}
                </div>
              </div>
            ) : activeRightTab === 'doc' && selectedDoc ? (
              <div className="flex-1 overflow-hidden flex flex-col bg-ds-zinc-955">
                {selectedDoc.excerpt && (
                  <div className={cn(
                    'shrink-0 border-b px-4 py-3',
                    theme === 'dark' ? 'border-ds-indigo-500/20 bg-ds-indigo-950/25' : 'border-ds-indigo-200 bg-ds-indigo-50',
                  )}>
                    <div className="flex items-center gap-2 mb-1 text-[0.625rem] font-bold uppercase tracking-wider text-ds-indigo-400">
                      <BookOpen className="w-3.5 h-3.5" />
                      <span>{selectedDoc.section || (selectedDoc.page ? t('chatView.walkthroughPage', { page: selectedDoc.page }) : t('splitPane.documentViewerLabel'))}</span>
                    </div>
                    <p className={cn(
                      'text-xs leading-relaxed line-clamp-3 max-w-5xl',
                      theme === 'dark' ? 'text-ds-zinc-300' : 'text-ds-zinc-700',
                    )}>{selectedDoc.excerpt}</p>
                  </div>
                )}
                {selectedDoc.name.split('#')[0].toLowerCase().endsWith('.pdf') ? (
                  <iframe
                    src={`${API_URL}/knowledge-sources/${selectedDoc.id}/raw?path=${encodeURIComponent(selectedDoc.name.split('#')[0])}&theme=${theme}${selectedDoc.page ? `#page=${selectedDoc.page}` : ''}`}
                    className="w-full h-full border-none bg-ds-zinc-900"
                    title={selectedDoc.name}
                  />
                ) : formatToUse === 'image' ? (
                  <div className="flex-1 overflow-auto flex items-center justify-center p-6 bg-ds-zinc-925">
                    {/* next/image needs a build-time-known remote host, but API_URL is a
                        runtime env var so the same image works for every self-hosted
                        customer (see CLAUDE.md) — a static remotePatterns allowlist isn't
                        possible here. Not a primary-LCP image either (document viewer). */}
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={`${API_URL}/knowledge-sources/${selectedDoc.id}/raw?path=${encodeURIComponent(selectedDoc.name.split('#')[0])}`}
                      alt={selectedDoc.name}
                      className="max-w-full max-h-full object-contain rounded-lg shadow-lg"
                    />
                  </div>
                ) : (
                  <div className={cn(
                    "flex-1 overflow-y-auto p-6 md:p-8 space-y-6 prose prose-invert max-w-none",
                    theme === 'dark' ? "text-ds-zinc-350" : "text-ds-zinc-800 bg-ds-white"
                  )}>
                    <div className={cn("border-b pb-4 mb-6 max-w-3xl mx-auto", theme === 'dark' ? "border-ds-zinc-800/80" : "border-ds-zinc-200")}>
                      <h1 className="text-2xl font-bold tracking-tight mb-2">
                        {selectedDoc.name}
                      </h1>
                      <div className="flex items-center gap-2 text-xs text-ds-zinc-500">
                        <span>{t('splitPane.knowledgeSourceLabel')}</span>
                        <span>•</span>
                        <span>{t('splitPane.documentViewerLabel')}</span>
                      </div>
                    </div>
                    <div className="max-w-3xl mx-auto" ref={documentContentRef}>
                      {formatToUse === 'markdown' ? (
                        <MarkdownContent content={contentToUse} onFileClick={handleFileSelect} theme={theme} showLineNumbers={showDocumentLineNumbers} basePath={selectedDoc.name.split('#')[0]} baseSourceId={String(selectedDoc.id)} />
                      ) : formatToUse === 'html' ? (
                        <div
                          className="font-sans text-sm leading-relaxed"
                          dangerouslySetInnerHTML={{ __html: sanitizeHtml(contentToUse) }}
                        />
                      ) : (
                        <div className="whitespace-pre-wrap font-sans text-sm leading-relaxed">
                          {contentToUse.split('\n').map((line, index) => (
                            <div
                              key={index}
                              data-document-line-start={index + 1}
                              data-document-line-end={index + 1}
                              className={showDocumentLineNumbers ? 'grid grid-cols-[2.5rem_minmax(0,1fr)] gap-3' : undefined}
                            >
                              {showDocumentLineNumbers && <span aria-hidden="true" className="select-none text-right text-ds-zinc-500/70">{index + 1}</span>}
                              <span>{line || '\u00a0'}</span>
                            </div>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                )}
              </div>
            ) : selectedFile && (
              <>
                <div className={cn(
                  "flex items-center py-1.5 border-b select-none z-10 transition-colors duration-200 shrink-0",
                  theme === 'dark' ? "bg-ds-zinc-950 border-ds-zinc-900 text-ds-zinc-400" : "bg-ds-zinc-100 border-ds-zinc-200 text-ds-zinc-650"
                )}>
                  {/* Left spacer showing current column (C:XX) */}
                  <div
                    style={{ width: `${editorContentLeft}px` }}
                    className={cn(
                      "shrink-0 text-right pr-2 text-ds-indigo-500 font-bold border-r mr-2 text-[0.625rem] select-none flex items-center justify-end font-mono",
                      theme === 'dark' ? "border-ds-zinc-800 text-ds-indigo-400" : "border-ds-zinc-300 text-ds-indigo-650"
                    )}
                  >
                    C:{cursorColumn}
                  </div>

                  {/* Scrollable Ruler Container */}
                  <div className="flex-1 overflow-hidden">
                    <div
                      ref={rulerRef}
                      className="flex flex-col whitespace-nowrap"
                      style={{ transform: 'translateX(0px)', transition: 'none' }}
                    >
                      <div
                        className="flex leading-none font-mono tracking-normal py-0.5"
                        style={{ fontSize: editorFontSize, fontFamily: editorFontFamily }}
                      >
                        {RULER_COLUMNS.map(c => {
                          const isCobol = detectLanguage(selectedFile) === 'cobol';
                          const numStr = String(cursorColumn);
                          const cursorStart = cursorColumn;
                          const cursorEnd = cursorColumn + numStr.length - 1;
                          const isCurrent = c >= cursorStart && c <= cursorEnd;

                          // Determine the character to display
                          const val = isCurrent ? numStr[c - cursorStart] : "*";

                          // Determine COBOL zone colors if isCobol
                          let zoneBg = "";
                          let zoneText = "";
                          if (isCobol) {
                            if (c >= 1 && c <= 6) {
                              zoneBg = theme === 'dark' ? "bg-ds-zinc-900/40" : "bg-ds-zinc-200/60";
                              zoneText = "text-ds-zinc-500";
                            } else if (c === 7) {
                              zoneBg = theme === 'dark' ? "bg-ds-amber-500/20" : "bg-ds-amber-500/30";
                              zoneText = "text-ds-amber-500 font-bold dark:text-ds-amber-400";
                            } else if (c >= 8 && c <= 11) {
                              zoneBg = theme === 'dark' ? "bg-ds-blue-500/15" : "bg-ds-blue-500/25";
                              zoneText = "text-ds-blue-500 font-semibold dark:text-ds-blue-400";
                            } else if (c >= 12 && c <= 72) {
                              zoneBg = theme === 'dark' ? "bg-ds-emerald-500/10" : "bg-ds-emerald-500/15";
                              zoneText = "text-ds-emerald-650 dark:text-ds-emerald-400";
                            } else if (c >= 73 && c <= 80) {
                              zoneBg = theme === 'dark' ? "bg-ds-zinc-900/40" : "bg-ds-zinc-200/60";
                              zoneText = "text-ds-zinc-500";
                            } else {
                              zoneText = theme === 'dark' ? "text-ds-zinc-650" : "text-ds-zinc-400";
                            }
                          } else {
                            zoneText = theme === 'dark' ? "text-ds-zinc-550" : "text-ds-zinc-450";
                          }

                          return (
                            <span
                              key={`ruler-${c}`}
                              className={cn(
                                "inline-block text-center select-none transition-colors",
                                zoneBg,
                                zoneText,
                                isCurrent && "bg-ds-indigo-600 text-ds-white font-bold rounded-sm scale-110 shadow-sm z-10"
                              )}
                              style={{ width: '1ch' }}
                            >
                              {val}
                            </span>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  {/* Zone Badge */}
                  <div className={cn(
                    "shrink-0 flex items-center px-3 border-l ml-2",
                    theme === 'dark' ? "border-ds-zinc-800" : "border-ds-zinc-300"
                  )}>
                    <span className={cn(
                      "text-[0.5625rem] font-bold uppercase tracking-wider px-2 py-0.5 rounded",
                      detectLanguage(selectedFile) === 'cobol'
                        ? (
                            cursorColumn >= 1 && cursorColumn <= 6 ? (theme === 'dark' ? "bg-ds-zinc-800 text-ds-zinc-300" : "bg-ds-zinc-700 text-ds-white") :
                            cursorColumn === 7 ? (theme === 'dark' ? "bg-ds-amber-500/20 text-ds-amber-400" : "bg-ds-amber-500 text-ds-white shadow-sm") :
                            cursorColumn >= 8 && cursorColumn <= 11 ? (theme === 'dark' ? "bg-ds-blue-500/20 text-ds-blue-400" : "bg-ds-blue-600 text-ds-white shadow-sm") :
                            cursorColumn >= 12 && cursorColumn <= 72 ? (theme === 'dark' ? "bg-ds-emerald-500/20 text-ds-emerald-400" : "bg-ds-emerald-600 text-ds-white shadow-sm") :
                            (theme === 'dark' ? "bg-ds-zinc-800 text-ds-zinc-300" : "bg-ds-zinc-700 text-ds-white")
                          )
                        : (theme === 'dark' ? "bg-ds-zinc-800 text-ds-zinc-300" : "bg-ds-zinc-700 text-ds-white")
                    )}>
                      {detectLanguage(selectedFile) === 'cobol' ? (
                        cursorColumn >= 1 && cursorColumn <= 6 ? "Sequence (1-6)" :
                        cursorColumn === 7 ? "Indicator (7)" :
                        cursorColumn >= 8 && cursorColumn <= 11 ? "Area A (8-11)" :
                        cursorColumn >= 12 && cursorColumn <= 72 ? "Area B (12-72)" :
                        "Program ID (73-80)"
                      ) : (
                        `Col: ${cursorColumn}`
                      )}
                    </span>
                  </div>
                </div>
                <Editor
                  theme={theme === 'dark' ? "vs-dark" : "light"}
                  onMount={handleEditorDidMountLocal}
                  loading={
                    <div className="absolute inset-0 flex items-center justify-center bg-ds-zinc-950 text-ds-zinc-500 text-xs gap-2">
                      <Loader2 className="w-4 h-4 animate-spin text-ds-indigo-500" />
                      {t('splitPane.editorLoading')}
                    </div>
                  }
                  defaultLanguage={detectLanguage(selectedFile)}
                  value={contentToUse}
                  options={{
                    glyphMargin: true,
                    fontSize: editorFontSize,
                    fontFamily: editorFontFamily,
                    minimap: { enabled: editorMinimap },
                    scrollBeyondLastLine: false,
                    lineNumbers: 'on',
                    padding: { top: 16, bottom: 16 },
                    readOnly: true,
                    domReadOnly: true,
                    cursorBlinking: 'smooth',
                    cursorSmoothCaretAnimation: 'on',
                    renderLineHighlight: 'all',
                    // Keine vertikalen Spaltenlinien im Code: Das kompakte
                    // COBOL-Lineal oberhalb des Editors zeigt die Zonen bereits,
                    // fünf zusätzliche Monaco-Ruler liefen durch den Quelltext.
                    rulers: [],
                    scrollbar: {
                      vertical: 'visible',
                      horizontal: 'auto',
                      verticalScrollbarSize: 8,
                      horizontalScrollbarSize: 8,
                    },
                    roundedSelection: true,
                  }}
                />
              </>
            )}
          </div>}
        </div>
      )}
    </AnimatePresence>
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
            // The object was focused when the menu opened; this reuses the
            // existing references dropdown for the same focused selection.
            handleEntitySelectRef.current?.(entityMenu.entity);
            setReferencesTab('code');
            setFocusedRefNode(null);
            setIsReferencesModalMode(false);
            setIsReferencesDropdownOpen(true);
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
};

/** Schaltfläche "Weitere laden": Nachladen geschieht nur auf Klick, nie automatisch beim Scrollen. */
function LoadMoreButton({ theme, loading, disabled, remaining, onClick, testId }: {
  theme: string;
  loading: boolean;
  disabled: boolean;
  /** Anzahl noch nicht geladener Einträge; null = unbekannt. */
  remaining: number | null;
  onClick: () => void;
  testId: string;
}) {
  const { t } = useLanguage();
  return (
    <button
      type="button"
      data-testid={testId}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        "flex w-full items-center gap-1.5 px-4 py-2 text-left text-[0.6875rem] font-medium transition-colors disabled:opacity-60",
        theme === 'dark' ? "text-ds-indigo-300 hover:bg-ds-zinc-900/60" : "text-ds-indigo-700 hover:bg-ds-zinc-50"
      )}
    >
      {loading && <Loader2 className="h-3 w-3 animate-spin" />}
      {remaining === null
        ? t('splitPane.loadMore')
        : t('splitPane.loadMoreCount', { count: Math.min(REFERENCE_PAGE_SIZE, remaining), remaining })}
    </button>
  );
}
