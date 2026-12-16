'use client';

import { useState, type ReactNode } from 'react';
import {
  BookOpenText, CircleDot, Cloud, FileUp, FolderSync, GitBranch, Link2, ListTodo, SquareKanban, Ticket,
  type LucideIcon,
} from 'lucide-react';
import { cn } from '@/lib/utils';

/**
 * Eine Tabelle für das Aussehen jeder Quellart: Symbol, Farbe, Badge. Konfigurationsdialog, Sidebar, Link-Manager,
 * Graph und Netzwerkansicht lesen nur sie. Codena liefert keine Herstellerlogos aus (Markenrechte, siehe
 * docs/OSS-CLEARING.md); stattdessen zeigt `SourceIcon` das Favicon der angebundenen Instanz, das der Sync lädt,
 * sonst das eigene Symbol. Einzige Ausnahme ist das Git-Logo (CC BY 3.0, Jason Long).
 */
export type SourceKind =
  | 'git' | 'gitlabissues' | 'jira' | 'confluence' | 'asana' | 'openproject' | 'local' | 'folderwatch' | 'webdav'
  | 'web';

type Tone = 'accent' | 'info' | 'graphA' | 'warning' | 'danger' | 'graphB' | 'success' | 'neutral';

interface SourceKindDefinition {
  glyph: LucideIcon;
  tone: Tone;
  /** Mitgeliefertes Logo unter `public/`, nur mit freier Lizenz. */
  logo?: string;
}

export const SOURCE_KINDS: Record<SourceKind, SourceKindDefinition> = {
  git: { glyph: GitBranch, tone: 'accent', logo: '/source-icons/git.svg' },
  gitlabissues: { glyph: CircleDot, tone: 'warning' },
  jira: { glyph: Ticket, tone: 'graphA' },
  confluence: { glyph: BookOpenText, tone: 'info' },
  asana: { glyph: ListTodo, tone: 'danger' },
  openproject: { glyph: SquareKanban, tone: 'graphB' },
  local: { glyph: FileUp, tone: 'warning' },
  folderwatch: { glyph: FolderSync, tone: 'success' },
  webdav: { glyph: Cloud, tone: 'info' },
  web: { glyph: Link2, tone: 'neutral' },
};

interface ToneClasses { text: string; badge: string; glow: string; gradient: string }

// Vollständige Klassennamen, damit Tailwind sie findet.
const TONES: Record<Tone, ToneClasses> = {
  accent: {
    text: 'text-ds-indigo-400', badge: 'bg-ds-indigo-500/10 text-ds-indigo-400 border-ds-indigo-500/20',
    glow: 'rgb(var(--ds-accent-base) / 0.15)', gradient: 'from-ds-indigo-500/40 to-ds-purple-500/10',
  },
  info: {
    text: 'text-ds-blue-400', badge: 'bg-ds-blue-500/10 text-ds-blue-400 border-ds-blue-500/20',
    glow: 'rgb(var(--ds-info-base) / 0.15)', gradient: 'from-ds-blue-500/40 to-ds-indigo-500/10',
  },
  graphA: {
    text: 'text-ds-violet-400', badge: 'bg-ds-violet-500/10 text-ds-violet-400 border-ds-violet-500/20',
    glow: 'rgb(var(--ds-graph-a-base) / 0.15)', gradient: 'from-ds-violet-500/40 to-ds-fuchsia-500/10',
  },
  warning: {
    text: 'text-ds-amber-400', badge: 'bg-ds-amber-500/10 text-ds-amber-400 border-ds-amber-500/20',
    glow: 'rgb(var(--ds-warning-base) / 0.15)', gradient: 'from-ds-amber-500/40 to-ds-yellow-500/10',
  },
  danger: {
    text: 'text-ds-rose-400', badge: 'bg-ds-rose-500/10 text-ds-rose-400 border-ds-rose-500/20',
    glow: 'rgb(var(--ds-danger-base) / 0.15)', gradient: 'from-ds-rose-500/40 to-ds-orange-500/10',
  },
  graphB: {
    text: 'text-ds-pink-400', badge: 'bg-ds-pink-400/10 text-ds-pink-400 border-ds-pink-400/20',
    glow: 'rgb(var(--ds-graph-b-base) / 0.15)', gradient: 'from-ds-fuchsia-500/40 to-ds-violet-500/10',
  },
  success: {
    text: 'text-ds-emerald-400', badge: 'bg-ds-emerald-500/10 text-ds-emerald-400 border-ds-emerald-500/20',
    glow: 'rgb(var(--ds-success-base) / 0.15)', gradient: 'from-ds-emerald-500/40 to-ds-teal-500/10',
  },
  neutral: {
    text: 'text-ds-zinc-400', badge: 'bg-ds-zinc-500/10 text-ds-zinc-400 border-ds-zinc-500/20',
    glow: 'rgb(var(--ds-neutral-500) / 0.15)', gradient: 'from-ds-zinc-500/40 to-ds-zinc-700/10',
  },
};

