/**
 * Springt in der Webansicht zur zitierten Stelle.
 *
 * Reihenfolge: Anker-ID aus der Adresse → Text der zitierten Zeile innerhalb des Abschnitts → Abschnittsüberschrift
 * → Text der Zeile irgendwo auf der Seite. Überschrift und Zeilentext liefert der Index
 * (backend/services/web_documents/locate.py); Anker-IDs der Quelle braucht es dafür nicht.
 */
export interface WebLocator {
  anchor?: string | null;
  section?: string | null;
  excerpt?: string | null;
}

export const WEB_LOCATE_CLASS = 'codena-located';

// Läuft im abgeschotteten iframe; dieselbe Normalisierung wie useDocumentLocator.
const LOCATE_SCRIPT = `(()=>{const norm=s=>(s||'').normalize('NFKC').toLowerCase().replace(/[^\\p{L}\\p{N}]+/gu,' ').trim();
const byId=()=>{if(!L.anchor)return null;let id=L.anchor;try{id=decodeURIComponent(id)}catch(e){}return document.getElementById(id)||document.getElementsByName(id)[0]||null};
const heading=()=>{if(!L.section)return null;const s=norm(L.section);if(!s)return null;const h=Array.from(document.querySelectorAll('main h1,main h2,main h3,main h4,main h5,main h6'));return h.find(e=>norm(e.textContent)===s)||h.find(e=>norm(e.textContent).includes(s))||null};
const blocks=()=>{if(!L.excerpt)return[];const x=norm(L.excerpt).slice(0,120);if(!x)return[];return Array.from(document.querySelectorAll('main p,main li,main td,main th,main pre,main blockquote,main dd,main dt')).filter(e=>norm(e.textContent).includes(x))};
const find=()=>{const id=byId();if(id)return id;const h=heading();const hits=blocks();const after=h?hits.find(e=>h.compareDocumentPosition(e)&Node.DOCUMENT_POSITION_FOLLOWING):null;return after||h||hits[0]||null};
let done=false;const jump=()=>{const t=find();if(!t)return;t.scrollIntoView({block:done?'nearest':'center'});if(!done){t.classList.add('${WEB_LOCATE_CLASS}');done=true}};
requestAnimationFrame(jump);window.addEventListener('load',jump,{once:true})})();`;

const LOCATE_STYLE = `.${WEB_LOCATE_CLASS}{outline:2px solid #f59e0b;outline-offset:3px;border-radius:4px;animation:codena-locate 2.4s ease-out}
@keyframes codena-locate{0%{background:rgba(245,158,11,.28)}100%{background:transparent}}`;

function cleaned(locator: WebLocator | string | null | undefined): WebLocator {
  const value = typeof locator === 'string' ? { anchor: locator } : (locator ?? {});
  return {
    anchor: value.anchor?.replace(/^#/, '') || null,
    section: value.section?.trim() || null,
    excerpt: value.excerpt?.trim() || null,
  };
}

export function addWebLocatorScroll(html: string, locator: WebLocator | string | null | undefined) {
  const target = cleaned(locator);
  if (!target.anchor && !target.section && !target.excerpt) return html;
  // "<" wird maskiert, damit kein Wert das Skript beenden kann.
  const data = JSON.stringify(target).replace(/</g, '\\u003c');
  const injected = `<style>${LOCATE_STYLE}</style><script>const L=${data};${LOCATE_SCRIPT}</script>`;
  return /<\/body\s*>/i.test(html)
    ? html.replace(/<\/body\s*>/i, `${injected}</body>`)
    : `${html}${injected}`;
}
