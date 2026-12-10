import type { Dispatch, MutableRefObject, SetStateAction } from 'react';
import { useEffect } from 'react';

import { api } from '@/app/services/api';
import type { ShowToast } from '@/components/Toast';
import type { ChatSession } from '@/types/domain';

type Router = { push: (href: string) => void };

/** Öffnet die Sitzung aus `?chat=<uuid>`; fremde, geteilte Sitzungen werden nachgeladen. */
export function useChatUrlSync({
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
}: {
  chatUuidParam: string | null;
  sessions: ChatSession[];
  setSessions: Dispatch<SetStateAction<ChatSession[]>>;
  activeSessionId: number | null;
  isSessionsLoaded: boolean;
  ignoreUrlSyncRef: MutableRefObject<boolean>;
  handleSessionSelectRef: MutableRefObject<(session: ChatSession) => void>;
  pathname: string;
  router: Router;
  t: (key: string, vars?: Record<string, string | number>) => string;
  showToast: ShowToast;
}) {
  useEffect(() => {
    if (!isSessionsLoaded) return;

    if (ignoreUrlSyncRef.current) {
      const activeSession = sessions.find(s => s.id === activeSessionId);
      if (!chatUuidParam || (activeSession && chatUuidParam === activeSession.uuid)) {
        ignoreUrlSyncRef.current = false;
      }
      return;
    }

    if (chatUuidParam) {
      const session = sessions.find(s => s.uuid === chatUuidParam);
      if (session) {
        if (session.id !== activeSessionId) {
          handleSessionSelectRef.current(session);
        }
      } else {
        // Fetch shared session by UUID from backend (for other users accessing the shared link)
        api.getChatSessionByUuid(chatUuidParam)
          .then(res => {
            const fetchedSession = res.data;
            if (fetchedSession) {
              setSessions(prev => {
                if (!prev.some(s => s.id === fetchedSession.id)) {
                  return [fetchedSession, ...prev];
                }
                return prev;
              });
              handleSessionSelectRef.current(fetchedSession);
            }
          })
          .catch(err => {
            console.error("Shared session fetch failed:", err);
            // Clear invalid chat UUID from URL
            const params = new URLSearchParams(window.location.search);
            params.delete('chat');
            router.push(`${pathname}?${params.toString()}`);
            showToast(t('page.toast.sharedChatNotFound'), "error", err);
          });
      }
    }
  }, [chatUuidParam, sessions, activeSessionId, isSessionsLoaded, pathname, router, t, setSessions, showToast, ignoreUrlSyncRef, handleSessionSelectRef]);
}
