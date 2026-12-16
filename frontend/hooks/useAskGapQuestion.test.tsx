import { act, renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import type { ChatMessage, Project } from '@/types/domain';
import { useAskGapQuestion } from './useAskGapQuestion';

const projectA = { id: 1, name: 'A' } as Project;
const projectB = { id: 2, name: 'B' } as Project;

it('switches project, starts a fresh evidence chat and sends the question with its gap', async () => {
  const handleSendChat = vi.fn();
  const changeProject = vi.fn();
  const resetChatSession = vi.fn();
  const setChatMode = vi.fn();
  const openChat = vi.fn();
  const props = {
    projects: [projectA, projectB], selectedProject: projectA as Project | null,
    chatMessages: [{ role: 'user', content: 'alt' }] as ChatMessage[], isLoading: false,
    changeProject, resetChatSession, setChatMode, handleSendChat, openChat,
  };
  const { result, rerender } = renderHook(options => useAskGapQuestion(options), { initialProps: props });
  let accepted = false;
  await act(async () => { accepted = await result.current(2, 'Wer erzeugt KDCDEF?', 4); });
  expect(accepted).toBe(true);
  expect(setChatMode).toHaveBeenCalledWith('evidence');
  expect(changeProject).toHaveBeenCalledWith(projectB, { chat: 'keep' });
  expect(resetChatSession).toHaveBeenCalled();
  expect(openChat).toHaveBeenCalled();
  // Solange das alte Projekt oder der alte Chat steht, geht nichts hinaus.
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
  expect(handleSendChat).not.toHaveBeenCalled();
  rerender({ ...props, selectedProject: projectB, chatMessages: [] });
  await act(async () => { await new Promise(resolve => setTimeout(resolve, 5)); });
  expect(handleSendChat).toHaveBeenCalledWith('Wer erzeugt KDCDEF?', { gap_check: 4 });
});

it('refuses a project the user cannot see', async () => {
  const { result } = renderHook(() => useAskGapQuestion({
    projects: [projectA], selectedProject: projectA, chatMessages: [], isLoading: false,
    changeProject: vi.fn(), resetChatSession: vi.fn(), setChatMode: vi.fn(), handleSendChat: vi.fn(), openChat: vi.fn(),
  }));
  let accepted = true;
  await act(async () => { accepted = await result.current(9, 'Frage', 1); });
  expect(accepted).toBe(false);
});
