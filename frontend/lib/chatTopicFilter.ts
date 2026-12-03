/**
 * Gewählte Topics des Chat-Filters (Abrufgrenze samt Unterthemen, backend/services/topic_scope.py).
 *
 * Ein kleiner geteilter Zustand statt Props durch die Seite: Die Auswahl setzt das Eingabefeld, gelesen wird sie beim
 * Senden (useChatController). Sie gilt je Projekt; ein Projektwechsel beginnt ohne Auswahl.
 */
import { useSyncExternalStore } from 'react';

export interface ChatTopicChoice { id: number; path: string }

type ProjectKey = number | string | null | undefined;

let state: { project: ProjectKey; topics: ChatTopicChoice[] } = { project: null, topics: [] };
const listeners = new Set<() => void>();
const EMPTY: ChatTopicChoice[] = [];

function emit() { for (const listener of listeners) listener(); }

export function getChatTopics(project: ProjectKey): ChatTopicChoice[] {
  return String(state.project ?? '') === String(project ?? '') ? state.topics : EMPTY;
}

export function setChatTopics(project: ProjectKey, topics: ChatTopicChoice[]) {
  state = { project, topics };
  emit();
}

export function toggleChatTopic(project: ProjectKey, topic: ChatTopicChoice) {
  const current = getChatTopics(project);
  setChatTopics(project, current.some(entry => entry.id === topic.id)
    ? current.filter(entry => entry.id !== topic.id)
    : [...current, topic]);
}

export function useChatTopics(project: ProjectKey): ChatTopicChoice[] {
  return useSyncExternalStore(
    listener => { listeners.add(listener); return () => { listeners.delete(listener); }; },
    () => getChatTopics(project),
    () => EMPTY,
  );
}
