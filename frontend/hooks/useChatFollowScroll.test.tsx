import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { useChatFollowScroll } from './useChatFollowScroll';

function mountStream() {
  const viewport = document.createElement('div');
  viewport.setAttribute('data-radix-scroll-area-viewport', '');
  const content = document.createElement('div');
  content.innerHTML = '<div data-chat-anchor="true"></div><div data-chat-spacer=""></div>';
  viewport.appendChild(content);
  document.body.appendChild(viewport);
  return { viewport, ref: { current: content } };
}

describe('useChatFollowScroll', () => {
  afterEach(() => { document.body.innerHTML = ''; });

  it('beendet das Mitscrollen sofort, wenn man mit dem Mausrad nach oben liest', () => {
    const { viewport, ref } = mountStream();
    const { result } = renderHook(() => useChatFollowScroll(ref, 2));
    expect(result.current.following).toBe(true);
    act(() => { viewport.dispatchEvent(new WheelEvent('wheel', { deltaY: 40 })); });
    expect(result.current.following).toBe(true);
    act(() => { viewport.dispatchEvent(new WheelEvent('wheel', { deltaY: -40 })); });
    expect(result.current.following).toBe(false);
  });

  it('beendet es bei jedem Scrollen nach oben, nicht aber am Ende klemmend', () => {
    const { viewport, ref } = mountStream();
    let height = 2000;
    Object.defineProperty(viewport, 'scrollHeight', { configurable: true, get: () => height });
    Object.defineProperty(viewport, 'clientHeight', { configurable: true, get: () => 500 });
    const { result } = renderHook(() => useChatFollowScroll(ref, 2));
    act(() => { viewport.scrollTop = 1500; viewport.dispatchEvent(new Event('scroll')); });
    expect(result.current.following).toBe(true);
    // Inhalt schrumpft, der Browser klemmt am Ende: kein Wegscrollen.
    act(() => { height = 1900; viewport.scrollTop = 1400; viewport.dispatchEvent(new Event('scroll')); });
    expect(result.current.following).toBe(true);
    // 40 px nach oben (Taste, Scrollbalken): sofort aus, obwohl noch fast unten.
    act(() => { viewport.scrollTop = 1360; viewport.dispatchEvent(new Event('scroll')); });
    expect(result.current.following).toBe(false);
  });

  it('beendet es auch mit Bild nach oben (nicht im Eingabefeld) und folgt nach einer neuen Nachricht wieder', () => {
    const { viewport, ref } = mountStream();
    const { result, rerender } = renderHook(({ count }) => useChatFollowScroll(ref, count), { initialProps: { count: 2 } });
    const textarea = document.body.appendChild(document.createElement('textarea'));
    act(() => { textarea.dispatchEvent(new KeyboardEvent('keydown', { key: 'PageUp', bubbles: true })); });
    expect(result.current.following).toBe(true);
    act(() => { document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'PageUp', bubbles: true })); });
    expect(result.current.following).toBe(false);
    rerender({ count: 3 });
    expect(result.current.following).toBe(true);
  });
});
