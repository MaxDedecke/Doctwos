import { axiosResponse } from '@/test/http';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

const apiMocks = vi.hoisted(() => ({
  getLicenseStatus: vi.fn(),
  putLicense: vi.fn(),
}));
vi.mock('@/app/services/api', () => ({ API_URL: 'http://api.test', api: apiMocks }));
vi.mock('@/lib/i18n/LanguageContext', () => ({ useLanguage: () => ({ language: 'de', t: (key: string) => key }) }));

import { LICENSE_LOCKED_EVENT, type LicenseStatus } from '@/lib/license';
import type { User } from '@/types/domain';
import { LicenseGate } from './LicenseGate';

const base: LicenseStatus = {
  state: 'valid', mode: 'full', required: true, message: '', customer: 'Test GmbH', kind: 'trial',
  valid_until: '2026-12-31', locks_at: '2027-01-08T00:00:00+00:00', days_left: 30,
};
const admin = { id: 1, username: 'admin', is_admin: true } as User;
const member = { id: 2, username: 'user', is_admin: false } as User;

function renderGate(user: User = admin) {
  return render(
    <LicenseGate currentUser={user} theme="dark" onLogout={() => undefined}>
      <div>App-Inhalt</div>
    </LicenseGate>,
  );
}

describe('LicenseGate', () => {
  afterEach(() => {
    vi.clearAllMocks();
    window.sessionStorage.clear();
  });

  it('shows the app without a notice while the license is valid', async () => {
    apiMocks.getLicenseStatus.mockResolvedValue(axiosResponse(base));
    renderGate();
    await waitFor(() => expect(apiMocks.getLicenseStatus).toHaveBeenCalled());
    expect(screen.getByText('App-Inhalt')).toBeTruthy();
    expect(screen.queryByTestId('license-notice')).toBeNull();
  });

  it('warns before expiry and lets the notice be hidden', async () => {
    apiMocks.getLicenseStatus.mockResolvedValue(axiosResponse({ ...base, state: 'expiring', message: 'Die Lizenz läuft am 31.12.2026 ab.', days_left: 10 }));
    renderGate();
    expect(await screen.findByText('Die Lizenz läuft am 31.12.2026 ab.')).toBeTruthy();
    fireEvent.click(screen.getByLabelText('license.notice.dismiss'));
    expect(screen.queryByTestId('license-notice')).toBeNull();
    expect(screen.getByText('App-Inhalt')).toBeTruthy();
  });

  it('keeps the grace notice visible', async () => {
    apiMocks.getLicenseStatus.mockResolvedValue(axiosResponse({ ...base, state: 'grace', message: 'Abgelaufen.', days_left: 3 }));
    renderGate();
    expect(await screen.findByTestId('license-notice')).toBeTruthy();
    expect(screen.queryByLabelText('license.notice.dismiss')).toBeNull();
  });

  it('replaces the app with the lock screen and offers admins the upload', async () => {
    apiMocks.getLicenseStatus.mockResolvedValue(axiosResponse({ ...base, state: 'expired', mode: 'locked', message: 'Gesperrt.' }));
    renderGate();
    expect(await screen.findByTestId('license-lock-screen')).toBeTruthy();
    expect(screen.queryByText('App-Inhalt')).toBeNull();
    expect(screen.getByText('license.upload.button')).toBeTruthy();
  });

  it('shows members the lock screen without upload', async () => {
    apiMocks.getLicenseStatus.mockResolvedValue(axiosResponse({ ...base, state: 'expired', mode: 'locked', message: 'Gesperrt.' }));
    renderGate(member);
    expect(await screen.findByText('license.lock.userHint')).toBeTruthy();
    expect(screen.queryByText('license.upload.button')).toBeNull();
  });

  it('locks as soon as an API call reports the license lock', async () => {
    apiMocks.getLicenseStatus.mockResolvedValue(axiosResponse(base));
    renderGate();
    await waitFor(() => expect(apiMocks.getLicenseStatus).toHaveBeenCalled());
    act(() => {
      window.dispatchEvent(new CustomEvent(LICENSE_LOCKED_EVENT, { detail: { ...base, state: 'missing', mode: 'locked', message: 'Keine Lizenz.' } }));
    });
    expect(await screen.findByTestId('license-lock-screen')).toBeTruthy();
  });
});
