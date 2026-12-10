import { useCallback, useEffect, useState } from 'react';

/** Chatmodus (normal | Evidenz), im Browser gemerkt. */
export function useChatMode() {
  const [chatMode, setChatMode] = useState<'normal' | 'evidence'>('normal');
  useEffect(() => {
    if (window.localStorage.getItem('codena-chat-mode') === 'evidence') {
      queueMicrotask(() => setChatMode('evidence'));
    }
  }, []);
  const changeChatMode = useCallback((mode: 'normal' | 'evidence') => {
    setChatMode(mode);
    window.localStorage.setItem('codena-chat-mode', mode);
  }, []);
  return { chatMode, changeChatMode };
}
