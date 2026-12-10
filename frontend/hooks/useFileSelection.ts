import type { editor as MonacoEditor } from 'monaco-editor';
import type { MutableRefObject } from 'react';
import { useCallback } from 'react';

import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import { resolveReferenceTarget } from '@/lib/referenceTarget';
import type { RequestGate } from '@/lib/requestGate';
import type { ChatSession, KnowledgeSource, Project } from '@/types/domain';
import type { useKnowledgeSources } from './useKnowledgeSources';
import type { useWorkspaceLayout } from './useWorkspaceLayout';

type Workspace = ReturnType<typeof useWorkspaceLayout>;
type Sources = ReturnType<typeof useKnowledgeSources>;

export interface FileSelectionOptions {
  t: (key: string, vars?: Record<string, string | number>) => string;
  showToast: ShowToast;
  theme: string;
  selectedProject: Project | null;
  sessions: ChatSession[];
  activeSessionId: number | null;
  connectedSources: KnowledgeSource[];
  resetChatSession: () => void;
  fileContentGate: RequestGate;
  editorRef: MutableRefObject<MonacoEditor.IStandaloneCodeEditor | null>;
  isEditorNavigatingRef: MutableRefObject<boolean>;
  loadFileReferences: Sources['loadFileReferences'];
  setIsReferencesDropdownOpen: Sources['setIsReferencesDropdownOpen'];
  ensureLivePanelType: Workspace['ensureLivePanelType'];
  setActiveMobileTab: Workspace['setActiveMobileTab'];
  setActiveRightTab: Workspace['setActiveRightTab'];
  setFileContent: Workspace['setFileContent'];
  setFileContentFormat: Workspace['setFileContentFormat'];
  setFileNavStack: Workspace['setFileNavStack'];
  setIsEditorMaximized: Workspace['setIsEditorMaximized'];
  setIsLoadingFile: Workspace['setIsLoadingFile'];
  setSelectedDoc: Workspace['setSelectedDoc'];
  setSelectedEntity: Workspace['setSelectedEntity'];
  setSelectedFile: Workspace['setSelectedFile'];
  setSelectedLine: Workspace['setSelectedLine'];
}

