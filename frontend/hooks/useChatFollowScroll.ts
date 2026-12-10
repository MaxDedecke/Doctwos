import { useCallback, useEffect, useRef, useState, type RefObject } from 'react';
import { chatScrollTarget, chatSpacerHeight, FOLLOW_THRESHOLD_PX } from '@/lib/chatReveal';

/** Tasten, mit denen jemand nach oben liest; sie beenden das Mitscrollen sofort. */
const READ_UP_KEYS = new Set(['ArrowUp', 'PageUp', 'Home']);

/**
 * Mitscrollen im Chat, wie man es von Claude oder Gemini kennt:
 * - Folgt wachsendem Inhalt nur, solange man unten ist, und nie weiter, als dass der Anker (das
 *   Element mit `data-chat-anchor`, die letzte Frage) oben im Bild bleibt.
 * - Jede eigene Bewegung nach oben (Mausrad, Wischen, Pfeil/Bild hoch, Ziehen am Scrollbalken)
 *   beendet das Folgen sofort, auch wenn man noch fast unten steht. Wer selbst wieder ganz nach
 *   unten scrollt oder `scrollToLatest` nutzt, folgt wieder.
 * - `pinLatest`: Die letzte Frage wurde hier gestellt. Ein Platzhalter (`data-chat-spacer`) hält
 *   darunter so viel Raum frei, dass die Frage gleich oben steht und die Antwort darunter wächst.
 * Eine neue Nachricht holt den Chat wieder nach unten. ``following`` sagt, ob man unten ist.
 */
export function useChatFollowScroll(contentRef: RefObject<HTMLElement | null>, messageCount: number, pinLatest = false) {
  const followingRef = useRef(true);
  const followRef = useRef<() => void>(() => {});
  const viewportRef = useRef<HTMLElement | null>(null);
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
    const offsetTop = (element: HTMLElement) =>
      element.getBoundingClientRect().top - viewport.getBoundingClientRect().top + viewport.scrollTop;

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
      const target = chatScrollTarget({
        scrollTop: viewport.scrollTop,
        scrollHeight: viewport.scrollHeight,
        clientHeight: viewport.clientHeight,
        anchorTop: anchor ? offsetTop(anchor) : null,
        following: followingRef.current,
      });
      if (target == null) return;
      programmaticTop = target;
      viewport.scrollTop = target;
    };
    const stopFollowing = () => {
      if (!followingRef.current) return;
      followingRef.current = false;
      setFollowing(false);
    };
    const onScroll = () => {
      if (programmaticTop != null && Math.abs(viewport.scrollTop - programmaticTop) <= 2) {
        programmaticTop = null;
        setFollowing(followingRef.current);
        return;
      }
      programmaticTop = null;
      followingRef.current = viewport.scrollHeight - viewport.clientHeight - viewport.scrollTop <= FOLLOW_THRESHOLD_PX;
      setFollowing(followingRef.current);
    };
    const onWheel = (event: WheelEvent) => { if (event.deltaY < 0) stopFollowing(); };
    let touchY: number | null = null;
    const onTouchStart = (event: TouchEvent) => { touchY = event.touches[0]?.clientY ?? null; };
    // Finger nach unten ziehen heißt nach oben lesen.
    const onTouchMove = (event: TouchEvent) => {
      const y = event.touches[0]?.clientY;
      if (touchY != null && y != null && y > touchY + 4) stopFollowing();
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (READ_UP_KEYS.has(event.key) || (event.key === ' ' && event.shiftKey)) stopFollowing();
    };
    // Der Scrollbalken liegt neben dem Viewport in der Wurzel der ScrollArea.
    const root = viewport.parentElement;
    const onPointerDown = (event: PointerEvent) => {
      if (event.target instanceof Node && !viewport.contains(event.target)) stopFollowing();
    };

    followRef.current = follow;
    viewport.addEventListener('scroll', onScroll, { passive: true });
    viewport.addEventListener('wheel', onWheel, { passive: true });
    viewport.addEventListener('touchstart', onTouchStart, { passive: true });
    viewport.addEventListener('touchmove', onTouchMove, { passive: true });
    viewport.addEventListener('keydown', onKeyDown);
    root?.addEventListener('pointerdown', onPointerDown);
    const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(follow) : null;
    observer?.observe(content);
    observer?.observe(viewport);
    return () => {
      viewport.removeEventListener('scroll', onScroll);
      viewport.removeEventListener('wheel', onWheel);
      viewport.removeEventListener('touchstart', onTouchStart);
      viewport.removeEventListener('touchmove', onTouchMove);
      viewport.removeEventListener('keydown', onKeyDown);
      root?.removeEventListener('pointerdown', onPointerDown);
      observer?.disconnect();
    };
  }, [contentRef]);

  const previousCount = useRef(messageCount);
  useEffect(() => {
    if (messageCount > previousCount.current) {
      followingRef.current = true;
      setFollowing(true);
    }
    followRef.current();
    previousCount.current = messageCount;
  }, [messageCount, pinLatest]);

  const scrollToLatest = useCallback(() => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    followingRef.current = true;
    setFollowing(true);
    viewport.scrollTo({ top: viewport.scrollHeight, behavior: 'smooth' });
  }, []);
  return { following, scrollToLatest };
}
