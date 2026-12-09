import axios, { AxiosError } from 'axios';
import { api } from './api';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LICENSE_LOCKED_CODE, LICENSE_LOCKED_EVENT } from '@/lib/license';

afterEach(() => {
  vi.unstubAllGlobals();
});

describe('api.fetch', () => {
  it('forwards native responses and includes session cookies', async () => {
    const response = new Response('ok', { status: 200 });
    const fetchMock = vi.fn().mockResolvedValue(response);
    vi.stubGlobal('fetch', fetchMock);

    await expect(api.fetch('/download')).resolves.toBe(response);
    expect(fetchMock).toHaveBeenCalledWith('/download', { credentials: 'include' });
  });

  it('notifies the application when a native request receives 401', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(null, { status: 401 })));
    const unauthorized = vi.fn();
    window.addEventListener('codena:unauthorized', unauthorized);

    await api.fetch('/stream');

    expect(unauthorized).toHaveBeenCalledOnce();
    window.removeEventListener('codena:unauthorized', unauthorized);
  });
});

describe('session and license events', () => {
  const adapter = axios.defaults.adapter;

  afterEach(() => {
    axios.defaults.adapter = adapter;
  });

  function respondWith(status: number, data: unknown) {
    axios.defaults.adapter = async (config) => {
      const response = { data, status, statusText: '', headers: { 'x-trace-id': 't-1' }, config };
      if (status >= 400) {
        throw new AxiosError('fail', String(status), config, null, response as never);
      }
      return response as never;
    };
  }

  function listen(name: string) {
    const seen: unknown[] = [];
    const handler = (event: Event) => seen.push((event as CustomEvent).detail ?? true);
    window.addEventListener(name, handler);
    return { seen, stop: () => window.removeEventListener(name, handler) };
  }

  it('signals an expired session from any axios call and still rejects', async () => {
    respondWith(401, {});
    const unauthorized = listen('codena:unauthorized');
    await expect(api.getProjects()).rejects.toBeInstanceOf(AxiosError);
    expect(unauthorized.seen).toHaveLength(1);
    unauthorized.stop();
  });

  it('signals a license lock only for the license error code', async () => {
    const locked = listen(LICENSE_LOCKED_EVENT);
    respondWith(403, { code: LICENSE_LOCKED_CODE, license: { status: 'expired' } });
    await expect(api.getProjects()).rejects.toBeInstanceOf(AxiosError);
    respondWith(403, { detail: 'Kein Zugriff' });
    await expect(api.getProjects()).rejects.toBeInstanceOf(AxiosError);
    expect(locked.seen).toEqual([{ status: 'expired' }]);
    locked.stop();
  });

  it('signals a license lock from native downloads as well', async () => {
    const locked = listen(LICENSE_LOCKED_EVENT);
    const body = JSON.stringify({ code: LICENSE_LOCKED_CODE, license: { status: 'expired' } });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body, { status: 403 })));
    await api.fetch('/download');
    await vi.waitFor(() => expect(locked.seen).toHaveLength(1));
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('kein json', { status: 403 })));
    await api.fetch('/download');
    await new Promise(resolve => setTimeout(resolve, 0));
    expect(locked.seen).toHaveLength(1);
    locked.stop();
  });

  it('encodes user-provided path segments', async () => {
    let url = '';
    axios.defaults.adapter = async (config) => {
      url = config.url ?? '';
      return { data: {}, status: 200, statusText: '', headers: {}, config } as never;
    };
    await api.getSourceFilterValues(3, 'assignee/../admin', 'x');
    expect(url).toContain('/filter-values/assignee%2F..%2Fadmin');
  });
});
