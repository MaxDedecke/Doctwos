/** Passwort-Anmeldung: Fehlermeldungen je Antwort und der erzwungene Passwortwechsel beim ersten Anmelden. */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { AxiosError, AxiosHeaders } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { LoginView } from './LoginView';

const calls = vi.hoisted(() => ({ login: vi.fn(), changePassword: vi.fn() }));
vi.mock('@/app/services/api', async importOriginal => {
  const actual = await importOriginal<typeof import('@/app/services/api')>();
  return { ...actual, api: { ...actual.api, ...calls } };
});
const language = vi.hoisted(() => ({
  t: (key: string, vars?: Record<string, string>) => (vars ? `${key}:${Object.values(vars).join(',')}` : key),
  language: 'de',
}));
vi.mock('@/lib/i18n/LanguageContext', () => ({ useLanguage: () => language }));

function failure(status: number, headers: Record<string, string> = {}, data: unknown = {}) {
  const config = { headers: new AxiosHeaders() };
  return new AxiosError('fail', String(status), config, null, { status, statusText: '', headers, config, data });
}

function signIn(onAuthenticated = vi.fn()) {
  render(<LoginView onAuthenticated={onAuthenticated} />);
  fireEvent.change(screen.getByLabelText('loginView.usernameLabel'), { target: { value: 'max' } });
  fireEvent.change(screen.getByLabelText('loginView.passwordLabel'), { target: { value: 'start-passwort' } });
  fireEvent.submit(screen.getByLabelText('loginView.passwordLabel').closest('form') as HTMLFormElement);
  return onAuthenticated;
}

beforeEach(() => {
  calls.login.mockReset();
  calls.changePassword.mockReset();
});

describe('LoginView password login', () => {
  it('signs in directly when no password change is due', async () => {
    calls.login.mockResolvedValue({ data: { must_change_password: false } });
    const onAuthenticated = signIn();
    await waitFor(() => expect(onAuthenticated).toHaveBeenCalledOnce());
    expect(calls.login).toHaveBeenCalledWith('max', 'start-passwort');
  });

  it.each([
    [failure(401), 'loginView.invalidCredentials'],
    [failure(423, { 'retry-after': '61' }), 'loginView.lockedFor:2'],
    [failure(423), 'loginView.locked'],
    [failure(500), 'loginView.genericError'],
    [new Error('offline'), 'loginView.genericError'],
  ])('explains a failed login (%#)', async (error, message) => {
    calls.login.mockRejectedValue(error);
    const onAuthenticated = signIn();
    expect(await screen.findByText(message)).toBeTruthy();
    expect(onAuthenticated).not.toHaveBeenCalled();
  });

  it('requires a long, repeated new password before finishing the first login', async () => {
    calls.login.mockResolvedValue({ data: { must_change_password: true } });
    calls.changePassword.mockRejectedValueOnce(failure(400, {}, { detail: 'Passwort zu schwach' })).mockResolvedValue({});
    const onAuthenticated = signIn();
    const first = await screen.findByLabelText('loginView.newPasswordLabel');
    const repeat = screen.getByLabelText('loginView.newPasswordRepeatLabel');
    const submit = () => fireEvent.submit(first.closest('form') as HTMLFormElement);

    fireEvent.change(first, { target: { value: 'kurz' } });
    submit();
    expect(await screen.findByText('loginView.passwordTooShort')).toBeTruthy();
    fireEvent.change(first, { target: { value: 'lang-genug-1234' } });
    fireEvent.change(repeat, { target: { value: 'lang-genug-9999' } });
    submit();
    expect(await screen.findByText('loginView.passwordsDoNotMatch')).toBeTruthy();
    fireEvent.change(repeat, { target: { value: 'lang-genug-1234' } });
    submit();
    expect(await screen.findByText('Passwort zu schwach')).toBeTruthy();
    submit();
    await waitFor(() => expect(onAuthenticated).toHaveBeenCalledOnce());
    expect(calls.changePassword).toHaveBeenLastCalledWith('start-passwort', 'lang-genug-1234');
  });
});
