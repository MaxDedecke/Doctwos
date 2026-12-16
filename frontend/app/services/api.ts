import type { ChatFeedbackDiagnosticSettings, ChatFeedbackReview, ChatSession, SavedQuery, TopicTreeEntry, CodeEntity, EntityNeighbor, FileReference, NeighborGroupPage, ProjectReferencesPage, KnowledgeSource, McpAuditPage, OidcConnectionTestResult, OidcMappingSimulationResult, Project, ProjectStats, SearchResult, FeedbackReason, StoredChatMessage, StoredChatMessagePage, SystemConfigResponse, Team, User, WorkspaceSnapshot } from '@/types/domain';
import axios from 'axios';
import type { InsightPage, InsightDetail, InsightAssignees, InsightInboxData, InsightAssignment, Evidence } from '@/lib/insights';
import type { UsageReference } from '@/lib/usageAnchors';
import type { AnalysisStatusInfo } from '@/lib/analysisStatus';
import type { SourceTreePage } from '@/lib/lazySourceTree';
import type { SourceScanSummaryData } from '@/components/sidebar/SourceScanSummary';
import type { BuildProfileView, PreflightReport, StoredBuildProfile } from '@/lib/buildProfileForm';
import { rememberTraceIdFromHeaders } from '@/lib/traceId';
import type { ProjectPulse } from '@/lib/chatStarters';
import type { Branding } from '@/lib/brandingTheme';
import type { DropDirection, DropKind, DropResult } from '@/lib/dropView';
import type { AnalyticsQuery, AnalyticsSummary, AnswerAnalyticsSettings, AnswerGapItem, AnswerGapPage, AnswerThemePage, GapStatus } from '@/lib/answerAnalytics';
import type { WebDocumentData } from '@/lib/webDocumentHtml';
import type { WebLocator } from '@/lib/webDocumentLocate';
import { LICENSE_LOCKED_CODE, LICENSE_LOCKED_EVENT, type LicenseDetails, type LicenseStatus } from '@/lib/license';

export type BrandingSettings = Pick<Branding, 'customer_name' | 'accent_color' | 'mark_color_start' | 'mark_color_end' | 'login_notice' | 'imprint_url' | 'privacy_url' | 'support_url'>;

declare global {
    interface Window {
        __CODENA_API_URL__?: string;
    }
}

// Gesetzt von app/layout.tsx zur Request-Zeit (server-seitig, aus dem
// Container-ENV gelesen) — nicht NEXT_PUBLIC_*, das waere build-time
// in den JS-Bundle eingebacken und wuerde pro Kunde ein eigenes Image
// erfordern.
export const API_URL = (typeof window !== 'undefined' && window.__CODENA_API_URL__) || 'http://localhost:8000';

/**
 * Uses the same expired-session handling as Axios for endpoints that need a
 * native Response (SSE streams and binary downloads).
 */
async function fetchWithSessionHandling(input: RequestInfo | URL, init: RequestInit = {}) {
    const response = await fetch(input, { credentials: 'include', ...init });
    // O-073: auch dieser Weg (SSE, Downloads) traegt die Trace-ID bei.
    rememberTraceIdFromHeaders(response.headers);
    if (response.status === 401 && typeof window !== 'undefined') {
        window.dispatchEvent(new CustomEvent('codena:unauthorized'));
    }
    if (response.status === 403 && typeof window !== 'undefined') {
        response.clone().json().then((body) => {
            if (body?.code === LICENSE_LOCKED_CODE) {
                window.dispatchEvent(new CustomEvent(LICENSE_LOCKED_EVENT, { detail: body.license }));
            }
        }).catch(() => undefined);
    }
    return response;
}

// Die Session läuft über eine httpOnly-Cookie (siehe backend/core/auth_dependency.py),
// axios sendet Cookies bei cross-origin Requests nicht automatisch mit.
axios.defaults.withCredentials = true;

// Läuft die Session ab (14-Tage-Cookie) oder wird sie ungültig (Backend-Neustart
// mit rotiertem SESSION_SECRET_KEY), liefert das Backend 401. Ohne globales
// Handling würde danach jeder Request nur still fehlschlagen (console.error) und
// die UI bliebe eingeloggt, aber leer. Statt hier hart neu zu laden (Loop-Gefahr,
// da der initiale /auth/me-Check selbst 401 liefert, wenn niemand angemeldet ist),
// feuern wir ein Event; page.tsx schaltet daraufhin zurück auf die LoginView.
// Die Rejection wird weiterhin durchgereicht, damit vorhandene .catch-Handler laufen.
axios.interceptors.response.use(
    (response) => {
        // O-073: letzte gesehene Trace-ID mitfuehren -- der Crash-Reporter in
        // app/error.tsx hat kein Fehlerobjekt, aus dem er eine lesen koennte.
        rememberTraceIdFromHeaders(response.headers);
        return response;
    },
    (error) => {
        rememberTraceIdFromHeaders(error?.response?.headers);
        if (error?.response?.status === 401 && typeof window !== 'undefined') {
            window.dispatchEvent(new CustomEvent('codena:unauthorized'));
        }
        if (error?.response?.status === 403 && error.response.data?.code === LICENSE_LOCKED_CODE && typeof window !== 'undefined') {
            window.dispatchEvent(new CustomEvent(LICENSE_LOCKED_EVENT, { detail: error.response.data.license }));
        }
        return Promise.reject(error);
    }
);

