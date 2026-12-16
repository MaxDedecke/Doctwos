"use client";

import { useCallback, useEffect, useState } from 'react';
import type { ChatMessage, ChatMetadata, Project } from '@/types/domain';

type Pending = { projectId: number | null; question: string; gapId: number };

interface Options {
  projects: Project[];
  selectedProject: Project | null;
  chatMessages: ChatMessage[];
  isLoading: boolean;
  changeProject: (project: Project | null, options: { chat: 'keep' }) => Promise<void> | void;
  resetChatSession: () => void;
  setChatMode: (mode: 'normal' | 'evidence') => void;
  handleSendChat: (message?: string, metadata?: ChatMetadata) => void;
  openChat: () => void;
}

/**
 * Nachprüfung einer Lücke (O-417): Beispielfrage in einem frischen Chat im Projekt der Lücke stellen, im Evidenzmodus
 * und mit `gap_check`, damit der Server die Antwort der Nachprüfung zuordnet. Gesendet wird erst, wenn Projekt und
 * leerer Chat tatsächlich stehen; sonst ginge die Frage mit dem alten Stand hinaus.
 */
export function useAskGapQuestion(options: Options) {
  const {
    projects, selectedProject, chatMessages, isLoading, changeProject, resetChatSession, setChatMode, handleSendChat, openChat,
  } = options;
  const [pending, setPending] = useState<Pending | null>(null);

  const ask = useCallback(async (projectId: number | null, question: string, gapId: number) => {
    const project = projectId == null ? null : projects.find(item => item.id === projectId);
    if (project === undefined) return false;
    setChatMode('evidence');
    if ((selectedProject?.id ?? null) !== projectId) await changeProject(project, { chat: 'keep' });
    if (chatMessages.length > 0) resetChatSession();
    openChat();
    setPending({ projectId, question, gapId });
    return true;
  }, [changeProject, chatMessages.length, openChat, projects, resetChatSession, selectedProject?.id, setChatMode]);

  useEffect(() => {
    if (!pending || isLoading || chatMessages.length > 0) return;
    if ((selectedProject?.id ?? null) !== pending.projectId) return;
    const timer = window.setTimeout(() => {
      setPending(null);
      handleSendChat(pending.question, { gap_check: pending.gapId });
    }, 0);
    return () => window.clearTimeout(timer);
  }, [chatMessages.length, handleSendChat, isLoading, pending, selectedProject?.id]);

  return ask;
}
