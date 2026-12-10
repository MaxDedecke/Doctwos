import { createContext } from 'react';

/** Wohin relative Links eines Dokuments zeigen: Pfad des Dokuments und seine Wissensquelle. */
export interface MarkdownLinkBase {
  basePath?: string;
  sourceId?: string;
  onFileClick?: (filePath: string, line?: number, sourceId?: string) => void;
}
export const MarkdownLinkContext = createContext<MarkdownLinkBase>({});

/** Löst einen relativen Link gegen den Ordner des Dokuments auf (`../a/b.md` → `docs/a/b.md`). */
export const resolveRelativePath = (basePath: string | undefined, target: string): string => {
  const clean = target.replace(/^\.\//, '');
  if (clean.startsWith('/')) return clean.replace(/^\/+/, '');
  const parts = (basePath || '').split('/').slice(0, -1);
  for (const segment of clean.split('/')) {
    if (segment === '..') parts.pop();
    else if (segment && segment !== '.') parts.push(segment);
  }
  return parts.join('/');
};

