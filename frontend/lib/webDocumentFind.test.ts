import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { WEB_FIND_MESSAGE, WEB_FIND_OPEN_MESSAGE, WEB_FIND_RESULT_MESSAGE, WEB_FIND_SCRIPT } from './webDocumentFind';
import { buildWebDocumentHtml } from './webDocumentHtml';

let posted: Array<Record<string, unknown>> = [];
let listeners: EventListener[] = [];

beforeEach(() => {
  posted = [];
  document.body.innerHTML = '<main><h2>Warnung 235008</h2><p>Die WARNUNG erscheint.</p><details><p>warnung im Anhang</p></details></main>';
  Element.prototype.scrollIntoView = () => {};
  vi.spyOn(window, 'postMessage').mockImplementation((data: unknown) => { posted.push(data as Record<string, unknown>); });
  const add = window.addEventListener.bind(window);
  vi.spyOn(window, 'addEventListener').mockImplementation((type: string, listener: EventListenerOrEventListenerObject, options?: boolean | AddEventListenerOptions) => {
    if (type === 'message') listeners.push(listener as EventListener);
    add(type, listener, options);
  });
  new Function(WEB_FIND_SCRIPT)();
});

afterEach(() => {
  listeners.forEach(listener => window.removeEventListener('message', listener));
  listeners = [];
  vi.restoreAllMocks();
  document.body.innerHTML = '';
});

const find = (query: string, step = 0) => {
  window.dispatchEvent(new MessageEvent('message', { data: { type: WEB_FIND_MESSAGE, query, step }, source: window }));
  return posted.at(-1);
};

it('marks every match case-insensitively, counts them and steps through in a cycle', () => {
  expect(find('warnung')).toEqual({ type: WEB_FIND_RESULT_MESSAGE, count: 3, index: 0 });
  expect(document.querySelectorAll('mark.codena-find')).toHaveLength(3);
  expect(find('warnung', -1)).toMatchObject({ index: 2 });
  expect((document.querySelector('details') as HTMLDetailsElement).open).toBe(true);
  expect(find('warnung', 1)).toMatchObject({ index: 0 });
});

it('removes marks for an empty query and ignores messages from other windows', () => {
  find('warnung');
  expect(find('')).toMatchObject({ count: 0, index: -1 });
  expect(document.body.textContent).toContain('Die WARNUNG erscheint.');
  expect(document.querySelectorAll('mark')).toHaveLength(0);
  const before = posted.length;
  window.dispatchEvent(new MessageEvent('message', { data: { type: WEB_FIND_MESSAGE, query: 'x' }, source: null }));
  expect(posted).toHaveLength(before);
});

it('asks the parent to open the bar on Ctrl+F and is part of every web document', () => {
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'f', ctrlKey: true }));
  expect(posted.at(-1)).toEqual({ type: WEB_FIND_OPEN_MESSAGE });
  const html = buildWebDocumentHtml({ title: 'T', kind: 'page', facts: [], breadcrumbs: [], body_html: '<p>x</p>', comments: [], attachments: [], related: [], extra_css: '' } as never, 'dark', '', { empty: '', comments: () => '', formatDate: value => value });
  expect(html).toContain(WEB_FIND_MESSAGE);
});
