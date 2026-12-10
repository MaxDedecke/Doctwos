import { FILE_LIKE_RE } from '@/lib/citationLabel';

/** Markdown-Listen als Baum: eigener Parser, weil Modelle Einrückung und Leerzeilen uneinheitlich setzen. */

export const LIST_ITEM_RE = /^(\s*)([-*+]|\d{1,9}[.)])[ \t]+(.*)$/;
const TASK_RE = /^\[([ xX])\]\s+(.*)$/;

export interface MarkdownListItem {
  lines: string[];
  startLine: number;
  endLine: number;
  checked: boolean | null;
  children: MarkdownListNode[];
}

export interface MarkdownListNode {
  ordered: boolean;
  start: number;
  items: MarkdownListItem[];
}

const indentWidth = (whitespace: string) => whitespace.replace(/\t/g, '    ').length;

/** Zeilen, die eine Liste beenden statt in ihren letzten Punkt einzufließen. */
const startsOtherBlock = (line: string) =>
  /^(#{1,6})\s/.test(line) || /^>/.test(line) || /^ {0,3}(-{3,}|\*{3,}|_{3,})\s*$/.test(line) || line.trim().startsWith('|');

/**
 * Liest eine Liste ab `start`. Tiefere Einrückung (ab zwei Zeichen mehr) öffnet eine Unterliste,
 * eingerückte oder direkt folgende Zeilen gehören zum letzten Punkt, eine Leerzeile beendet die
 * Liste nur, wenn danach kein weiterer Punkt kommt.
 */
export const parseMarkdownList = (lines: string[], start: number): { list: MarkdownListNode; end: number } => {
  const first = lines[start].match(LIST_ITEM_RE)!;
  const root: MarkdownListNode = { ordered: /\d/.test(first[2]), start: parseInt(first[2], 10) || 1, items: [] };
  const stack: Array<{ node: MarkdownListNode; indent: number }> = [{ node: root, indent: indentWidth(first[1]) }];
  let lastItem: MarkdownListItem | null = null;
  let previousBlank = false;
  let i = start;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      let next = i + 1;
      while (next < lines.length && !lines[next].trim()) next++;
      const following = lines[next];
      const continues = following !== undefined && (LIST_ITEM_RE.test(following)
        ? indentWidth(following.match(LIST_ITEM_RE)![1]) >= stack[0].indent
        : indentWidth(following.match(/^\s*/)![0]) > stack[0].indent);
      if (!continues) {
        // Leerzeilen nach der Liste gehören weder zu ihr noch an den Anfang des nächsten Absatzes.
        i = next;
        break;
      }
      previousBlank = true;
      i = next;
      continue;
    }
    const match = line.match(LIST_ITEM_RE);
    if (match) {
      const indent = indentWidth(match[1]);
      if (indent < stack[0].indent) break;
      while (stack.length > 1 && indent < stack[stack.length - 1].indent) stack.pop();
      let top = stack[stack.length - 1];
      if (lastItem && indent >= top.indent + 2) {
        const child: MarkdownListNode = { ordered: /\d/.test(match[2]), start: parseInt(match[2], 10) || 1, items: [] };
        lastItem.children.push(child);
        stack.push({ node: child, indent });
        top = stack[stack.length - 1];
      }
      const task = match[3].match(TASK_RE);
      lastItem = {
        lines: [task ? task[2] : match[3]],
        startLine: i,
        endLine: i,
        checked: task ? task[1].toLowerCase() === 'x' : null,
        children: [],
      };
      top.node.items.push(lastItem);
      previousBlank = false;
      i++;
      continue;
    }
    const indented = indentWidth(line.match(/^\s*/)![0]) > stack[0].indent;
    if (lastItem && (indented || (!previousBlank && !startsOtherBlock(line)))) {
      // Fortsetzung des zuletzt geöffneten (tiefsten) Punkts.
      let deepest = lastItem;
      while (deepest.children.length) {
        const items = deepest.children[deepest.children.length - 1].items;
        deepest = items[items.length - 1];
      }
      deepest.lines.push(line.trim());
      deepest.endLine = i;
      previousBlank = false;
      i++;
      continue;
    }
    break;
  }
  return { list: root, end: i };
};

const CITATION_ITEM_RE = /^`([^`\n]+)`[.,;]?$/;
/** Fundstelle ohne bekannte Endung, z. B. `app/proc/X.prc:1` oder eine Wiki-Seite `OPS/884211:4`. */
const LOCATOR_RE = /^[^\s`:]+:\d+(?:-\d+)?$/;

/**
 * Eine Aufzählung, deren Punkte nur aus je einem Zitat (`pfad:zeile`) bestehen, z. B. die Liste
 * gelesener Code-Stellen: als Chip-Reihe statt Zeile für Zeile.
 */
export const isCitationRow = (node: MarkdownListNode): boolean =>
  !node.ordered && node.items.length > 1 && node.items.every(item => {
    if (item.children.length || item.checked !== null || item.lines.length !== 1) return false;
    const match = item.lines[0].trim().match(CITATION_ITEM_RE);
    return Boolean(match && (FILE_LIKE_RE.test(match[1]) || LOCATOR_RE.test(match[1])));
  });
