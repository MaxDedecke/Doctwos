/**
 * Suche in der Webansicht (DRV S.44): Das iframe ist abgeschottet; die Leiste spricht nur per Nachricht mit ihm.
 *
 * Eltern → iframe: {type: FIND, query, step}. Neuer Suchtext markiert alle Treffer und springt zum ersten,
 * gleicher Text mit step ±1 springt weiter. iframe → Eltern: {type: FIND_RESULT, count, index} und bei Strg+F
 * im Dokument {type: FIND_OPEN}.
 */
export const WEB_FIND_MESSAGE = 'codena-web-find';
export const WEB_FIND_RESULT_MESSAGE = 'codena-web-find-result';
export const WEB_FIND_OPEN_MESSAGE = 'codena-web-find-open';

const HIT = 'codena-find';
const ACTIVE = 'codena-find-active';

export const WEB_FIND_STYLE = `mark.${HIT}{background:rgba(250,204,21,.45);color:inherit;border-radius:2px}
mark.${HIT}.${ACTIVE}{background:#f59e0b;color:#000;outline:2px solid #f59e0b}`;

// Läuft im iframe. Groß-/Kleinschreibung zählt nicht; Textknoten, deren Länge sich beim Kleinschreiben ändert, fallen aus.
export const WEB_FIND_SCRIPT = `(()=>{let hits=[],cur=-1,last='';
const clear=()=>{document.querySelectorAll('mark.${HIT}').forEach(m=>{const p=m.parentNode;p.replaceChild(document.createTextNode(m.textContent),m);p.normalize()});hits=[];cur=-1};
const mark=q=>{clear();if(!q)return;const w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT,{acceptNode:n=>/^(SCRIPT|STYLE)$/.test(n.parentNode&&n.parentNode.nodeName)?2:1});const nodes=[];while(w.nextNode())nodes.push(w.currentNode);
for(const n of nodes){const t=n.nodeValue,l=t.toLowerCase();if(l.length!==t.length)continue;let i=l.indexOf(q);if(i<0)continue;const f=document.createDocumentFragment();let s=0;
while(i>=0){f.appendChild(document.createTextNode(t.slice(s,i)));const m=document.createElement('mark');m.className='${HIT}';m.textContent=t.slice(i,i+q.length);f.appendChild(m);hits.push(m);s=i+q.length;i=l.indexOf(q,s)}
f.appendChild(document.createTextNode(t.slice(s)));n.parentNode.replaceChild(f,n)}};
const go=d=>{if(!hits.length){cur=-1;return}if(cur>=0)hits[cur].classList.remove('${ACTIVE}');cur=(cur+d+hits.length)%hits.length;const h=hits[cur];h.classList.add('${ACTIVE}');const det=h.closest('details');if(det)det.open=true;h.scrollIntoView({block:'center'})};
window.addEventListener('message',e=>{if(e.source!==parent||!e.data||e.data.type!=='${WEB_FIND_MESSAGE}')return;const q=String(e.data.query||'').toLowerCase().slice(0,200);
if(q!==last){last=q;mark(q);go(1)}else if(e.data.step)go(e.data.step>0?1:-1);parent.postMessage({type:'${WEB_FIND_RESULT_MESSAGE}',count:hits.length,index:cur},'*')});
document.addEventListener('keydown',e=>{if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='f'){e.preventDefault();parent.postMessage({type:'${WEB_FIND_OPEN_MESSAGE}'},'*')}});})();`;
