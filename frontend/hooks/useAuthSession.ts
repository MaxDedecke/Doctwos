import { useCallback, useEffect, useState } from 'react';

import { api } from '@/app/services/api';
import type { User } from '@/types/domain';

/** Anmeldestatus der Oberfläche: Sitzung prüfen, auf abgelaufene Sitzungen reagieren, abmelden. */
export function useAuthSession() {
  const [isLoggedIn, setIsLoggedIn] = useState(false);
  const [isLoginInitialized, setIsLoginInitialized] = useState(false);
  const [currentUser, setCurrentUser] = useState<User | null>(null);

  useEffect(() => {
    // Session läuft über eine httpOnly-Cookie (lokale Anmeldung, siehe backend/api/auth.py)
    api.getMe()
      .then((res) => { setIsLoggedIn(true); setCurrentUser(res.data); })
      .catch(() => setIsLoggedIn(false))
      .finally(() => setIsLoginInitialized(true));

  }, []);

  // Session abgelaufen/ungültig (401 an irgendeinem Request): der axios-Interceptor
  // in app/services/api.ts feuert dieses Event. Zurück auf die LoginView statt einer
  // still fehlschlagenden, leeren UI. isLoginInitialized bleibt true, damit direkt
  // die LoginView statt des Splash-Screens erscheint.
  useEffect(() => {
    const onUnauthorized = () => {
      setIsLoggedIn(false);
      setCurrentUser(null);
    };
    window.addEventListener('codena:unauthorized', onUnauthorized);
    return () => window.removeEventListener('codena:unauthorized', onUnauthorized);
  }, []);

  const handleLogout = useCallback(async () => {
    try {
      await api.logout();
    } catch (error) {
      // Auch wenn der Logout-Request scheitert: lokal ausloggen, damit der Nutzer
      // nicht in einer Sitzung festhängt, die er für beendet hält. Ohne dieses
      // catch würde die Ablehnung als unhandled rejection weitergereicht, da
      // der Aufrufer (Sidebar-Button) das zurückgegebene Promise nicht abwartet.
      console.error('Logout request failed:', error);
    } finally {
      setIsLoggedIn(false);
      setCurrentUser(null);
    }
  }, []);

  /** Nach erfolgreicher Anmeldung in der LoginView. */
  const handleAuthenticated = useCallback(() => {
    api.getMe()
      .then((res) => { setIsLoggedIn(true); setCurrentUser(res.data); })
      .catch(() => setIsLoggedIn(false));
  }, []);

  return { isLoggedIn, isLoginInitialized, currentUser, handleLogout, handleAuthenticated };
}
