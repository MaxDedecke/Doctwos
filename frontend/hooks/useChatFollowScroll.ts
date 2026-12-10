import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { chatScrollTarget, chatSpacerHeight, FOLLOW_THRESHOLD_PX } from '@/lib/chatReveal';

/** Tasten, mit denen jemand nach oben liest; sie beenden das Mitscrollen sofort. */
const READ_UP_KEYS = new Set(['ArrowUp', 'PageUp', 'Home']);

/**
 * Mitscrollen im Chat, wie man es von Claude oder Gemini kennt:
 * - Eine neue Frage rückt nach oben (`pinLatest`: ein Platzhalter `data-chat-spacer` hält darunter
 *   Raum frei), die Antwort wächst darunter, ohne den Blick wegzuziehen.
 * - Wer selbst bis ans Ende scrollt, liest live mit: Der Chat bleibt am Ende (`chatScrollTarget`).
 * - Jede eigene Bewegung nach oben (Mausrad, Wischen, Tasten, Scrollbalken) beendet das sofort;
 *   Mausrad, Wischen und Tasten schon vor dem Scrollen, alles andere am Scrollen nach oben. Zurück ans Ende oder `scrollToLatest` nimmt es wieder auf, eine neue Nachricht auch.
 * ``following`` ist falsch, sobald man nicht mehr folgt oder unter dem Bild noch Text steht.
 */
