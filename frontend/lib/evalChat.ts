/**
 * Stellt eine Prüffrage als gewöhnliche Chat-Anfrage an ein KI-Profil (DRV M6, M10) und liefert Antwort und Quellen.
 *
 * Die Anfrage läuft über denselben Weg wie der Chat (`/api/chat`, Evidenz-Modus); die dabei angelegte Sitzung wird
 * danach gelöscht, denn Antwort und Quellen hält der Prüflauf selbst fest.
 */
import { api } from '@/app/services/api';
import { parseChatStreamEvent } from './chatStream';
import type { ChatSource } from '@/types/domain';

export interface EvalAnswer {
  answer: string;
  sources: ChatSource[];
  toolCalls: number;
  seconds: number;
  error: string | null;
}

export async function askEvalQuestion(question: string, projectId: number, profileId: number, signal?: AbortSignal): Promise<EvalAnswer> {
  const started = performance.now();
  let answer = '';
  let sources: ChatSource[] = [];
  let toolCalls = 0;
  let sessionId: number | null = null;
  let error: string | null = null;
  try {
    const response = await api.fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: question, mode: 'evidence', project_id: projectId, llm_profile_id: profileId }),
      signal,
    });
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let boundary = buffer.indexOf('\n\n');
      while (boundary !== -1) {
        const message = buffer.slice(0, boundary).trim();
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf('\n\n');
        if (!message.startsWith('data: ')) continue;
        const event = parseChatStreamEvent(message.slice(6)) as (Record<string, unknown> & { type?: string }) | null;
        if (!event) continue;
        if (event.type === 'session' && typeof event.session_id === 'number') sessionId = event.session_id;
        else if (event.type === 'content_chunk' && typeof event.content === 'string') answer += event.content;
        else if (event.type === 'content_reset') answer = '';
        else if (event.type === 'answer' && typeof event.content === 'string') answer = event.content;
        else if (event.type === 'sources' && Array.isArray(event.sources)) sources = event.sources as ChatSource[];
        else if (event.type === 'tool_call') toolCalls += 1;
        else if (event.type === 'error') error = String(event.error ?? 'error');
      }
    }
  } catch (cause) {
    error = cause instanceof Error ? cause.message : String(cause);
  } finally {
    if (sessionId != null) await api.deleteChatSession(sessionId).catch(() => undefined);
  }
  return { answer, sources, toolCalls, seconds: Math.round((performance.now() - started) / 100) / 10, error };
}
