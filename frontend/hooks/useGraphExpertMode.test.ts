import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useGraphExpertMode } from './useGraphExpertMode';

afterEach(() => localStorage.clear());

it('requests isolated nodes and files instead of groups only in expert mode, and remembers the choice', () => {
  const { result } = renderHook(() => useGraphExpertMode());
  const params = new URLSearchParams({ status: 'approved' });
  result.current.addExpertParams(params);
  expect(params.toString()).toBe('status=approved');

  const apply = vi.fn((on: boolean) => {
    // Das Neuladen läuft im selben Schritt: der Ref ist schon umgestellt.
    const next = new URLSearchParams();
    result.current.addExpertParams(next);
    expect(next.get('include_isolated')).toBe(on ? 'true' : null);
  });
  act(() => result.current.toggleExpert(apply));
  expect(apply).toHaveBeenCalledWith(true);
  expect(result.current.expert).toBe(true);
  const expertParams = new URLSearchParams();
  result.current.addExpertParams(expertParams);
  expect(expertParams.toString()).toBe('include_isolated=true&group=false');
  expect(renderHook(() => useGraphExpertMode()).result.current.expert).toBe(true);

  act(() => result.current.toggleExpert(apply));
  expect(result.current.expert).toBe(false);
});
