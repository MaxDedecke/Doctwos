import { api, API_URL } from '@/app/services/api';
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { apiErrorDetail } from '@/lib/apiError';
import { getFeatures } from '@/lib/features';
import { useLanguage } from '@/lib/i18n/LanguageContext';
import { cn } from "@/lib/utils";
import { isAxiosError } from 'axios';
import { motion } from 'framer-motion';
import { ArrowRight, Loader2 } from 'lucide-react';
import React, { useEffect, useState } from 'react';
import { CodenaLogo } from './Logo';
import { LoginBrandPanel } from './LoginBrandPanel';
import { CustomerLogo, hasCustomerIdentity } from './CustomerLogo';
import { useBranding } from '@/lib/branding';

const MIN_PASSWORD_LENGTH = 12;

interface LoginViewProps {
  /** Wird nach erfolgreicher Anmeldung (inkl. ggf. erzwungenem Wechsel) aufgerufen. */
  onAuthenticated?: () => void;
  /** Persisted display preference from the workspace, also available while logged out. */
  theme?: string;
}

export const LoginView: React.FC<LoginViewProps> = ({ onAuthenticated, theme = 'dark' }) => {
  const { t } = useLanguage();
  const isDark = theme === 'dark';

  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [newPasswordRepeat, setNewPasswordRepeat] = useState('');
  // Nach einem Login mit must_change_password ist die Session bereits gültig — der
  // Wechsel ist deshalb ein zweiter Schritt in derselben Ansicht, kein eigener Screen.
  const [mustChangePassword, setMustChangePassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ssoEnabled = getFeatures().auth.ssoEnabled;
  const branding = useBranding();
  const legalLinks = [
    { href: branding.imprint_url, label: t('loginView.imprint') },
    { href: branding.privacy_url, label: t('loginView.privacy') },
    { href: branding.support_url, label: t('loginView.support') },
  ].filter((link): link is { href: string; label: string } => Boolean(link.href));

  // GET /auth/oidc/callback landet bei einem Fehler hier zurück (siehe
  // backend/api/auth.py::_oidc_error_redirect) statt in einer eigenen Route —
  // die Nachricht kommt einmalig als Query-Param, danach aus der URL entfernt,
  // damit ein Neuladen der Seite sie nicht erneut anzeigt.
  useEffect(() => {
    if (typeof window === 'undefined') return;
    const params = new URLSearchParams(window.location.search);
    const oidcError = params.get('oidc_error');
    if (oidcError) {
      params.delete('oidc_error');
      const query = params.toString();
      window.history.replaceState({}, '', window.location.pathname + (query ? `?${query}` : ''));
      // queueMicrotask statt direktem setState im Effekt-Körper (react-hooks/
      // set-state-in-effect) — gleiches Muster wie in den übrigen Views.
      queueMicrotask(() => setError(t('loginView.oidcErrorPrefix', { message: oidcError })));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleSsoLogin = () => {
    window.location.href = `${API_URL}/auth/oidc/login`;
  };

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!username || !password || isSubmitting) return;
    setIsSubmitting(true);
    setError(null);
    try {
      const res = await api.login(username, password);
      if (res.data?.must_change_password) {
        setMustChangePassword(true);
      } else if (onAuthenticated) {
        onAuthenticated();
      } else {
        window.location.reload();
      }
    } catch (err) {
      const status = isAxiosError(err) ? err.response?.status : undefined;
      if (status === 401) setError(t('loginView.invalidCredentials'));
      else if (status === 423) {
        // Restzeit steht im Retry-After-Header (Sekunden). Sie kommt bewusst von
        // dort und nicht aus dem detail-Text: der ist serverseitig deutsch, die
        // Oberfläche kann englisch sein.
        const retryAfter = Number(isAxiosError(err) ? err.response?.headers?.['retry-after'] : undefined);
        setError(retryAfter > 0
          ? t('loginView.lockedFor', { minutes: String(Math.max(1, Math.ceil(retryAfter / 60))) })
          : t('loginView.locked'));
      }
      else setError(t('loginView.genericError'));
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleChangePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    if (isSubmitting) return;
    if (newPassword.length < MIN_PASSWORD_LENGTH) {
      setError(t('loginView.passwordTooShort'));
      return;
    }
    if (newPassword !== newPasswordRepeat) {
      setError(t('loginView.passwordsDoNotMatch'));
      return;
    }
    setIsSubmitting(true);
    setError(null);
    try {
      await api.changePassword(password, newPassword);
      if (onAuthenticated) onAuthenticated();
      else window.location.reload();
    } catch (err) {
      setError(apiErrorDetail(err) || t('loginView.genericError'));
    } finally {
      setIsSubmitting(false);
    }
  };

  const inputClass = cn(
    "w-full h-11 rounded-md focus-visible:ring-2 focus-visible:border-transparent",
    isDark
      ? "bg-ds-zinc-950 border-ds-zinc-700 text-ds-zinc-100 placeholder:text-ds-zinc-600 focus-visible:ring-ds-zinc-400"
      : "bg-ds-white border-ds-zinc-300 text-ds-zinc-900 placeholder:text-ds-zinc-400 focus-visible:ring-ds-zinc-500",
  );

  return (
    <div className={cn(
      "relative min-h-screen w-screen flex font-sans overflow-hidden",
      isDark ? "bg-ds-zinc-950 text-ds-zinc-200" : "bg-ds-zinc-50 text-ds-zinc-900",
    )}>
      <div className="absolute inset-x-0 top-0 h-1 z-20 codena-brand-gradient" />
      <LoginBrandPanel theme={theme} className="hidden lg:flex lg:w-[54%] xl:w-[56%] shrink-0" />
      <div className="relative flex-1 flex items-center justify-center p-6 sm:p-12 codena-canvas">
      <div className="relative z-10 w-full max-w-[420px] space-y-10">

        <div className="flex lg:hidden flex-col items-center justify-center gap-4 select-none">
          <CodenaLogo gradient className="text-[3.75rem]" />
          {hasCustomerIdentity(branding) && <CustomerLogo surface={isDark ? 'dark' : 'light'} boxClassName="h-8 max-w-[180px]" />}
        </div>

        {/* Login Card */}
        <motion.div
          initial={{ opacity: 0, y: 15 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.35, delay: 0.05, ease: "easeOut" }}
          className={cn(
            "relative border-t-2 p-7 sm:p-9 space-y-7",
            isDark
              ? "border-ds-zinc-700 bg-ds-zinc-950 shadow-[10px_10px_0_rgb(var(--ds-neutral-800))]"
              : "border-ds-zinc-300 bg-ds-white shadow-[10px_10px_0_rgb(var(--ds-neutral-200))]",
          )}
        >
          <div className={cn("space-y-2 border-b pb-6", isDark ? "border-ds-zinc-800" : "border-ds-zinc-200")}>
            <h2 className={cn(
              "text-3xl font-heading font-semibold tracking-[-0.035em]",
              isDark ? "text-ds-zinc-100" : "text-ds-zinc-900",
            )}>
              {mustChangePassword ? t('loginView.changeTitle') : t('loginView.title')}
            </h2>
            <p className={cn("text-sm", isDark ? "text-ds-zinc-500" : "text-ds-zinc-600")}>
              {mustChangePassword ? t('loginView.changeHint') : t('loginView.description')}
            </p>
          </div>

          {mustChangePassword ? (
            <form className="space-y-3" onSubmit={handleChangePassword}>
              <div className="space-y-1.5">
                <label htmlFor="new-password" className={cn("text-[0.6875rem]", isDark ? "text-ds-zinc-400" : "text-ds-zinc-600")}>{t('loginView.newPasswordLabel')}</label>
                <Input
                  id="new-password"
                  type="password"
                  autoComplete="new-password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  className={inputClass}
                />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="new-password-repeat" className={cn("text-[0.6875rem]", isDark ? "text-ds-zinc-400" : "text-ds-zinc-600")}>{t('loginView.newPasswordRepeatLabel')}</label>
                <Input
                  id="new-password-repeat"
                  type="password"
                  autoComplete="new-password"
                  value={newPasswordRepeat}
                  onChange={(e) => setNewPasswordRepeat(e.target.value)}
                  className={inputClass}
                />
              </div>

              {error && <p role="alert" className="text-[0.6875rem] text-ds-red-400">{error}</p>}

              <Button
                type="submit"
                disabled={isSubmitting}
                className={cn(
                  "w-full h-11 rounded-md codena-brand-gradient text-ds-white font-bold border-0 transition-colors duration-150 flex items-center justify-center gap-2 cursor-pointer",
                  "active:scale-[0.98] disabled:opacity-60 disabled:cursor-not-allowed"
                )}
              >
                {isSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
                <span>{t('loginView.changeSubmit')}</span>
              </Button>
            </form>
          ) : (
            <>
            {ssoEnabled && (
              <div className="space-y-3">
                <Button
                  type="button"
                  onClick={handleSsoLogin}
                  className={cn(
                    "w-full h-11 rounded-md font-bold border-0 transition-colors duration-150 flex items-center justify-center gap-2 cursor-pointer",
                    isDark
                      ? "bg-ds-zinc-100 text-ds-zinc-900 hover:bg-ds-zinc-300"
                      : "bg-ds-zinc-900 text-ds-white hover:bg-ds-zinc-700",
                    "active:scale-[0.98]"
                  )}
                >
                  <span>{t('loginView.ssoButton')}</span>
                </Button>
                <div className={cn("flex items-center gap-3 text-[0.6875rem]", isDark ? "text-ds-zinc-500" : "text-ds-zinc-600")}>
                  <div className={cn("h-px flex-1", isDark ? "bg-ds-zinc-800" : "bg-ds-zinc-200")} />
                  <span>{t('loginView.ssoDivider')}</span>
                  <div className={cn("h-px flex-1", isDark ? "bg-ds-zinc-800" : "bg-ds-zinc-200")} />
                </div>
              </div>
            )}
            <form className="space-y-3" onSubmit={handleLogin}>
              <div className="space-y-1.5">
                <label htmlFor="username" className={cn("text-[0.6875rem]", isDark ? "text-ds-zinc-400" : "text-ds-zinc-600")}>{t('loginView.usernameLabel')}</label>
                <Input
                  id="username"
                  type="text"
                  autoComplete="username"
                  autoFocus
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  className={inputClass}
                />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="password" className={cn("text-[0.6875rem]", isDark ? "text-ds-zinc-400" : "text-ds-zinc-600")}>{t('loginView.passwordLabel')}</label>
                <Input
                  id="password"
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className={inputClass}
                />
              </div>

              {error && <p role="alert" className="text-[0.6875rem] text-ds-red-400">{error}</p>}

              <Button
                type="submit"
                disabled={isSubmitting || !username || !password}
                className={cn(
                  "w-full h-11 rounded-md codena-brand-gradient text-ds-white font-bold border-0 transition-colors duration-150 flex items-center justify-center gap-2 cursor-pointer",
                  "active:scale-[0.98] disabled:opacity-60 disabled:cursor-not-allowed"
                )}
              >
                {isSubmitting && <Loader2 className="w-4 h-4 animate-spin" />}
                <span>{isSubmitting ? t('loginView.submitting') : t('loginView.submit')}</span>
                {!isSubmitting && <ArrowRight className="w-4 h-4 transition-transform duration-200 group-hover:translate-x-1" />}
              </Button>
            </form>
            </>
          )}
        </motion.div>

        {branding.login_notice && (
          <p className={cn("text-xs leading-relaxed whitespace-pre-line", isDark ? "text-ds-zinc-400" : "text-ds-zinc-600")}>
            {branding.login_notice}
          </p>
        )}
      </div>
      {legalLinks.length > 0 && (
        <nav className={cn("absolute bottom-5 inset-x-0 flex justify-center gap-5 text-[0.6875rem]", isDark ? "text-ds-zinc-500" : "text-ds-zinc-600")}>
          {legalLinks.map((link) => (
            <a key={link.label} href={link.href} target="_blank" rel="noopener noreferrer" className="hover:underline underline-offset-2">
              {link.label}
            </a>
          ))}
        </nav>
      )}
      </div>
    </div>
  );
};