export function useChatFollowScroll(contentRef: RefObject<HTMLElement | null>, messageCount: number, pinLatest = false) {
  const followingRef = useRef(true);
  const followRef = useRef<() => void>(() => {});
  const viewportRef = useRef<HTMLElement | null>(null);
  const jumpingRef = useRef(false);
  const pinRef = useRef(pinLatest);
  const countRef = useRef(messageCount);
  const [following, setFollowing] = useState(true);
  // Vor den anderen Effekten: Folgen und Platzhalter lesen immer den aktuellen Stand.
  useEffect(() => {
    pinRef.current = pinLatest;
    countRef.current = messageCount;
  });

  useEffect(() => {
    const content = contentRef.current;
    const viewport = content?.closest<HTMLElement>('[data-radix-scroll-area-viewport]');
    if (!content || !viewport) return;
    viewportRef.current = viewport;
    // Ziel des eigenen Scrollens: ein Scroll-Ereignis dorthin stammt nicht vom Leser.
    let programmaticTop: number | null = null;
    let lastTop = viewport.scrollTop;
    // Endlage: Die Einblend-Animation der neuen Nachricht (translateY) zählt nicht mit.
    const slide = (element: HTMLElement) => {
      const transform = getComputedStyle(element).transform;
      if (!transform || transform === 'none' || typeof DOMMatrixReadOnly === 'undefined') return 0;
      return new DOMMatrixReadOnly(transform).m42;
    };
    const offsetTop = (element: HTMLElement) =>
      element.getBoundingClientRect().top - slide(element) - viewport.getBoundingClientRect().top + viewport.scrollTop;
    const distanceToEnd = () => viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop;
    const publish = () => setFollowing(followingRef.current && distanceToEnd() <= FOLLOW_THRESHOLD_PX);

    const fitSpacer = (anchor: HTMLElement | null) => {
      const spacer = content.querySelector<HTMLElement>('[data-chat-spacer]');
      if (!spacer) return;
      const height = pinRef.current && anchor
        ? chatSpacerHeight({
          clientHeight: viewport.clientHeight,
          anchorTop: offsetTop(anchor),
          spacerTop: offsetTop(spacer),
          trailing: viewport.scrollHeight - offsetTop(spacer) - spacer.offsetHeight,
        })
        : 0;
      const value = `${height}px`;
      if (spacer.style.height !== value) spacer.style.height = value;
    };

    const follow = () => {
      // Der leere Start (getippte Überschrift, Karten) bleibt oben stehen, sonst schneidet das Folgen die Überschrift ab.
      if (countRef.current === 0) return;
      const anchor = content.querySelector<HTMLElement>('[data-chat-anchor="true"]');
      fitSpacer(anchor);
      const target = jumpingRef.current ? null : chatScrollTarget({
        scrollTop: viewport.scrollTop,
        scrollHeight: viewport.scrollHeight,
        clientHeight: viewport.clientHeight,
        anchorTop: anchor ? offsetTop(anchor) : null,
        following: followingRef.current,
        pinned: pinRef.current,
      });
      if (target != null) {
        programmaticTop = target;
        viewport.scrollTop = target;
        lastTop = viewport.scrollTop;
      }
      publish();
    };
    const stopFollowing = () => {
      jumpingRef.current = false;
      if (!followingRef.current) return;
      followingRef.current = false;
      publish();
    };
    const onScroll = () => {
      if (jumpingRef.current) {
        lastTop = viewport.scrollTop;
        // Weiches Scrollen zum Ende: Zwischenstände sind kein Wegscrollen, am Ziel geht es live weiter.
        if (distanceToEnd() <= 2) { jumpingRef.current = false; follow(); }
        return;
      }
      const previousTop = lastTop;
      lastTop = viewport.scrollTop;
      if (programmaticTop != null && Math.abs(viewport.scrollTop - programmaticTop) <= 2) {
        programmaticTop = null;
        publish();
        return;
      }
      programmaticTop = null;
      // Nach oben, ohne am Ende zu klemmen (schrumpfender Inhalt): Das war der Leser, gleich womit.
      if (viewport.scrollTop < previousTop - 1 && distanceToEnd() > 1) followingRef.current = false;
      else followingRef.current = distanceToEnd() <= FOLLOW_THRESHOLD_PX;
      publish();
    };
    const onScrollEnd = () => {
      if (!jumpingRef.current) return;
      jumpingRef.current = false;
      follow();
    };
    const onWheel = (event: WheelEvent) => { if (event.deltaY < 0) stopFollowing(); };
    let touchY: number | null = null;
    const onTouchStart = (event: TouchEvent) => { touchY = event.touches[0]?.clientY ?? null; };
    // Finger nach unten ziehen heißt nach oben lesen.
    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches[0]?.clientY;
      if (touchY != null && y != null && y > touchY + 4) stopFollowing();
    };
    // Am Fenster, denn nach einem Klick in den Text liegt der Fokus oft auf `body`; Eingabefelder bleiben außen vor.
    const onKeyDown = (event: KeyboardEvent) => {
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (target?.closest('input, textarea, select, [contenteditable="true"], [role="menu"], [role="listbox"]')) return;
      if (target && !viewport.contains(target) && !target.contains(viewport)) return;
      if (READ_UP_KEYS.has(event.key) || (event.key === ' ' && event.shiftKey)) stopFollowing();
    };
    // Der Scrollbalken liegt neben dem Viewport in der Wurzel der ScrollArea.
    const root = viewport.parentElement;
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !viewport.contains(event.target)) stopFollowing();
    };

    followRef.current = follow;
    viewport.addEventListener('scroll', onScroll, { passive: true });
    viewport.addEventListener('scrollend', onScrollEnd);
    viewport.addEventListener('wheel', onWheel, { passive: true });
    viewport.addEventListener('touchstart', onTouchStart, { passive: true });
    viewport.addEventListener('touchmove', onTouchMove, { passive: true });
    window.addEventListener('keydown', onKeyDown);
    root?.addEventListener('pointerdown', onPointerDown);
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(follow) : null;
    observer?.observe(content);
    observer?.observe(viewport);
    return () => {
      viewport.removeEventListener('scroll', onScroll);
      viewport.removeEventListener('scrollend', onScrollEnd);
      viewport.removeEventListener('wheel', onWheel);
      viewport.removeEventListener('touchstart', onTouchStart);
      viewport.removeEventListener('touchmove', onTouchMove);
      window.removeEventListener('keydown', onKeyDown);
      root?.removeEventListener('pointerdown', onPointerDown);
      observer?.disconnect();
    };
  }, [contentRef]);

  const previousCount = useRef(messageCount);
  useEffect(() => {
    if (messageCount > previousCount.current) {
      followingRef.current = true;
      jumpingRef.current = false;
      setFollowing(true);
    }
    followRef.current();
    previousCount.current = messageCount;
  }, [messageCount, pinLatest]);

  const scrollToLatest = useCallback(() => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    followingRef.current = true;
    jumpingRef.current = true;
    setFollowing(true);
    viewport.scrollTo({ top: viewport.scrollHeight, behavior: 'smooth' });
    // Ohne `scrollend` (Safari) endet der Sprung spätestens hier.
    window.setTimeout(() => {
      if (!jumpingRef.current) return;
      jumpingRef.current = false;
      followRef.current();
    }, 1000);
  }, []);
  return { following, scrollToLatest };
}