/** Öffnet eine Datei oder ein Dokument im passenden Panel, lädt den Inhalt und markiert die Zielzeile. */
export function useFileSelection({
  t, showToast, theme, selectedProject, sessions, activeSessionId, connectedSources, resetChatSession,
  fileContentGate, editorRef, isEditorNavigatingRef, loadFileReferences, setIsReferencesDropdownOpen,
  ensureLivePanelType, setActiveMobileTab, setActiveRightTab, setFileContent, setFileContentFormat,
  setFileNavStack, setIsEditorMaximized, setIsLoadingFile, setSelectedDoc, setSelectedEntity, setSelectedFile,
  setSelectedLine,
}: FileSelectionOptions) {
  return useCallback(async (path: string | null, line: number | null = null, sourceId: string | number | null = null, projectOverride: Project | null = null) => {
    if (!path) return;
    // Chunks einer Datei liegen unter "<pfad>#<suffix>" — für die Dateiauswahl
    // zählt nur der Pfad davor.
    const cleanPath = path && path.includes('#') ? path.split('#')[0] : path;

    const project = projectOverride || selectedProject;
    if (!isEditorNavigatingRef.current) {
      setFileNavStack([]);
      setIsEditorMaximized(false);
    }
    isEditorNavigatingRef.current = false;
    setActiveMobileTab('editor');
    setIsReferencesDropdownOpen(false); // Close dropdown when opening a new file
    if (!line) {
      setSelectedEntity(null);
    }

    // Ensure we are in a session compatible with the selected project.
    // If the active session belongs to a different project than our current focus, start a new chat.
    const activeSession = sessions.find(s => s.id === activeSessionId);
    if (activeSessionId && activeSession && project && activeSession.project_id !== project.id) {
      resetChatSession();
    }

    const { isDoc, isWebOrigin, resolvedSourceId } = resolveReferenceTarget(cleanPath, sourceId, connectedSources);

    // ensureLivePanelType statt ensurePanelType: ein eingefrorenes Panel des
    // Zieltyps zeigt diese Auswahl nicht an (D-1), taugt hier also nicht als
    // "ist schon da". Der Rückgabewert meldet die Panel-Obergrenze (D-2).
    let hasPanelForSelection = true;
    if (resolvedSourceId && (isWebOrigin || isDoc)) {
      if (isWebOrigin) {
        const webSourceType = connectedSources.find(source => String(source.id) === String(resolvedSourceId))?.type;
        setSelectedDoc({ id: resolvedSourceId, name: cleanPath, isWebOrigin: true, url: cleanPath, type: webSourceType, startLine: line });
        setSelectedFile(null);
        setSelectedLine(null);
        setActiveRightTab('weborigin');
        hasPanelForSelection = ensureLivePanelType('webview');
      } else {
        setSelectedDoc({ id: resolvedSourceId, name: cleanPath });
        setSelectedFile(null);
        setSelectedLine(null);
        setActiveRightTab('doc');
        hasPanelForSelection = ensureLivePanelType('doc');
      }
    } else {
      setSelectedFile(cleanPath);
      setSelectedDoc(resolvedSourceId ? { id: resolvedSourceId, name: cleanPath } : null);
      setSelectedLine(line);
      setActiveRightTab('code');
      hasPanelForSelection = ensureLivePanelType('code');
    }
    if (!hasPanelForSelection) showToast(t('page.toast.noPanelSpace'), "error");
    // Nur die zuletzt angeforderte Datei setzt ihren Inhalt; ein Projektwechsel entwertet alle.
    const isCurrent = fileContentGate.begin();
    try {
      setIsLoadingFile(true);
      setFileContent("");
      let content = "";
      if (resolvedSourceId) {
        if (isWebOrigin) {
          // Die Webansicht lädt den Eintrag selbst, passend zu ihrem Panel.
          setFileContentFormat("html");
        } else {
          const res = await api.getKnowledgeSourceContent(resolvedSourceId, cleanPath);
          if (!isCurrent()) return;
          content = res.data.content;
          setFileContentFormat(res.data.format || (cleanPath.endsWith(".md") ? "markdown" : "text"));
          showToast(t('page.toast.documentLoaded', { name: cleanPath.split('/').pop() || t('page.fallbackContent') }), "success");
        }
      } else {
        // project.repo_id ist die KnowledgeSource-id der Git-Quelle (siehe
        // serialize_project in backend/api/serializers.py) -- es gibt keinen
        // eigenen "/repositories/.../file-content"-Endpunkt, der Git-Worktree
        // wird über den Knowledge-Source-Content-Endpunkt gelesen (siehe
        // get_knowledge_source_content in backend/api/knowledge_sources.py).
        if (!project?.repo_id) throw new Error('No source selected for file content');
        const res = await api.getKnowledgeSourceContent(project.repo_id, cleanPath);
        if (!isCurrent()) return;
        content = res.data.content;
        setFileContentFormat(res.data.format || (cleanPath.endsWith(".md") ? "markdown" : "text"));
        showToast(t('page.toast.fileLoaded', { name: cleanPath.split('/').pop() || t('page.fallbackContent') }), "success");
      }
      setFileContent(content);

      // Load references
      if (!line || resolvedSourceId) {
        loadFileReferences(path, null, projectOverride);
      }

      if (line) {
        setTimeout(() => {
          if (editorRef.current) {
            editorRef.current.revealLineInCenter(line);
            editorRef.current.setPosition({ lineNumber: line, column: 1 });
            if (editorRef.current.deltaDecorations) {
              const range = {
                startLineNumber: line,
                startColumn: 1,
                endLineNumber: line,
                endColumn: 100
              };
              let decs = editorRef.current.deltaDecorations([], [
                {
                  range: range,
                  options: {
                    isWholeLine: true,
                    className: 'bg-ds-indigo-500/20 border-y border-ds-indigo-500/30'
                  }
                }
              ]);
              setTimeout(() => {
                if (editorRef.current) {
                  editorRef.current.deltaDecorations(decs, []);
                }
              }, 4000);
            }
          }
        }, 150);
      }
    } catch (err) {
      if (isCurrent()) showToast(t('page.toast.fileLoadFailed'), "error", err);
    } finally {
      if (isCurrent()) setIsLoadingFile(false);
    }
  }, [activeSessionId, connectedSources, ensureLivePanelType, fileContentGate, loadFileReferences, resetChatSession, selectedProject, sessions, setActiveMobileTab, setActiveRightTab, setFileContent, setFileContentFormat, setFileNavStack, setIsEditorMaximized, setIsLoadingFile, setIsReferencesDropdownOpen, setSelectedDoc, setSelectedEntity, setSelectedFile, setSelectedLine, showToast, theme, t, editorRef, isEditorNavigatingRef]);
}
