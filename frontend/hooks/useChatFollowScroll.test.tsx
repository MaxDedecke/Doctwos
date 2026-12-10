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

  it('beendet es auch mit Bild nach oben und folgt nach einer neuen Nachricht wieder', () => {
    const { viewport, ref } = mountStream();
    const { result, rerender } = renderHook(({ count }) => useChatFollowScroll(ref, count), { initialProps: { count: 2 } });
    act(() => { viewport.dispatchEvent(new KeyboardEvent('keydown', { key: 'PageUp' })); });
    expect(result.current.following).toBe(false);
    rerender({ count: 3 });
    expect(result.current.following).toBe(true);
  });
});
