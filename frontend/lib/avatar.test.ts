import { describe, expect, it } from 'vitest';
import { AVATAR_GRID, avatarPattern, avatarSeedOf } from './avatar';

describe('avatarPattern', () => {
  it('liefert für denselben Benutzer immer dasselbe Muster, unabhängig von Groß-/Kleinschreibung', () => {
    expect(avatarPattern('admin')).toEqual(avatarPattern('admin'));
    expect(avatarPattern(' Admin ')).toEqual(avatarPattern('admin'));
  });

  it('unterscheidet Benutzer in Farbe oder Muster', () => {
    const names = ['admin', 'm.dedecke', 'eval-nonadmin', 'gitlab-abnahme', 'jdoe', 'a.schmidt', 'k.weber', 'local'];
    const keys = new Set(names.map(name => JSON.stringify(avatarPattern(name))));
    expect(keys.size).toBe(names.length);
  });

  it('ist links-rechts-symmetrisch, bleibt im Raster und ist weder leer noch voll', () => {
    for (const name of ['admin', 'x', '', 'superadmin-8f7c346ef5cc462796b6dd3d09e33680']) {
      const { cells, hue } = avatarPattern(name);
      const set = new Set(cells.map(([x, y]) => `${x},${y}`));
      for (const [x, y] of cells) {
        expect(x).toBeGreaterThanOrEqual(0);
        expect(x).toBeLessThan(AVATAR_GRID);
        expect(y).toBeLessThan(AVATAR_GRID);
        expect(set.has(`${AVATAR_GRID - 1 - x},${y}`)).toBe(true);
      }
      expect(cells.length).toBeGreaterThan(3);
      expect(cells.length).toBeLessThan(AVATAR_GRID * AVATAR_GRID);
      expect(hue).toBeGreaterThanOrEqual(0);
      expect(hue).toBeLessThan(360);
    }
  });
});

describe('avatarSeedOf', () => {
  it('nimmt den gespeicherten Schlüssel und fällt auf den Benutzernamen zurück', () => {
    expect(avatarSeedOf({ avatar_seed: 'alt-name', username: 'neu' })).toBe('alt-name');
    expect(avatarSeedOf({ avatar_seed: null, username: 'bob' })).toBe('bob');
    expect(avatarSeedOf(null)).toBe('local');
  });
});