/** Quellart aus dem offenen API-String; unbekannte Web-Systeme (ServiceNow …) teilen sich `web`. */
export function sourceKindOf(type: string | null | undefined): SourceKind | null {
  const value = (type || '').trim().toLowerCase().replace(/[\s_-]/g, '');
  if (!value) return null;
  if (value in SOURCE_KINDS) return value as SourceKind;
  return 'web';
}

export function sourceToneClasses(type: string | null | undefined): ToneClasses {
  const kind = sourceKindOf(type);
  return TONES[kind ? SOURCE_KINDS[kind].tone : 'neutral'];
}

const SAFE_ICON = /^data:image\/(png|x-icon|vnd\.microsoft\.icon|gif|jpeg|webp|svg\+xml);base64,[A-Za-z0-9+/=]+$/;

/** Nur Bilder als Data-URL aus dem eigenen Backend; alles andere fällt auf das Symbol zurück. */
export function safeInstanceIcon(value: unknown): string | null {
  return typeof value === 'string' && SAFE_ICON.test(value) ? value : null;
}

interface SourceIconProps {
  type: string | null | undefined;
  /** Favicon der Instanz (`KnowledgeSource.instance_icon`). */
  iconUrl?: string | null;
  className?: string;
  /** Symbol in der Farbe der Quellart (sonst erbt es die Textfarbe). */
  tinted?: boolean;
  title?: string;
}

export function SourceIcon({ type, iconUrl, className = 'w-4 h-4', tinted = true, title }: SourceIconProps) {
  const kind = sourceKindOf(type) ?? 'web';
  const definition = SOURCE_KINDS[kind];
  const instance = safeInstanceIcon(iconUrl);
  const [failed, setFailed] = useState<string | null>(null);
  const image = [instance, definition.logo].find(src => src && src !== failed) ?? null;
  if (image) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- Data-URL bzw. statisches SVG, keine Bildoptimierung nötig
      <img
        src={image}
        alt={title ?? ''}
        aria-hidden={title ? undefined : true}
        title={title}
        draggable={false}
        data-source-icon={image === instance ? 'instance' : 'logo'}
        className={cn('shrink-0 object-contain', className)}
        onError={() => setFailed(image)}
      />
    );
  }
  const Glyph = definition.glyph;
  return (
    <Glyph
      className={cn('shrink-0', tinted && TONES[definition.tone].text, className)}
      aria-hidden={title ? undefined : true}
      aria-label={title}
      data-source-icon="glyph"
    />
  );
}

/** Styling eines angebundenen Konnektors für Karten und Netzwerkansicht. */
export interface ConnectorMetadata {
  glowColor: string;
  gradientBorder: string;
  iconColor: string;
  badgeColor: string;
  icon: ReactNode;
}

export function getConnectorMetadata(typeName: string | null | undefined, iconUrl?: string | null): ConnectorMetadata {
  const tone = sourceToneClasses(typeName);
  return {
    glowColor: tone.glow,
    gradientBorder: tone.gradient,
    iconColor: tone.text,
    badgeColor: tone.badge,
    icon: <SourceIcon type={typeName || 'web'} iconUrl={iconUrl} className="w-4 h-4" />,
  };
}

