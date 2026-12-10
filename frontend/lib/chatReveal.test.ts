import { describe, expect, it } from 'vitest';
import { chatScrollTarget, nextRevealLength, REVEAL_MAX_SECONDS, chatSpacerHeight } from './chatReveal';

describe('nextRevealLength', () => {
  it('reveals up to the end of a word, never mid-word', () => {
    const text = 'Das Programm ruft COBSWAIT auf.';
    const next = nextRevealLength(0, text, 10);
    expect(next).toBeGreaterThan(0);
    expect(next === text.length || /\s/.test(text[next])).toBe(true);
  });

  it('catches up with a long answer within the maximum time', () => {
    const text = 'wort '.repeat(4000);
    let shown = 0;
    let elapsed = 0;
    while (shown < text.length && elapsed < 10_000) {
      shown = nextRevealLength(shown, text, 16);
      elapsed += 16;
    }
    expect(shown).toBe(text.length);
    expect(elapsed).toBeLessThanOrEqual(REVEAL_MAX_SECONDS * 1000 + 100);
  });

  it('shows everything when nothing is outstanding', () => {
    expect(nextRevealLength(12, 'kurzer Text', 16)).toBe(11);
  });
});

describe('chatScrollTarget', () => {
  const view = { scrollTop: 0, scrollHeight: 3000, clientHeight: 600 };

  it('follows to the bottom but stops once the answer start reaches the top', () => {
    expect(chatScrollTarget({ ...view, anchorTop: 2000, following: true })).toBe(1988);
    expect(chatScrollTarget({ ...view, anchorTop: 200, following: true })).toBe(188);
    expect(chatScrollTarget({ ...view, scrollTop: 188, anchorTop: 200, following: true })).toBeNull();
  });

  it('stays put when the reader scrolled away or the target lies above', () => {
    expect(chatScrollTarget({ ...view, anchorTop: 2000, following: false })).toBeNull();
    expect(chatScrollTarget({ ...view, scrollTop: 2400, anchorTop: 2000, following: true })).toBeNull();
  });

  it('bleibt am Ende, wer selbst über die Frage hinaus nach unten gelesen hat (live mitlesen)', () => {
    expect(chatScrollTarget({ ...view, scrollTop: 2300, anchorTop: 200, following: true })).toBe(2400);
  });

  it('goes to the bottom without an anchor', () => {
    expect(chatScrollTarget({ ...view, anchorTop: null, following: true })).toBe(2400);
  });
});

describe('chatScrollTarget beim Anheften', () => {
  it('holt die gerade gestellte Frage zurück, wenn sie knapp über den Rand rutscht', () => {
    const base = { scrollTop: 225, scrollHeight: 730, clientHeight: 505, anchorTop: 228, following: true };
    expect(chatScrollTarget({ ...base, pinned: true })).toBe(216);
    expect(chatScrollTarget(base)).toBeNull();
  });

  it('reißt nicht hoch, wer selbst weit unten in einer langen Antwort liest', () => {
    expect(chatScrollTarget({ scrollTop: 1400, scrollHeight: 1905, clientHeight: 505, anchorTop: 228, following: true, pinned: true })).toBeNull();
  });
});

describe('chatSpacerHeight', () => {
  it('hält so viel Platz frei, dass die neue Frage oben stehen kann', () => {
    // Fenster 600, Frage bei 1000, Platzhalter direkt 80 darunter, 40 Rand danach.
    const height = chatSpacerHeight({ clientHeight: 600, anchorTop: 1000, spacerTop: 1080, trailing: 40 });
    const scrollHeight = 1080 + height + 40;
    expect(scrollHeight - 600).toBe(1000 - 12);
  });

  it('braucht keinen Platz mehr, sobald die Antwort das Fenster füllt', () => {
    expect(chatSpacerHeight({ clientHeight: 600, anchorTop: 1000, spacerTop: 1900, trailing: 40 })).toBe(0);
  });
});
