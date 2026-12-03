import { afterEach, expect, it, vi } from 'vitest';
import { WEB_LOCATE_CLASS, addWebLocatorScroll } from './webDocumentLocate';

const PAGE = `<main>
  <h2>Einleitung</h2><p>Allgemeiner Text zur fehlenden Versicherungsnummer</p>
  <h2 id="anker-zwei">Warnung 235008</h2><p>Vorab</p><p>Die Warnung erscheint bei fehlender Versicherungsnummer</p>
  <h2>Warnung 235220</h2><p>Andere Regel</p>
</main>`;

function run(locator: Parameters<typeof addWebLocatorScroll>[1]) {
  const html = addWebLocatorScroll('<body></body>', locator);
  const script = html.match(/<script>([\s\S]*)<\/script>/)?.[1];
  document.body.innerHTML = PAGE;
  const scrolled: Element[] = [];
  Element.prototype.scrollIntoView = function scrollIntoView(this: Element) { scrolled.push(this); };
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation(callback => { callback(0); return 0; });
  new Function(script ?? '')();
  return { scrolled, marked: document.querySelector(`.${WEB_LOCATE_CLASS}`) };
}

afterEach(() => { vi.restoreAllMocks(); document.body.innerHTML = ''; });

it('jumps to the cited line inside its section rather than an earlier similar paragraph', () => {
  const { marked } = run({ section: 'Warnung 235008', excerpt: 'fehlender Versicherungsnummer' });
  expect(marked?.textContent).toBe('Die Warnung erscheint bei fehlender Versicherungsnummer');
});

it('falls back to the section heading, then to the anchor id first when present', () => {
  expect(run({ section: 'warnung 235220' }).marked?.textContent).toBe('Warnung 235220');
  expect(run({ anchor: '#anker-zwei', section: 'Einleitung' }).marked?.id).toBe('anker-zwei');
});

it('leaves the page alone without any usable locator', () => {
  expect(addWebLocatorScroll('<body>Seite</body>', { section: ' ' })).toBe('<body>Seite</body>');
  expect(run({ section: 'Gibt es nicht' }).scrolled).toHaveLength(0);
});

it('keeps locator values from terminating the injected script', () => {
  const html = addWebLocatorScroll('<body>Page</body>', '#</script><script>bad()</script>');
  expect(html.match(/<script>/g)).toHaveLength(1);
  expect(html).toContain('\\u003c/script>');
  expect(html).toMatch(/<\/script><\/body>$/);
});
