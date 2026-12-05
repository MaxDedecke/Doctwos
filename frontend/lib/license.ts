/** Lizenzstatus aus GET /license/status (backend/api/license.py, codena_models/licensing.py). */
export type LicenseState =
  | 'unlicensed' | 'valid' | 'expiring' | 'grace'
  | 'expired' | 'missing' | 'invalid' | 'not_yet_valid' | 'clock_rollback';

export interface LicenseStatus {
  state: LicenseState;
  mode: 'full' | 'locked';
  required: boolean;
  message: string;
  customer: string | null;
  kind: 'trial' | 'full' | null;
  valid_until: string | null;
  locks_at: string | null;
  days_left: number | null;
}

export interface LicenseDetails extends LicenseStatus {
  license_id: string | null;
  issued_at: string | null;
  valid_from: string | null;
  grace_days: number | null;
  installed_at: string | null;
  clock_witness: string | null;
}

/** Ereignis des axios-Interceptors, wenn das Backend wegen der Lizenz sperrt. */
export const LICENSE_LOCKED_EVENT = 'codena:license-locked';
export const LICENSE_LOCKED_CODE = 'license_locked';

export const showsLicenseNotice = (status: LicenseStatus | null): boolean =>
  !!status && (status.state === 'expiring' || status.state === 'grace');

/** Datum ohne Uhrzeit, wie es die Lizenz selbst führt (JJJJ-MM-TT -> TT.MM.JJJJ). */
export function formatLicenseDate(value: string | null, language: string): string {
  if (!value) return '–';
  const day = value.slice(0, 10);
  const [y, m, d] = day.split('-');
  if (!y || !m || !d) return value;
  return language === 'de' ? `${d}.${m}.${y}` : day;
}