export const api = {
    fetch: fetchWithSessionHandling,
    getCITokens: (projectId: number) =>
        axios.get<{ can_manage: boolean; sources: Array<{ id: number; name: string; branch: string | null }>; tokens: Array<{ id: number; name: string; source_id: number; prefix: string; expires_at: string; revoked_at: string | null }> }>(`${API_URL}/projects/${projectId}/ci-tokens`),
    createCIToken: (projectId: number, data: { source_id: number; name: string }) =>
        axios.post<{ token: string }>(`${API_URL}/projects/${projectId}/ci-tokens`, data),
    revokeCIToken: (projectId: number, tokenId: number) =>
        axios.delete(`${API_URL}/projects/${projectId}/ci-tokens/${tokenId}`),
    getMe: () => axios.get<User>(`${API_URL}/auth/me`),
    getLicenseStatus: () => axios.get<LicenseStatus>(`${API_URL}/license/status`),
    getLicense: () => axios.get<LicenseDetails>(`${API_URL}/license`),
    putLicense: (license: string) => axios.put<LicenseDetails>(`${API_URL}/license`, { license }),
    /** Werte eines Chat-Filters der Quelle (z. B. Bearbeiter), häufigste zuerst. */
    getSourceFilterValues: (sourceId: number | string, name: string, q = '') =>
        axios.get<{ name: string; values: Array<{ value: string; count: number | null }> }>(`${API_URL}/knowledge-sources/${sourceId}/filter-values/${encodeURIComponent(name)}`, { params: q ? { q } : {} }),
    getMcpTokens: () => axios.get<Array<{ id: number; name: string; prefix: string; created_at: string; expires_at: string; revoked_at: string | null }>>(`${API_URL}/mcp-tokens`),
    createMcpToken: (name: string, expires_in_days: number) => axios.post<{ id: number; name: string; prefix: string; created_at: string; expires_at: string; revoked_at: null; token: string }>(`${API_URL}/mcp-tokens`, { name, expires_in_days }),
    revokeMcpToken: (id: number) => axios.delete(`${API_URL}/mcp-tokens/${id}`),
    login: (username: string, password: string) => axios.post<{ must_change_password: boolean }>(`${API_URL}/auth/login`, { username, password }),
    logout: () => axios.post(`${API_URL}/auth/logout`),
    changePassword: (old_password: string, new_password: string) =>
        axios.post(`${API_URL}/auth/change-password`, { old_password, new_password }),
    getProjects: () => axios.get<Project[]>(`${API_URL}/projects`),
    getProject: (id: number) => axios.get<Project>(`${API_URL}/projects/${id}`),
    createProject: (data: { name: string; description?: string; team_id?: number; color?: string }) => axios.post<Project>(`${API_URL}/projects`, data),
    updateProject: (id: number, data: { name?: string; description?: string; color?: string; is_archived?: boolean; expose_code_analysis_globally?: boolean }) => axios.patch<Project>(`${API_URL}/projects/${id}`, data),
    deleteProject: (id: number) => axios.delete(`${API_URL}/projects/${id}`),
    createInsight: (projectId: number, data: { title: string; content: string; origin_kind: 'chat' | 'code' | 'process'; evidence: Array<Record<string, unknown>> }) =>
        axios.post(`${API_URL}/projects/${projectId}/insights`, data),
    getInsightWorklist: (projectId: number, params: { q?: string; status?: string; mine?: boolean; unassigned?: boolean; reviewer?: boolean; needs_review?: boolean; offset?: number; limit?: number }) =>
        axios.get<InsightPage>(`${API_URL}/projects/${projectId}/insight-worklist`, { params }),
    getInsight: (projectId: number, id: number) =>
        axios.get<InsightDetail>(`${API_URL}/projects/${projectId}/insights/${id}`),
    getInsightAssignees: (projectId: number) =>
        axios.get<InsightAssignees>(`${API_URL}/projects/${projectId}/insight-assignees`),
    assignInsight: (projectId: number, id: number, data: InsightAssignment) =>
        axios.patch<InsightDetail>(`${API_URL}/projects/${projectId}/insights/${id}/assignment`, data),
    getInsightNotifications: (projectId: number) =>
        axios.get<InsightInboxData>(`${API_URL}/projects/${projectId}/insight-notifications`),
    readInsightNotification: (projectId: number, id: number) =>
        axios.post(`${API_URL}/projects/${projectId}/insight-notifications/${id}/read`),
    readInsightNotifications: (projectId: number) =>
        axios.post(`${API_URL}/projects/${projectId}/insight-notifications/read`),
    getInsightEvidenceOptions: (projectId: number, q: string, kind: string) =>
        axios.get<{ items: Array<{ label: string; evidence: Record<string, unknown> }>; truncated: boolean }>(`${API_URL}/projects/${projectId}/insight-evidence-options`, { params: { q, kind } }),
    batchApproveInsights: (projectId: number, items: Array<{ id: number; expected_revision: number; expected_versions: Evidence }>) =>
        axios.post<{ items: Array<{ id: number; status: string; detail?: string }> }>(`${API_URL}/projects/${projectId}/insight-batch-approval`, { confirm: true, items }),
    getInsights: (projectId: number, status?: 'draft' | 'verified') =>
        axios.get<Array<{ id: number; title: string; content: string; origin_kind: string; evidence: Array<Record<string, unknown>>; status: 'draft' | 'verified' | 'outdated' | 'rejected'; revision?: number; review_history?: Array<Record<string, unknown>>; version_bindings?: Array<Record<string, unknown>> | null; current_versions?: Array<Record<string, unknown>>; version_state?: string; current_sources?: Array<Record<string, unknown>>; created_by_id: number; created_at: string | null; verified_by_id: number | null; verified_at: string | null; outdated_at: string | null; outdated_source_ids: number[] }>>(`${API_URL}/projects/${projectId}/insights`, { params: { status } }),
    verifyInsight: (projectId: number, insightId: number, revision?: number, versions?: Array<Record<string, unknown>>) =>
        axios.post(`${API_URL}/projects/${projectId}/insights/${insightId}/verify`, { confirm: true, expected_revision: revision, expected_versions: versions }),
    getInsightCommitSources: (projectId: number) =>
        axios.get<Array<{ id: number; name: string; branch: string | null; indexed_commit: string | null }>>(`${API_URL}/projects/${projectId}/insights/commit-sources`),
    checkInsightCommit: (projectId: number, sourceId: number, targetRef: string, afterId = 0) =>
        axios.get<{
            source_id: number; branch: string | null; target_commit: string; target_indexed: boolean; next_cursor: number | null;
            items: Array<{
                id: number; title: string; content: string; status: string; revision: number; created_by_id: number; result: string; reason: string;
                base_commit?: string; can_verify: boolean;
                evidence: Array<Record<string, unknown>>; version_bindings: Array<Record<string, unknown>> | null;
                current_versions: Array<Record<string, unknown>>;
                files: Array<{ file: string; change: string; kind: string; diff?: { text: string; truncated: boolean } }>;
            }>;
        }>(`${API_URL}/projects/${projectId}/insights/commit-check`, { params: { source_id: sourceId, target_ref: targetRef, after_id: afterId } }),
    reviewInsight: (projectId: number, insightId: number, data: { action: 'revise' | 'reject'; expected_revision: number; title?: string; content?: string; evidence?: Evidence }) =>
        axios.post(`${API_URL}/projects/${projectId}/insights/${insightId}/review`, data),
    deleteInsight: (projectId: number, insightId: number) =>
        axios.delete(`${API_URL}/projects/${projectId}/insights/${insightId}`),
    getLinkRecommendations: (projectId: number) =>
        axios.get<{ counts: { pending: number; approved: number; rejected: number } }>(`${API_URL}/projects/${projectId}/link-recommendations`),
    getTypingStatement: () => axios.get(`${API_URL}/chat/typing-statement`),
    getProjectPulse: (projectId: number) =>
        axios.get<ProjectPulse>(`${API_URL}/chat/project-pulse`, { params: { project_id: projectId } }),
    completeProject: (id: number, data: { promote_source_ids: number[] }) => axios.post(`${API_URL}/projects/${id}/complete`, data),
    attachRepository: (projectId: number, data: { name: string; url: string; branch?: string; username?: string; token?: string }) => axios.post(`${API_URL}/projects/${projectId}/repository`, data),
    detachRepository: (projectId: number) => axios.delete(`${API_URL}/projects/${projectId}/repository`),
    getProjectFiles: (id: number) => axios.get<string[]>(`${API_URL}/projects/${id}/files`),
    listConfluenceSpaces: (data: { token: string; url: string; username?: string; verify_ssl?: boolean }) => axios.post(`${API_URL}/connectors/confluence/spaces`, data),
    listAsanaProjects: (data: { token: string; url?: string; verify_ssl?: boolean }) => axios.post(`${API_URL}/connectors/asana/projects`, { type: 'asana', ...data }),
    listOpenProjectProjects: (data: { token: string; url?: string; verify_ssl?: boolean }) => axios.post(`${API_URL}/connectors/openproject/projects`, { type: 'openproject', ...data }),
    testConnector: (data: { type: string; username?: string; token: string; url?: string; verify_ssl?: boolean }) => axios.post(`${API_URL}/connectors/test`, data),
    getConnectorRepos: (data: { type: string; username?: string; token: string; url?: string }) => axios.post(`${API_URL}/connectors/repos`, data),
    getConnectorBranches: (data: { type: string; username?: string; token?: string; repo_name: string; url?: string }) => axios.post(`${API_URL}/connectors/branches`, data),
    getProjectStats: (id: number) => axios.get<ProjectStats>(`${API_URL}/projects/${id}/stats`),
    getKnowledgeSources: () => axios.get<KnowledgeSource[]>(`${API_URL}/knowledge-sources`),
    getProjectKnowledgeSources: (projectId: number) => axios.get<KnowledgeSource[]>(`${API_URL}/projects/${projectId}/knowledge-sources`),
    createKnowledgeSource: (data: { name: string; type: string; url?: string | null; username?: string | null; token?: string | null; project_id?: number | null; team_id?: number | null; spaces?: KnowledgeSource['spaces']; embedding_model?: string }) => axios.post<KnowledgeSource>(`${API_URL}/knowledge-sources`, data),
    updateKnowledgeSourceInterval: (id: number, sync_interval_minutes: number) => axios.patch(`${API_URL}/knowledge-sources/${id}`, { sync_interval_minutes }),
    updateKnowledgeSourceContextNote: (id: number, context_note: string) => axios.patch(`${API_URL}/knowledge-sources/${id}`, { context_note }),
    deleteKnowledgeSource: (id: number) => axios.delete(`${API_URL}/knowledge-sources/${id}`),
    getBuildProfile: (id: number) => axios.get<BuildProfileView>(`${API_URL}/knowledge-sources/${id}/build-profile`),
    putBuildProfile: (id: number, body: { build_profile: StoredBuildProfile | null; language_paths: Record<string, string> | null }) =>
        axios.put<BuildProfileView>(`${API_URL}/knowledge-sources/${id}/build-profile`, body),
    getPreflight: (id: number) => axios.get<PreflightReport>(`${API_URL}/knowledge-sources/${id}/preflight`),
    getKnowledgeSourceContent: (id: number | string, path?: string) => axios.get<{ content: string; format: string }>(`${API_URL}/knowledge-sources/${id}/content`, { params: path ? { path } : {} }),
    // O-120/O-242: file_status trägt Einträge für nicht uneingeschränkt
    // analysierte Dateien einschließlich Textfallbacks und nachvollziehbarer
    // Skip-/Fehlergründe; vollständig analysierte Dateien bleiben kompakt.
    getKnowledgeSourceFiles: (id: number | string) => axios.get<{
        files: string[];
        file_status?: Record<string, AnalysisStatusInfo & { language?: string; encoding?: string }>;
        scan_summary?: {
            total_files: number;
            by_status: Record<string, number>;
            by_encoding: Record<string, number>;
            by_language: Record<string, { total_files: number; by_status: Record<string, number> }>;
            // O-380: Gründe nicht vollständig analysierter Dateien und Kantenlage der Quelle.
            by_reason?: Record<string, { total_files: number; by_language: Record<string, number> }>;
            parser_error_classes?: Record<string, number>;
            edges?: {
                by_resolution: Record<string, number>;
                unresolved_external: number;
                unresolved_open: number;
                external_by_category: Record<string, number>;
            };
        };
    }>(`${API_URL}/knowledge-sources/${id}/files`),
    /** Direkte Einträge eines Ordners der Quelle, seitenweise (Seitenleiste lädt beim Aufklappen). */
    getSourceTree: (id: number | string, params: { dir?: string; offset?: number; limit?: number }) =>
        axios.get<SourceTreePage>(`${API_URL}/knowledge-sources/${id}/tree`, { params }),
    getSourceScanSummary: (id: number | string) =>
        axios.get<SourceScanSummaryData>(`${API_URL}/knowledge-sources/${id}/scan-summary`),
    resolveWebOrigin: (id: number | string, url: string, line?: number | null) => axios.get<{ format: string; document: WebDocumentData; url: string | null; locator?: WebLocator; topics?: TopicTreeEntry[]; index_key?: string }>(`${API_URL}/knowledge-sources/${id}/resolve`, { params: line ? { url, line } : { url } }),
    uploadLocalDocument: (formData: FormData) => axios.post(`${API_URL}/knowledge-sources/upload`, formData, {
        headers: {
            'Content-Type': 'multipart/form-data',
        },
    }),
    listWatchedFolders: (path?: string, git?: boolean) => axios.get(`${API_URL}/knowledge-sources/folders`, { params: { ...(path ? { path } : {}), ...(git ? { git: true } : {}) } }),
    createFolderWatchSource: (data: { name: string; folder_path: string; project_id?: number | null; embedding_model?: string }) =>
        axios.post(`${API_URL}/knowledge-sources/folder`, data),
    inspectLocalGit: (path: string) => axios.get(`${API_URL}/knowledge-sources/local-git`, { params: { path } }),
    createGitSource: (data: { name: string; url: string; branch?: string; username?: string | null; token?: string | null; project_id?: number | null; team_id?: number | null; sparse_paths?: string[] | null; embedding_model?: string }) =>
        axios.post(`${API_URL}/knowledge-sources/git`, data),
    getFileReferences: (id: number, filePath: string, sourceId?: number | null) =>
      axios.get<{ references: UsageReference<CodeEntity>[]; truncated: boolean }>(`${API_URL}/projects/${id}/file-references`, { params: { file_path: filePath, ...(sourceId != null ? { source_id: sourceId } : {}) } }),
    // Ohne filePath antwortet der Server bei sehr großen Projekten mit 413; dann je Datei laden.
    getProjectEntities: (id: number, filePath?: string) => axios.get<Array<CodeEntity & { id: number }>>(`${API_URL}/projects/${id}/entities`, filePath ? { params: { file_path: filePath } } : undefined),
    getProjectEntitiesByName: (id: number, names: string[], types: string[]) =>
        axios.get<Array<CodeEntity & { id: number }>>(`${API_URL}/projects/${id}/entities`, { params: { names: names.join(','), type: types.join(',') } }),
    // projectId ist der aktuelle Projekt-Kontext des Aufrufers (Code-Editor etc.) --
    // fehlt er (Allgemein-Modus), gilt serverseitig das Default-Deny-Opt-in für
    // projektübergreifende Sichtbarkeit von Code-Analyse-Objekten (siehe
    // backend/core/projects.py::assert_project_code_visible_in_context).
    resolveEntity: (sourceId: number, path: string, projectId?: number | null) =>
        axios.get<CodeEntity & { id: number }>(`${API_URL}/entities/resolve`, { params: { source_id: sourceId, path, project_id: projectId ?? undefined } }),
    getEntity: (id: number, projectId?: number | null) =>
        axios.get<CodeEntity & { id: number }>(`${API_URL}/entities/${id}`, { params: { project_id: projectId ?? undefined } }),
    /**
     * Nachbarn eines Objekts. Mit `limit` je Gruppe seitenweise: `page` nennt je Gruppe Gesamtzahl (null =
     * unbekannt), ob weitere folgen und den Cursor `next_after`; `group` + `after` laden die nächste Seite
     * genau einer Gruppe nach.
     */
    getEntityNeighbors: (id: number, options?: { types?: string[]; direction?: 'in' | 'out' | 'both'; projectId?: number | null; limit?: number; group?: string; after?: number | null }) =>
        axios.get<{ entity: CodeEntity; groups: Record<string, EntityNeighbor[]>; page?: Record<string, NeighborGroupPage> }>(`${API_URL}/entities/${id}/neighbors`, {
            params: {
                types: options?.types?.join(','),
                direction: options?.direction || 'both',
                project_id: options?.projectId ?? undefined,
                limit: options?.limit,
                group: options?.group,
                after: options?.after ?? undefined,
            },
        }),
    /** Drop-Ansicht (O-387): Ebenen unter (`down`) oder über (`up`) einem Objekt; eingeklappte Ebenen über `expand` öffnen. */
    getEntityDrop: (id: number, options: { projectId?: number | null; direction?: DropDirection; layers?: number; kinds?: DropKind[]; expand?: number[]; includeTests?: boolean }) =>
        axios.get<DropResult>(`${API_URL}/entities/${id}/drop`, {
            params: {
                project_id: options.projectId ?? undefined,
                direction: options.direction,
                layers: options.layers,
                kinds: options.kinds?.join(','),
                expand: options.expand,
                include_tests: options.includeTests || undefined,
            },
            paramsSerializer: { indexes: null },
        }),
    syncProjectRepository: (id: number) => axios.post(`${API_URL}/projects/${id}/sync`),
    syncKnowledgeSource: (id: number | string) => axios.post(`${API_URL}/knowledge-sources/${id}/sync`),
    reindexKnowledgeSource: (id: number, embedding_model?: string) => axios.post(`${API_URL}/knowledge-sources/${id}/reindex`, embedding_model ? { embedding_model } : undefined),
    /** Referenzen einer Datei seitenweise (Offset), mit Gesamtzahl. */
    getProjectReferencesPage: (projectId: number, filePath: string, options: { entityName?: string; offset?: number; limit?: number } = {}) =>
        axios.get<ProjectReferencesPage>(`${API_URL}/projects/${projectId}/references/page`, {
            params: { file_path: filePath, entity_name: options.entityName, offset: options.offset, limit: options.limit },
        }),
    getProjectReferences: (projectId: number, filePath: string, entityName?: string) => axios.get<FileReference[]>(`${API_URL}/projects/${projectId}/references`, { params: { file_path: filePath, entity_name: entityName } }),
    getChatSessions: () => axios.get<ChatSession[]>(`${API_URL}/chat/sessions`),
    getTopicTree: (projectId: number | string | null) => axios.get<TopicTreeEntry[]>(`${API_URL}/topic-tree`, { params: projectId ? { project_id: projectId } : {} }),
    getDocumentTopics: (sourceId: number | string, filePath: string) => axios.get<TopicTreeEntry[]>(`${API_URL}/topic-tree/for-document`, { params: { source_id: sourceId, file_path: filePath } }),
    listSavedQueries: (projectId: number | string | null, topicId?: number | null) => axios.get<SavedQuery[]>(`${API_URL}/saved-queries`, { params: { ...(projectId ? { project_id: projectId } : {}), ...(topicId ? { topic_id: topicId } : {}) } }),
    createSavedQuery: (data: Omit<SavedQuery, 'id' | 'is_own' | 'project_id'> & { project_id: number | string | null }) => axios.post<SavedQuery>(`${API_URL}/saved-queries`, data),
    updateSavedQuery: (id: number, data: Partial<Pick<SavedQuery, 'title' | 'question' | 'topic_id' | 'filters' | 'is_shared'>>) => axios.patch<SavedQuery>(`${API_URL}/saved-queries/${id}`, data),
    deleteSavedQuery: (id: number) => axios.delete(`${API_URL}/saved-queries/${id}`),
    /** Seitenweise (Cursor `before_id`), neueste zuerst; `general` = nur Sessions ohne Projekt. */
    getChatSessionsPage: (params: { limit?: number; before_id?: number; project_id?: number; general?: boolean; q?: string; pinned?: boolean; topic_id?: number } = {}) =>
        axios.get<{ sessions: ChatSession[]; has_more: boolean; limit: number }>(`${API_URL}/chat/sessions/page`, { params }),
    // O-038: legt eine benannte Sitzung ohne Chat-Nachricht an -- z.B. ein Befund,
    // der nur über mehrere Views (Graph + Code) entsteht, ohne dass der Chat je
    // benutzt wurde. Gegenstück zur impliziten Session-Erzeugung in POST /chat.
    createChatSession: (data: { title: string; project_id?: number | null; source_id?: number | string | null; snapshot?: WorkspaceSnapshot }) =>
        axios.post<ChatSession>(`${API_URL}/chat/sessions`, data),
    getChatMessages: (sessionId: number) => axios.get<StoredChatMessage[]>(`${API_URL}/chat/sessions/${sessionId}/messages`),
    getChatMessagesPage: (sessionId: number, params: { limit?: number; before_id?: number }) =>
      axios.get<StoredChatMessagePage>(`${API_URL}/chat/sessions/${sessionId}/messages/page`, { params }),
    getChatSessionByUuid: (uuid: string) => axios.get<ChatSession>(`${API_URL}/chat/sessions/by-uuid/${uuid}`),
    getChatMessagesByUuid: (uuid: string) => axios.get<StoredChatMessage[]>(`${API_URL}/chat/sessions/by-uuid/${uuid}/messages`),
    shareChatSession: (sessionId: number) => axios.post(`${API_URL}/chat/sessions/${sessionId}/share`),
    deleteChatSession: (sessionId: number) => axios.delete(`${API_URL}/chat/sessions/${sessionId}`),
    updateChatSession: (sessionId: number, data: { title?: string; is_pinned?: boolean; topic_id?: number | null }) =>
        axios.patch<ChatSession>(`${API_URL}/chat/sessions/${sessionId}`, data),
    exportChatSession: (sessionId: number) =>
        axios.get<Blob>(`${API_URL}/chat/sessions/${sessionId}/export`, { responseType: 'blob' }),
    updateChatSessionSnapshot: (sessionId: number, snapshot: WorkspaceSnapshot) =>
        axios.patch(`${API_URL}/chat/sessions/${sessionId}/snapshot`, { snapshot }),
    getChatSuggestions: (messageId: number, llmProfileId?: number) =>
      axios.post<{ suggestions: string[] }>(`${API_URL}/chat/messages/${messageId}/suggestions`, { llm_profile_id: llmProfileId ?? null }),
    updateChatMessageFeedback: (messageId: number, feedback: 'up' | 'down' | null, reason?: FeedbackReason, comment?: string) =>
        axios.patch<{
            id: number;
            feedback: 'up' | 'down' | null;
            link_feedback: { signals_recorded: number; marked_for_review: Array<{ type: string; id: number }> };
        }>(`${API_URL}/chat/messages/${messageId}/feedback`, { feedback, ...(feedback === 'down' && (reason || comment) ? { reason, comment } : {}) }),
    updateChatMessageViewAction: (messageId: number, actionId: string, status: 'opened' | 'updated' | 'manual' | 'declined' | 'no_space' | 'rejected' | 'stale_context') =>
        axios.patch<{ id: number; action_id: string; status: string }>(
            `${API_URL}/chat/messages/${messageId}/view-actions/${encodeURIComponent(actionId)}`,
            { status },
        ),
    getNegativeChatFeedback: (params: { limit?: number; offset?: number; q?: string } = {}) =>
        axios.get<{ entries: ChatFeedbackReview[]; total: number; offset?: number; limit: number; search_truncated?: boolean }>(`${API_URL}/admin/chat-feedback`, { params }),
    getFeedbackDiagnosticSettings: () => axios.get<ChatFeedbackDiagnosticSettings>(`${API_URL}/feedback-diagnostics/settings`),
    updateFeedbackDiagnosticSettings: (data: Omit<ChatFeedbackDiagnosticSettings, 'updated_at'>) =>
        axios.patch<ChatFeedbackDiagnosticSettings>(`${API_URL}/feedback-diagnostics/settings`, data),
    deleteFeedbackDiagnosticCases: () => axios.delete<{ deleted: number }>(`${API_URL}/feedback-diagnostics/cases`),
    getAnalyticsSummary: (params: AnalyticsQuery = {}) => axios.get<AnalyticsSummary>(`${API_URL}/analytics/summary`, { params }),
    analyticsCsvUrl: (params: AnalyticsQuery = {}) => {
        const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== undefined && v !== null).map(([k, v]) => [k, String(v)]));
        return `${API_URL}/analytics/summary.csv${query.toString() ? `?${query}` : ''}`;
    },
    getAnswerGaps: (params: { status?: GapStatus[]; project_id?: number; limit?: number; offset?: number } = {}) =>
        axios.get<AnswerGapPage>(`${API_URL}/analytics/gaps`, { params, paramsSerializer: { indexes: null } }),
    updateAnswerGap: (gapId: number, data: { status?: Exclude<GapStatus, 'checking' | 'done'>; note?: string | null; insight_id?: number | null }) =>
        axios.patch<AnswerGapItem>(`${API_URL}/analytics/gaps/${gapId}`, data),
    getAnswerThemes: (params: AnalyticsQuery & { limit?: number } = {}) =>
        axios.get<AnswerThemePage>(`${API_URL}/analytics/themes`, { params }),
    setAnswerThemeTopic: (themeId: number, topicId: number | null) =>
        axios.patch<{ id: number; topic: { id: number; name: string | null } | null; suggested_topic: string | null }>(`${API_URL}/analytics/themes/${themeId}`, { topic_id: topicId }),
    createTopic: (projectId: number | null, name: string) =>
        axios.post<{ id: number; name: string }>(`${API_URL}/topics`, { name }, { params: projectId ? { project_id: projectId } : {} }),
    startAnswerGapCheck: (gapId: number) =>
        axios.post<AnswerGapItem>(`${API_URL}/analytics/gaps/${gapId}/check`),
    getAnalyticsSettings: () => axios.get<AnswerAnalyticsSettings>(`${API_URL}/analytics/settings`),
    updateAnalyticsSettings: (data: Omit<AnswerAnalyticsSettings, 'updated_at'>) =>
        axios.put<AnswerAnalyticsSettings>(`${API_URL}/analytics/settings`, data),
    deleteAnalyticsSignals: () => axios.delete<{ deleted: number }>(`${API_URL}/analytics/signals`),
    getAnalyticsViewers: () => axios.get<number[]>(`${API_URL}/analytics/viewers`),
    setAnalyticsViewer: (userId: number, granted: boolean) =>
        granted ? axios.put(`${API_URL}/analytics/viewers/${userId}`) : axios.delete(`${API_URL}/analytics/viewers/${userId}`),
    getModelInfo: () => axios.get(`${API_URL}/model-info`),
    getModels: () => axios.get(`${API_URL}/models`),
    updateModelInfo: (data: { llm: string }) => axios.post(`${API_URL}/model-info`, data),
    getAiSettings: () => axios.get(`${API_URL}/ai-settings`),
    updateAiSettings: (data: Record<string, string | number | undefined>) => axios.patch(`${API_URL}/ai-settings`, data),
    getAiProfiles: () => axios.get(`${API_URL}/ai-profiles`),
    createAiProfile: (data: Record<string, unknown>) => axios.post(`${API_URL}/ai-profiles`, data),
    updateAiProfile: (id: number, data: Record<string, unknown>) => axios.patch(`${API_URL}/ai-profiles/${id}`, data),
    deleteAiProfile: (id: number) => axios.delete(`${API_URL}/ai-profiles/${id}`),
    activateAiProfile: (id: number) => axios.post(`${API_URL}/ai-profiles/${id}/activate`),
    testAiProfile: (id: number) => axios.post(`${API_URL}/ai-profiles/${id}/test`),
    checkAiProfileCapabilities: (id: number) => axios.post<Record<string, unknown>>(`${API_URL}/ai-profiles/${id}/capabilities`),
    getLlmDeployments: () => axios.get(`${API_URL}/llm-deployments`),
    createLlmDeployment: (data: Record<string, unknown>) => axios.post(`${API_URL}/llm-deployments`, data),
    controlLlmDeployment: (name: string, action: 'start' | 'stop') => axios.post(`${API_URL}/llm-deployments/${encodeURIComponent(name)}/${action}`),
    getLlmDeploymentLogs: (name: string, tail = 200) => axios.get(`${API_URL}/llm-deployments/${encodeURIComponent(name)}/logs`, { params: { tail } }),
    getEmbeddingProfiles: () => axios.get(`${API_URL}/embedding-profiles`),
    createEmbeddingProfile: (data: Record<string, unknown>) => axios.post(`${API_URL}/embedding-profiles`, data),
    updateEmbeddingProfile: (id: number, data: Record<string, unknown>) => axios.patch(`${API_URL}/embedding-profiles/${id}`, data),
    deleteEmbeddingProfile: (id: number) => axios.delete(`${API_URL}/embedding-profiles/${id}`),
    activateEmbeddingProfile: (id: number) => axios.post(`${API_URL}/embedding-profiles/${id}/activate`),
    testEmbeddingProfile: (id: number) => axios.post(`${API_URL}/embedding-profiles/${id}/test`),
    getEmbeddingMigration: (projectId: number) => axios.get(`${API_URL}/projects/${projectId}/embedding-migration`),
    startEmbeddingMigration: (projectId: number, profileId: number) =>
        axios.post(`${API_URL}/projects/${projectId}/embedding-migration`, { profile_id: profileId }),
    embeddingMigrationAction: (projectId: number, migrationId: number, action: 'switch' | 'rollback' | 'cleanup' | 'cancel' | 'resume') =>
        axios.post(`${API_URL}/projects/${projectId}/embedding-migration/${migrationId}/${action}`),
    searchGlobal: (q: string, opts?: { types?: string; projectId?: number; sourceId?: number; limit?: number; signal?: AbortSignal }) =>
        axios.get<{ results: SearchResult[]; total: number; counts: Record<string, number> }>(`${API_URL}/search`, {
            params: { q, types: opts?.types, project_id: opts?.projectId, source_id: opts?.sourceId, limit: opts?.limit },
            signal: opts?.signal,
        }),
    getTeams: () => axios.get<Team[]>(`${API_URL}/teams`),
    // name/user_id sind Query-Params (FastAPI-Konvention fuer einfache Scalar-Parameter ohne Pydantic-Body).
    createTeam: (name: string) => axios.post(`${API_URL}/teams`, null, { params: { name } }),
    updateTeam: (id: number, name: string) => axios.patch(`${API_URL}/teams/${id}`, null, { params: { name } }),
    deleteTeam: (id: number) => axios.delete(`${API_URL}/teams/${id}`),
    getTeamMembers: (id: number) => axios.get<User[]>(`${API_URL}/teams/${id}/members`),
    addTeamMember: (teamId: number, userId: number) => axios.post(`${API_URL}/teams/${teamId}/members`, null, { params: { user_id: userId } }),
    removeTeamMember: (teamId: number, userId: number) => axios.delete(`${API_URL}/teams/${teamId}/members/${userId}`),
    getUsers: () => axios.get(`${API_URL}/users`),
    // Nutzerverwaltung (F-004, superuser-only). createUser/resetUserPassword liefern
    // initial_password genau einmal zurück — es wird nirgends gespeichert.
    createUser: (data: { username: string; name?: string; email?: string; role: 'superuser' | 'user'; password?: string }) =>
        axios.post(`${API_URL}/users`, data),
    updateUser: (id: number, data: { name?: string; email?: string; role?: 'superuser' | 'user'; is_active?: boolean }) =>
        axios.patch(`${API_URL}/users/${id}`, data),
    resetUserPassword: (id: number, password?: string) =>
        axios.post(`${API_URL}/users/${id}/reset-password`, { password: password || null }),
    unlockUser: (id: number) => axios.post(`${API_URL}/users/${id}/unlock`),
    deleteUser: (id: number) => axios.delete(`${API_URL}/users/${id}`),
    getDiscoverableProjects: () => axios.get(`${API_URL}/projects/discoverable`),
    requestProjectAccess: (projectId: number) => axios.post(`${API_URL}/projects/${projectId}/request-access`),
    getProjectAccessRequests: (projectId: number) => axios.get(`${API_URL}/projects/${projectId}/access-requests`),
    resolveProjectAccessRequest: (projectId: number, requestId: number, status: 'approved' | 'rejected') =>
        axios.post(`${API_URL}/projects/${projectId}/access-requests/${requestId}/resolve`, { status }),
    getProjectMembers: (projectId: number) => axios.get(`${API_URL}/projects/${projectId}/members`),
    getProjectMemberCandidates: (projectId: number) => axios.get(`${API_URL}/projects/${projectId}/member-candidates`),
    addProjectMember: (projectId: number, userId: number, role: 'admin' | 'member' = 'member') =>
        axios.post(`${API_URL}/projects/${projectId}/members`, { user_id: userId, role }),
    updateProjectMemberRole: (projectId: number, userId: number, role: 'admin' | 'member') =>
        axios.patch(`${API_URL}/projects/${projectId}/members/${userId}`, { role }),
    removeProjectMember: (projectId: number, userId: number) =>
        axios.delete(`${API_URL}/projects/${projectId}/members/${userId}`),
    generateDiagnosticsBundle: () => axios.post(`${API_URL}/diagnostics/generate`),
    getDiagnosticsRuns: () => axios.get(`${API_URL}/diagnostics/runs`),
    getMcpToolAuditLogs: (params: { limit?: number; offset?: number; status?: 'success' | 'error'; tool?: string } = {}) => axios.get<McpAuditPage>(`${API_URL}/audit/mcp-tool-calls`, { params }),
    getJobs: (projectId?: number | null) => axios.get(`${API_URL}/jobs`, { params: { project_id: projectId ?? undefined } }),
    resumeJob: (kind: string, id: number) => axios.post(`${API_URL}/jobs/${kind}/${id}/resume`),
    startJob: (kind: string, id: number) => axios.post(`${API_URL}/jobs/${kind}/${id}/start`),
    stopJob: (kind: string, id: number) => axios.post(`${API_URL}/jobs/${kind}/${id}/stop`),
    deleteJob: (kind: string, id: number) => axios.delete(`${API_URL}/jobs/${kind}/${id}`),
    getSystemConfig: () => axios.get<SystemConfigResponse>(`${API_URL}/config/system`),
    testOidcConnection: () => axios.post<OidcConnectionTestResult>(`${API_URL}/config/oidc/test-connection`),
    simulateOidcMapping: (data: { roles: string[]; groups: string[] }) =>
        axios.post<OidcMappingSimulationResult>(`${API_URL}/config/oidc/simulate-mapping`, data),
    getBranding: () => axios.get<Branding>(`${API_URL}/config/branding`),
    saveBranding: (data: BrandingSettings) => axios.put<Branding>(`${API_URL}/config/branding`, data),
    resetBranding: () => axios.delete<Branding>(`${API_URL}/config/branding`),
    uploadBrandingLogo: (variant: 'light' | 'dark', file: File) => {
        const form = new FormData();
        form.append('file', file);
        return axios.put<Branding>(`${API_URL}/config/branding/logo/${variant}`, form);
    },
    deleteBrandingLogo: (variant: 'light' | 'dark') => axios.delete<Branding>(`${API_URL}/config/branding/logo/${variant}`),
};
