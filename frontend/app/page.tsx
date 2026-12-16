"use client";
import type { PanelSelection } from '@/lib/panelHistory';
import type { CallFlowData } from '@/lib/callFlow';
import type { AgentViewAction, AgentViewActionStatus, ChatSession, CodeEntity, Project, SearchResult, User } from '@/types/domain';
import type { editor as MonacoEditor } from 'monaco-editor';

import { AnimatePresence, motion } from 'framer-motion';
import {
  Check,
  Loader2,
  X
} from 'lucide-react';
import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';

import { FocusIndicator } from "@/components/FocusIndicator";
import { GlobalSearch } from "@/components/GlobalSearch";
import { LoginView } from "@/components/LoginView";
import { LicenseGate } from "@/components/license/LicenseGate";
import { OpenGraphDialog } from "@/components/OpenGraphDialog";
import { PanelContentRenderer } from "@/components/PanelContentRenderer";
import { ProjectEdgeBar } from "@/components/ProjectEdgeBar";
import { PanelRenderer } from "@/components/PanelRenderer";
import { SettingsModal } from "@/components/SettingsModal";
import { Sidebar } from "@/components/Sidebar";
import { Toast, type ToastState } from "@/components/Toast";
import { WorkspaceShell } from "@/components/WorkspaceShell";
import { SettingsProvider } from "@/components/settings/SettingsContext";
import { useAiSettings } from '@/hooks/useAiSettings';
import { useAuthSession } from '@/hooks/useAuthSession';
import { useChatMode } from '@/hooks/useChatMode';
import { useChatUrlSync } from '@/hooks/useChatUrlSync';
import { useFileSelection } from '@/hooks/useFileSelection';
import { useIdeLink } from '@/hooks/useIdeLink';
import { useOpenCallFlow } from '@/hooks/useOpenCallFlow';
import { useSearchResultNavigation } from '@/hooks/useSearchResultNavigation';
import { useSettingsContextValue } from '@/hooks/useSettingsContextValue';
import { applyAgentViewAction, type AgentViewActionOutcome } from '@/lib/agentViewActions';
import { useChatController } from '@/hooks/useChatController';
import { useChatSessions } from '@/hooks/useChatSessions';
import { useDisplaySettings } from '@/hooks/useDisplaySettings';
import { useKnowledgeSources } from '@/hooks/useKnowledgeSources';
import { useOpenFileEntities } from '@/hooks/useOpenFileEntities';
import { usePanelNavigation } from '@/hooks/usePanelNavigation';
import { useProjects } from '@/hooks/useProjects';
import { useWorkspaceLayout } from '@/hooks/useWorkspaceLayout';
import { FeaturesProvider, useFeatures } from '@/lib/FeaturesContext';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { resolveReferenceTarget } from "@/lib/referenceTarget";
import { extractTraceId } from "@/lib/traceId";
import { cn } from "@/lib/utils";
import { usePathname, useRouter, useSearchParams } from 'next/navigation';
import { Suspense } from 'react';
import { api } from './services/api';
import { useRequestGate } from '@/lib/requestGate';
import { useProjectTransition } from '@/hooks/useProjectTransition';
import { useAskGapQuestion } from '@/hooks/useAskGapQuestion';

const MemoSettingsModal = React.memo(SettingsModal);
const MemoGlobalSearch = React.memo(GlobalSearch);
const MemoSidebar = React.memo(Sidebar);



// --- Main App Component ---

