/**
 * Prozeduraler Avatar: aus einem stabilen Schlüssel (Benutzername) entsteht ein symmetrisches
 * 5×5-Muster mit eigenem Farbton. Gleicher Schlüssel, gleiches Bild – ohne Bilddatei und ohne Server.
 */

export const AVATAR_GRID = 5;

/** Schlüssel einer Person: gespeicherter `avatar_seed`, ältere Antworten ohne das Feld fallen auf den Benutzernamen zurück. */
export function avatarSeedOf(user: { avatar_seed?: string | null; username?: string | null } | null | undefined): string {
  return user?.avatar_seed || user?.username || 'local';
}

/** FNV-1a (32 Bit): klein, schnell und gut genug gestreut für ein Muster. */
function fnv1a(text: string): number {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return hash >>> 0;
}

export interface AvatarPattern {
  hue: number;
  /** Gefüllte Zellen als [Spalte, Zeile]; links und rechts gespiegelt. */
  cells: Array<[number, number]>;
}

export function avatarPattern(seed: string): AvatarPattern {
  const key = seed.trim().toLowerCase() || '?';
  const hash = fnv1a(key);
  // Zweiter, unabhängiger Wert für das Muster, damit Farbton und Muster nicht zusammenhängen.
  const bits = fnv1a(`${key}#cells`);
  const half = Math.ceil(AVATAR_GRID / 2);
  let on: boolean[] = [];
  for (let i = 0; i < half * AVATAR_GRID; i++) on.push(((bits >>> i) & 1) === 1);
  const filled = on.filter(Boolean).length;
  // Fast leere oder fast volle Muster sehen nicht nach Muster aus: dann umkehren.
  if (filled < 4 || filled > half * AVATAR_GRID - 3) on = on.map(value => !value);

  const cells: Array<[number, number]> = [];
  for (let row = 0; row < AVATAR_GRID; row++) {
    for (let col = 0; col < half; col++) {
      if (!on[row * half + col]) continue;
      cells.push([col, row]);
      const mirror = AVATAR_GRID - 1 - col;
      if (mirror !== col) cells.push([mirror, row]);
    }
  }
  return { hue: hash % 360, cells };
}
