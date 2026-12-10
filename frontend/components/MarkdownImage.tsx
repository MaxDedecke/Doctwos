"use client";

import { API_URL } from '@/app/services/api';
import { MarkdownLinkContext, resolveRelativePath } from '@/lib/markdownLinkContext';
import { cn } from '@/lib/utils';
import { Image as ImageIcon } from 'lucide-react';
import React, { useContext, useState } from 'react';

const SCHEME_RE = /^(?:[a-z][a-z0-9+.-]*:|\/\/)/i;
const DATA_IMAGE_RE = /^data:image\/(?:png|jpe?g|gif|webp);base64,[a-z0-9+/=\s]+$/i;

/**
 * Woher ein Bild eines Markdown-Dokuments geladen wird, oder `null` für den Platzhalter.
 * Relative Pfade kommen aus derselben Wissensquelle (Raw-Endpunkt mit Sichtprüfung); externe Adressen
 * bleiben gesperrt, damit das Öffnen eines Dokuments nichts außerhalb des eigenen Netzes abruft.
 */
export function markdownImageUrl(src: string, basePath: string | undefined, sourceId: string | undefined): string | null {
  if (DATA_IMAGE_RE.test(src)) return src;
  if (!sourceId || !src || SCHEME_RE.test(src) || src.startsWith('#')) return null;
  const pathPart = src.split(/[?#]/)[0];
  let decoded = pathPart;
  try { decoded = decodeURIComponent(pathPart); } catch { /* unvollständige Kodierung: Pfad wie geschrieben */ }
  const resolved = resolveRelativePath(basePath, decoded);
  if (!resolved) return null;
  return `${API_URL}/knowledge-sources/${encodeURIComponent(sourceId)}/raw?path=${encodeURIComponent(resolved)}`;
}

/** Bild eines Markdown-Dokuments; was nicht geladen werden darf oder fehlt, wird ein beschrifteter Platzhalter. */
export const MarkdownImage: React.FC<{ alt: string; src: string; theme: string }> = ({ alt, src, theme }) => {
  const { basePath, sourceId } = useContext(MarkdownLinkContext);
  const [failed, setFailed] = useState(false);
  const url = markdownImageUrl(src, basePath, sourceId);
  const label = alt || src.split('/').pop() || src;
  if (url && !failed) {
    return (
      // next/image braucht zur Bauzeit bekannte Hosts; API_URL steht erst zur Laufzeit fest (wie in der Bildansicht).
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={url}
        alt={alt}
        title={alt || undefined}
        loading="lazy"
        decoding="async"
        onError={() => setFailed(true)}
        className={cn("inline-block h-auto max-w-full align-middle rounded-md", theme === 'dark' && "bg-ds-zinc-900/40")}
      />
    );
  }
  return (
    <span
      role="img"
      aria-label={label}
      title={src}
      className={cn(
        "inline-flex items-center gap-1 px-1.5 py-0.5 mx-0.5 rounded border align-middle text-xs",
        theme === 'dark' ? "border-ds-zinc-700 bg-ds-zinc-900 text-ds-zinc-300" : "border-ds-zinc-200 bg-ds-zinc-100 text-ds-zinc-650"
      )}
    >
      <ImageIcon aria-hidden="true" className="w-3 h-3 shrink-0" />
      {label}
    </span>
  );
};