function AppContent() {
  const { t } = useLanguage();
  const features = useFeatures();

  const { isLoggedIn, isLoginInitialized, currentUser, handleLogout, handleAuthenticated } = useAuthSession();

  const [toast, setToast] = useState<ToastState | null>(null);

  // --- Settings & Design (Workspace Split) ---
  const [isSettingsOpen, setIsSettingsOpen] = useState(false);
  const [isOpenGraphDialogOpen, setIsOpenGraphDialogOpen] = useState(false);
  const { chatMode, changeChatMode } = useChatMode();
  const isEditorNavigatingRef = useRef(false);
  const aiSettings = useAiSettings({ isLoggedIn, t });
  const displaySettings = useDisplaySettings();
  const {
    activeLlmModel,
    setActiveLlmModel,
    activeEmbeddingModel,
    setActiveEmbeddingModel,
    availableModels,
    temperature,
    setTemperature,
    systemPrompt,
    setSystemPrompt,
    llmProfiles,
    setLlmProfiles,
    activeProfileId,
    setActiveProfileId,
    embeddingProfiles,
    setEmbeddingProfiles,
    activeEmbeddingProfileId,
    setActiveEmbeddingProfileId,
    embeddingDimension,
    setEmbeddingDimension,
    embeddingContextLength,
    setEmbeddingContextLength,
    llmContextLength,
    setLlmContextLength,
  } = aiSettings;
  const {
    theme,
    setTheme,
    editorFontSize,
    setEditorFontSize,
    editorMinimap,
    setEditorMinimap,
    editorFontFamily,
    setEditorFontFamily,
  } = displaySettings;


  const chatEndRef = useRef<HTMLDivElement>(null);
  const ignoreUrlSyncRef = useRef(false);
  // handleSessionSelect is defined much further down (closes over a lot of
  // component state) but is needed by the URL-sync effect above its own
  // declaration — kept fresh via ref/effect rather than moved, same "latest
  // ref" pattern as projectsRef/selectedProjectRef below.
  const handleSessionSelectRef = useRef<(session: ChatSession) => void>(() => {});
  // O-073: `cause` ist der abgefangene Fehler eines Serveraufrufs. Steht er zur
  // Verfuegung, zeigt der Toast dessen Trace-ID mit an -- damit hat der Nutzer
  // eine ID, die er bei einer Rueckfrage nennen kann, und der Support findet
  // dieselbe ID in jeder Logzeile des Requests wieder. Ohne `cause` bleibt der
  // Toast wie bisher; eine "letzte bekannte" ID waere geraten und wuerde im
  // Zweifel auf einen ganz anderen Request zeigen.
  const showToast = useCallback((message: string, type = 'success', cause?: unknown) => {
    setToast({ message, type, traceId: cause === undefined ? null : extractTraceId(cause) });
    setTimeout(() => setToast(null), 6000);
  }, []);

  const projectState = useProjects({ isLoggedIn, isSettingsOpen, t, showToast });
  const sourceState = useKnowledgeSources({
    isLoggedIn,
    selectedProject: projectState.selectedProject,
    t,
    showToast,
  });
  const chatState = useChatSessions({ isLoggedIn, contextProjectId: projectState.selectedProject?.id ?? null, t, showToast });
  const linkManagerEnabled = features.views.linkManager && currentUser?.is_admin === true;
  const analyticsEnabled = currentUser?.can_view_analytics === true;
  const workspaceState = useWorkspaceLayout({
    activeSessionId: chatState.activeSessionId,
    selectedProject: projectState.selectedProject,
    selectedSource: sourceState.selectedSource,
    t,
    setSessions: chatState.setSessions,
    linkManagerEnabled,
  });
  const [panelReferenceUi, setPanelReferenceUi] = useState<Record<string, { open: boolean; tab: 'code' | 'docs' }>>({});

  const {
    projects, setProjects, selectedProject, setSelectedProject, files, setFiles,
    branch, setBranch, projectEntities: fullEntityList, setProjectEntities, entityListTooLarge, projectStats,
    setProjectStats, backendStatus, selectProject,
  } = projectState;
  const {
    selectedSource, setSelectedSource, selectedSourceRepoId, setSelectedSourceRepoId,
    fileReferences, setFileReferences, isLoadingReferences, isReferencesDropdownOpen,
    setIsReferencesDropdownOpen, referencesTab, setReferencesTab, activeSourceType,
    setActiveSourceType, connectedSources, setConnectedSources, pinnedSourceIds,
    setPinnedSourceIds, togglePinSource, loadFileReferences,
  } = sourceState;
  const {
    chatMessages, setChatMessages, currentMessage, setCurrentMessage, isLoading,
    setIsLoading, sessions, setSessions, isSessionsLoaded, hasMoreSessions, isLoadingMoreSessions, loadMoreSessions, activeSessionId,
    setActiveSessionId, handleFeedback, addAssistantHint,
  } = chatState;
  const {
    isSidebarOpen, setIsSidebarOpen, isMobile, activeMobileTab, setActiveMobileTab,
    selectedFile, setSelectedFile, selectedDoc, setSelectedDoc, selectedLine,
    setSelectedLine, activeRightTab, setActiveRightTab, fileContent, setFileContent,
    fileContentFormat, setFileContentFormat, isLoadingFile, setIsLoadingFile,
    isEditorMaximized, setIsEditorMaximized, workspaceSplit, setWorkspaceSplit,
    splitPercent, gridColumnPercent, gridRowPercent, threeColLeftPercent, threeColRightPercent, setSplitPercent, isDragging, panelConfigs, panelIds, setPanelConfigs,
    layoutMode, fileNavStack, setFileNavStack, selectedEntity, setSelectedEntity,
    pinnedCode, setPinnedCode, panelFrozen, setPanelFrozen,
    panelSelections,
    setPanelSelections, panelHistory, setPanelHistory, splitContainerRef,
    activePanelIndex, setActivePanelIndex, isRestoringSnapshotRef, isPanelHistoryNavRef, togglePanelFreeze,
    closePanel, addPanel, ensurePanelType, ensureLivePanelType,
    cellCls, handlePanelEntitySelect: updatePanelEntitySelection, goBackPanel, goForwardPanel,
    handleDividerMouseDown, handleGridResizePointerDown, handleThreeColLeftDividerPointerDown,
    handleThreeColRightDividerPointerDown, restoreWorkspaceSnapshot, buildWorkspaceSnapshot,
  } = workspaceState;
  const openFiles = useMemo(() => {
    const paths = panelSelections.map((selection) => selection.selectedFile);
    return [...paths, selectedFile].filter((path): path is string => Boolean(path));
  }, [panelSelections, selectedFile]);
  const openFileEntities = useOpenFileEntities(selectedProject?.id ?? null, entityListTooLarge, openFiles);
  const projectEntities = entityListTooLarge ? openFileEntities : fullEntityList;

  const fileContentGate = useRequestGate();
  // Der Chat-Controller entsteht erst weiter unten; ein neuer Chat muss seinen laufenden Stream
  // trotzdem beenden können (gleiches „latest ref“-Muster wie handleSessionSelectRef).
  const invalidateChatRef = useRef<() => void>(() => {});

  const router = useRouter();
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const chatUuidParam = searchParams.get('chat');

  // Source state and loading live in useKnowledgeSources.

  const editorRef = useRef<MonacoEditor.IStandaloneCodeEditor | null>(null);

  // Mobile-tab synchronization lives in useWorkspaceLayout.

  useChatUrlSync({
    chatUuidParam,
    sessions,
    setSessions,
    activeSessionId,
    isSessionsLoaded,
    ignoreUrlSyncRef,
    handleSessionSelectRef,
    pathname,
    router,
    t,
    showToast,
  });

  // Resets just the chat/session identity — used internally whenever the app
  // auto-starts a fresh conversation as a side effect of something else (switching
  // project/file mid-chat, removing the active session, opening the graph view),
  // where the caller deliberately keeps its own view/panel state around afterward.
  const resetChatSession = useCallback(() => {
    invalidateChatRef.current();
    ignoreUrlSyncRef.current = true;
    setChatMessages([]);
    setSelectedFile(null);
    setIsEditorMaximized(false);
    setActiveSessionId(null);

    // Clear URL chat parameter
    router.push(pathname);

    showToast(t('page.toast.newChatStarted'), "success");
  }, [pathname, router, showToast, t, setActiveSessionId, setChatMessages, setIsEditorMaximized, setSelectedFile]);

  // "+ Neuer Chat": resets the conversation/views to a clean slate, but
  // deliberately keeps the current project focus (selectedProject/files/
  // projectEntities) — the button starts a fresh chat *within* the current
  // project, it does not back out to "no project selected". Every other
  // open view/panel, file focus, and modal closes, not just the message
  // list (they otherwise stay open and keep adapting to whatever file was
  // previously focused).
  const startNewChat = useCallback(() => {
    resetChatSession();
    setSelectedSource(null);
    setSelectedDoc(null);
    setSelectedEntity(null);
    setSelectedLine(null);
    setActiveRightTab('code');
    setFileContent("");
    setFileContentFormat("text");
    setCurrentMessage("");
    setPinnedCode(null);
    setFileNavStack([]);
    setPanelConfigs(['chat']);
    setPanelSelections([{ selectedFile: null, selectedDoc: null, selectedEntity: null, selectedLine: null }]);
    setPanelHistory([{ past: [], future: [] }]);
    setPanelFrozen([false]);
    setSplitPercent(45);
    setWorkspaceSplit("45/55");
    setIsSettingsOpen(false);
  }, [resetChatSession, setActiveRightTab, setCurrentMessage, setFileContent, setFileContentFormat, setFileNavStack, setIsSettingsOpen, setPanelConfigs, setPanelFrozen, setPanelHistory, setPanelSelections, setPinnedCode, setSelectedDoc, setSelectedEntity, setSelectedLine, setSelectedSource, setSplitPercent, setWorkspaceSplit]);

  const changeProject = useProjectTransition({
    selectedProject,
    sessions,
    activeSessionId,
    selectProject,
    startNewChat,
    resetChatSession,
    clearSelection: workspaceState.clearSelection,
    clearFileReferences: sourceState.clearFileReferences,
    invalidateFileContent: fileContentGate.invalidate,
    onGeneralContext: () => showToast(t('page.toast.projectSelectedGeneral') || "Allgemeiner Kontext ausgewählt", "success"),
    onStillAnalyzing: (project) => showToast(t('page.toast.projectStillAnalyzing', { name: project.name }), 'warning'),
  });
  type ProjectChoice = Parameters<typeof changeProject>[0];
  // Suche, Graph-Fokus: neuer Chat nur, wenn die aktive Sitzung zu einem anderen Projekt gehört.
  const handleProjectSelect = useCallback((project: ProjectChoice) => changeProject(project, { chat: 'reset-if-foreign' }), [changeProject]);
  // Kopfzeile, Seitenleiste: die Ansichten gehören zum alten Projekt; im neuen beginnt ein neuer Chat.
  const handleProjectSwitch = useCallback((project: ProjectChoice) => changeProject(project, { chat: 'new' }), [changeProject]);
  // Eine geladene Sitzung bringt ihr Projekt mit; ihr Chat bleibt.
  const selectSessionProject = useCallback((project: ProjectChoice) => changeProject(project, { chat: 'keep' }), [changeProject]);

  useIdeLink({
    searchParams,
    isLoggedIn,
    projects,
    showToast,
    selectProject,
    setSelectedFile,
    setSelectedLine,
    setSelectedEntity,
    setPanelConfigs,
    setPanelSelections,
    setActiveRightTab,
    setActiveMobileTab,
  });

  const agentViewActionHandlerRef = useRef<(
    action: AgentViewAction,
    flow?: CallFlowData,
  ) => AgentViewActionOutcome>((_action, _flow) => 'rejected');
  useLayoutEffect(() => {
    agentViewActionHandlerRef.current = (action, flow) =>
      applyAgentViewAction(action, flow, { selectedProject, panelConfigs, panelFrozen, setPanelSelections, addPanel });
  }, [addPanel, panelConfigs, panelFrozen, selectedProject, setPanelSelections]);
  const handleOpenAgentViewAction = useCallback((action: AgentViewAction, flow?: CallFlowData) => {
    const outcome = agentViewActionHandlerRef.current(action, flow);
    if (outcome === 'opened' || outcome === 'updated') {
      setActiveMobileTab(action.view === 'callgraph' || action.view === 'graph' ? 'graph' : 'editor');
    }
    return outcome;
  }, [setActiveMobileTab]);

  const {
    handleShareChat,
    handleSaveSessionWithoutChat,
    handleUpdateSessionSnapshot,
    handleSendChat,
    handleRetryMessage,
    handleSessionSelect,
    handleRemoveSession,
    recordAgentViewActionOutcome,
    invalidateChat,
    chatControls,
  } = useChatController({
    t,
    showToast,
    ignoreUrlSyncRef,
    activeSessionId,
    setActiveSessionId,
    chatMessages,
    setChatMessages,
    currentMessage,
    setCurrentMessage,
    isLoading,
    setIsLoading,
    setSessions,
    selectedProject,
    selectedSource,
    setSelectedSource,
    pinnedCode,
    branch,
    temperature,
    systemPrompt,
    chatMode,
    activeProfileId,
    activeEmbeddingModel,
    llmProfiles,
    projects,
    connectedSources,
    handleProjectSelect: selectSessionProject,
    restoreWorkspaceSnapshot,
    resetChatSession,
    buildWorkspaceSnapshot,
  });

  useEffect(() => {
    handleSessionSelectRef.current = handleSessionSelect;
    invalidateChatRef.current = invalidateChat;
  }, [handleSessionSelect, invalidateChat]);

  // File-reference loading lives in useKnowledgeSources.

  const handleFileSelect = useFileSelection({
    t,
    showToast,
    theme,
    selectedProject,
    sessions,
    activeSessionId,
    connectedSources,
    resetChatSession,
    fileContentGate,
    editorRef,
    isEditorNavigatingRef,
    loadFileReferences,
    setIsReferencesDropdownOpen,
    ensureLivePanelType,
    setActiveMobileTab,
    setActiveRightTab,
    setFileContent,
    setFileContentFormat,
    setFileNavStack,
    setIsEditorMaximized,
    setIsLoadingFile,
    setSelectedDoc,
    setSelectedEntity,
    setSelectedFile,
    setSelectedLine,
  });

  const {
    pinFileFocus,
    pinEntityFocus,
    handlePanelEntitySelect,
    handlePanelEntitySelectAndOpen,
    handlePanelFileSelect,
    handleDocFocusRequest,
    handleGutterClick,
    handleGutterAskEntity,
    handleEntitySelect,
    handleNavigateBack,
  } = usePanelNavigation({
    t,
    showToast,
    selectedProject,
    selectedSource,
    connectedSources,
    projectEntities,
    panelConfigs,
    panelFrozen,
    panelSelections,
    fileNavStack,
    setPinnedCode,
    setPanelSelections,
    setPanelHistory,
    setActiveMobileTab,
    setSelectedDoc,
    setSelectedFile,
    setSelectedEntity,
    setSelectedLine,
    setFileNavStack,
    setIsEditorMaximized,
    isPanelHistoryNavRef,
    isEditorNavigatingRef,
    addPanel,
    ensurePanelType,
    ensureLivePanelType,
    updatePanelEntitySelection,
    handleFileSelect,
    loadFileReferences,
  });

  const { handleSearchResultSelect, handleSearchResultFocusInGraph } = useSearchResultNavigation({
    t,
    showToast,
    projects,
    selectedProject,
    handleProjectSelect,
    handleEntitySelect,
    handleFileSelect,
    pinFileFocus,
    setSelectedSource,
    panelConfigs,
    setPanelSelections,
    updatePanelEntitySelection,
  });

  const openGraphView = useCallback(() => {
    setActiveRightTab('graph');
    setActiveMobileTab('graph');

    // PS-24: live wie über „Ansicht“, damit der Graph dem Fokus der anderen Ansichten folgt;
    // ein vorhandener Graph behält seinen Zustand.
    if (!ensurePanelType('graph')) showToast(t('page.toast.noPanelSpace'), 'error');
  }, [ensurePanelType, setActiveMobileTab, setActiveRightTab, showToast, t]);

  const handleOpenGraphView = useCallback(() => {
    if (activeSessionId !== null || chatMessages.length > 0 || (panelConfigs.includes('chat') && panelConfigs.length > 1)) {
      setIsOpenGraphDialogOpen(true);
      return;
    }
    openGraphView();
  }, [activeSessionId, chatMessages.length, panelConfigs, openGraphView]);

  const handleCloseSettings = useCallback(() => setIsSettingsOpen(false), []);
  const handleSidebarFileSelect = useCallback((path: string, line?: number, sourceId?: string) => {
    pinFileFocus(path, line ?? null, sourceId ?? null);
    return handleFileSelect(path, line, sourceId);
  }, [handleFileSelect, pinFileFocus]);

  const settingsContextValue = useSettingsContextValue(aiSettings, displaySettings, {
    projects,
    setProjects,
    selectedProject,
    setSelectedProject,
    setFiles,
    showToast,
    backendStatus,
    workspaceSplit,
    setWorkspaceSplit,
    connectedSources,
    setConnectedSources,
    projectStats,
    pinnedSourceIds,
    togglePinSource,
    currentUser,
  });

  // Divider interaction lives in useWorkspaceLayout.

  const handleOpenCallFlow = useOpenCallFlow({ t, showToast, panelConfigs, panelFrozen, setPanelSelections, addPanel, setActiveMobileTab });
  const openChat = useCallback(() => { if (!ensurePanelType('chat')) showToast(t('page.toast.noPanelSpace'), 'error'); setActiveMobileTab('chat'); }, [ensurePanelType, setActiveMobileTab, showToast, t]);
  const askGapQuestion = useAskGapQuestion({ projects, selectedProject, chatMessages, isLoading, changeProject, resetChatSession, setChatMode: changeChatMode, handleSendChat, openChat });

  const renderPanelContent = (index: number, contentType: string, selection: PanelSelection) => {
    const panelId = panelIds[index] ?? `panel-${index}`;
    const referenceUi = panelReferenceUi[panelId] ?? { open: false, tab: 'code' as const };
    return (
    <PanelContentRenderer
      index={index}
      contentType={contentType}
      selection={selection}
      theme={theme}
      isSidebarOpen={isSidebarOpen}
      selectedProject={selectedProject}
      handleProjectSelect={handleProjectSwitch}
      pinnedCode={pinnedCode}
      setPinnedCode={setPinnedCode}
      chatMessages={chatMessages}
      currentMessage={currentMessage}
      setCurrentMessage={setCurrentMessage}
      isLoading={isLoading}
      handleSendChat={handleSendChat}
      chatMode={chatMode}
      setChatMode={changeChatMode}
      handleRetryMessage={handleRetryMessage}
      chatControls={chatControls}
      handleFeedback={handleFeedback}
      addAssistantHint={addAssistantHint}
      handlePanelFileSelect={handlePanelFileSelect}
      activeProfileId={activeProfileId}
      setActiveProfileId={setActiveProfileId}
      llmProfiles={llmProfiles}
      showToast={showToast}
      selectedSource={selectedSource}
      setSelectedSource={setSelectedSource}
      connectedSources={connectedSources}
      activeLlmModel={activeLlmModel}
      activeEmbeddingModel={activeEmbeddingModel}
      editorFontSize={editorFontSize}
      editorFontFamily={editorFontFamily}
      editorMinimap={editorMinimap}
      isReferencesDropdownOpen={referenceUi.open}
      setIsReferencesDropdownOpen={(open) => setPanelReferenceUi(previous => ({
        ...previous,
        [panelId]: { ...(previous[panelId] ?? { open: false, tab: 'code' }), open },
      }))}
      referencesTab={referenceUi.tab}
      setReferencesTab={(tab) => setPanelReferenceUi(previous => ({
        ...previous,
        [panelId]: { ...(previous[panelId] ?? { open: false, tab: 'code' }), tab },
      }))}
      handlePanelEntitySelect={handlePanelEntitySelect}
      handlePanelEntitySelectAndOpen={handlePanelEntitySelectAndOpen}
      handleGutterClick={handleGutterClick}
      handleGutterAskEntity={handleGutterAskEntity}
      projectEntities={projectEntities}
      entityListPartial={entityListTooLarge}
      fileNavStack={fileNavStack}
      handleNavigateBack={handleNavigateBack}
      handleDocFocusRequest={handleDocFocusRequest}
      layoutMode={layoutMode}
      chatEndRef={chatEndRef}
      currentUser={currentUser}
      onOpenCallFlow={handleOpenCallFlow}
      onAskGapQuestion={askGapQuestion}
      onApplyAgentViewAction={handleOpenAgentViewAction}
      onAgentViewActionOutcome={recordAgentViewActionOutcome}
    />
    );
  };

  const handlePanelContentTypeChange = (index: number, newType: string) => {
    if ((newType === 'linkmanager' && !linkManagerEnabled) || (newType === 'analytics' && !analyticsEnabled)) return;
    setPanelConfigs((previous) => {
      const next = [...previous];
      next[index] = newType;
      return next;
    });
    setPanelHistory((previous) => {
      const next = [...previous];
      next[index] = { past: [], future: [] };
      return next;
    });
  };

  const viewFocus = useCallback(() => {
    if (selectedEntity) void handleFileSelect(selectedEntity.file_path, selectedEntity.start_line, selectedEntity.source_id);
    else if (selectedDoc) handleDocFocusRequest(selectedDoc.name, selectedDoc.id, selectedDoc);
    else if (selectedFile) void handleFileSelect(selectedFile, selectedLine, selectedSource?.id);
  }, [handleDocFocusRequest, handleFileSelect, selectedDoc, selectedEntity, selectedFile, selectedLine, selectedSource?.id]);

  const focusIndicator = useMemo(() => (
    <FocusIndicator
      selection={{ selectedEntity, selectedDoc, selectedFile }}
      theme={theme}
      onView={viewFocus}
      onClear={workspaceState.clearFocus}
    />
  ), [selectedDoc, selectedEntity, selectedFile, theme, viewFocus, workspaceState.clearFocus]);

  const renderPanel = (index: number) => {
    const contentType = panelConfigs[index] || 'chat';
    const selection = panelSelections[index] || { selectedFile: null, selectedDoc: null, selectedEntity: null, selectedLine: null };
    return (
      <PanelRenderer
        index={index}
        contentType={contentType}
        selection={selection}
        theme={theme}
        t={t}
        selectedProject={selectedProject}
        panelFrozen={Boolean(panelFrozen[index])}
        panelCount={panelConfigs.length}
        panelHistory={panelHistory[index]}
        linkManagerEnabled={linkManagerEnabled}
        analyticsEnabled={analyticsEnabled}
        onContentTypeChange={handlePanelContentTypeChange}
        onMouseEnter={setActivePanelIndex}
        onHistoryBack={goBackPanel}
        onHistoryForward={goForwardPanel}
        onToggleFreeze={togglePanelFreeze}
        onClose={closePanel}
        content={renderPanelContent(index, contentType, selection)}
      />
    );
  };

  if (!isLoginInitialized) {
    return (
      <div className="h-screen w-screen flex items-center justify-center bg-ds-zinc-950 text-ds-zinc-500 text-xs gap-2">
        <Loader2 className="w-4 h-4 animate-spin text-ds-indigo-500" />
        {t('page.loading')}
      </div>
    );
  }

  if (!isLoggedIn) {
    return (
      <LoginView
        theme={theme}
        onAuthenticated={handleAuthenticated}
      />
    );
  }

  return (
    <LicenseGate currentUser={currentUser} theme={theme} onLogout={handleLogout}>
    <div className={cn(
      "h-screen w-screen flex flex-col overflow-hidden font-sans relative transition-colors duration-150 codena-canvas",
      theme === 'dark' ? "bg-ds-zinc-950 text-ds-zinc-100" : "bg-ds-zinc-50 text-ds-zinc-900"
    )}>

      {/* Randmarke links neben der Sidebar: Markenverlauf, bzw. die Farbe des gewählten Projekts. */}
      <ProjectEdgeBar color={selectedProject?.color} />

      {/* Custom Toast Notifications */}
      <AnimatePresence>
        {toast && <Toast toast={toast} theme={theme} />}
      </AnimatePresence>

      {/* Advanced Settings Modal Dialog */}
      <OpenGraphDialog
        isOpen={isOpenGraphDialogOpen}
        theme={theme}
        onClose={() => setIsOpenGraphDialogOpen(false)}
        onNewSession={() => {
          setIsOpenGraphDialogOpen(false);
          resetChatSession();
          openGraphView();
        }}
        onStayInSession={() => {
          setIsOpenGraphDialogOpen(false);
          openGraphView();
        }}
      />
      <SettingsProvider
        value={settingsContextValue}
      >
        <MemoSettingsModal
          isOpen={isSettingsOpen}
          onClose={handleCloseSettings}
        />
      </SettingsProvider>

      {/* Header bar: search (feature-gated), sidebar toggle, and the app-level
          actions (graph, theme, settings) — always mounted so those actions
          stay reachable even if the search feature is disabled. Link Manager
          is no longer a dedicated header action — it's opened like any other
          panel type via the "+" add-view menu or a panel's type selector. */}
      <MemoGlobalSearch
        theme={theme}
        setTheme={setTheme}
        projects={projects}
        connectedSources={connectedSources}
        onSelectResult={handleSearchResultSelect}
        onFocusInGraph={handleSearchResultFocusInGraph}
        isSidebarOpen={isSidebarOpen}
        setIsSidebarOpen={setIsSidebarOpen}
        setIsSettingsOpen={setIsSettingsOpen}
        onOpenGraphView={handleOpenGraphView}
        panelConfigs={panelConfigs}
        onAddPanel={addPanel}
        selectedProject={selectedProject}
        onProjectSelect={handleProjectSwitch}
        onShareChat={handleShareChat}
        canSaveSessionWithoutChat={chatMessages.length === 0 && panelConfigs.length >= 2}
        hasActiveSessionWithoutChat={chatMessages.length === 0 && activeSessionId !== null}
        onSaveSessionWithoutChat={handleSaveSessionWithoutChat}
        onUpdateSessionSnapshot={handleUpdateSessionSnapshot}
        currentUser={currentUser}
        focusIndicator={focusIndicator}
      />

      <div className="flex-1 flex overflow-hidden min-h-0">

      {/* LEFT SIDEBAR PANEL MOBILE OVERLAY */}
      {isSidebarOpen && (
        <div
          className="fixed inset-0 bg-ds-black/60 z-40 md:hidden animate-in fade-in duration-200"
          onClick={() => setIsSidebarOpen(false)}
        />
      )}

      {/* LEFT SIDEBAR PANEL */}
      <MemoSidebar
        theme={theme}
        isSidebarOpen={isSidebarOpen}
        setIsSidebarOpen={setIsSidebarOpen}
        backendStatus={backendStatus}
        startNewChat={startNewChat}
        sessions={sessions}
        hasMoreSessions={hasMoreSessions}
        isLoadingMoreSessions={isLoadingMoreSessions}
        onLoadMoreSessions={loadMoreSessions}
        activeSessionId={activeSessionId}
        handleSessionSelect={handleSessionSelect}
        handleRemoveSession={handleRemoveSession}
        selectedProject={selectedProject}
        selectedFile={selectedFile}
        selectedDoc={selectedDoc}
        handleFileSelect={handleSidebarFileSelect}
        handleLogout={handleLogout}
        connectedSources={connectedSources}
        pinnedSourceIds={pinnedSourceIds}
        currentUser={currentUser}
      />

      {/* MAIN CONTENT AREA */}
      <main className="flex-1 flex flex-col relative min-w-0 z-10">

        <WorkspaceShell
          theme={theme}
          accentColor={selectedProject?.color}
          t={t}
          isMobile={isMobile}
          selectedFile={selectedFile}
          selectedDoc={selectedDoc}
          activeRightTab={activeRightTab}
          setActiveRightTab={setActiveRightTab}
          activeMobileTab={activeMobileTab}
          setActiveMobileTab={setActiveMobileTab}
          panelConfigs={panelConfigs}
          panelIds={panelIds}
          layoutMode={layoutMode}
          splitPercent={splitPercent}
          gridColumnPercent={gridColumnPercent}
          gridRowPercent={gridRowPercent}
          threeColLeftPercent={threeColLeftPercent}
          threeColRightPercent={threeColRightPercent}
          isDragging={isDragging}
          splitContainerRef={splitContainerRef}
          handleDividerMouseDown={handleDividerMouseDown}
          handleGridResizePointerDown={handleGridResizePointerDown}
          handleThreeColLeftDividerPointerDown={handleThreeColLeftDividerPointerDown}
          handleThreeColRightDividerPointerDown={handleThreeColRightDividerPointerDown}
          cellCls={cellCls}
          renderPanel={renderPanel}
        />
      </main>
      </div>
    </div>
    </LicenseGate>
  );
}

export default function App() {
  return (
    <FeaturesProvider>
      <Suspense fallback={null}>
        <AppContent />
      </Suspense>
    </FeaturesProvider>
  );
}
