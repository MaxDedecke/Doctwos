"use client";
import { AVATAR_GRID, avatarPattern } from '@/lib/avatar';
import { cn } from '@/lib/utils';
import { useMemo } from 'react';

interface UserAvatarProps {
  /** Stabiler Schlüssel der Person, z. B. der Benutzername. */
  seed: string;
  label: string;
  className?: string;
}

// Raster mittig im Kreis: Rand so gewählt, dass die Ecken des 5×5-Musters nicht angeschnitten werden.
const PAD = 1.5;
const VIEW = AVATAR_GRID + PAD * 2;

/** Persönliches Muster als kleines Inline-SVG (ein Pfad), passt in jede Größe. */
export function UserAvatar({ seed, label, className }: UserAvatarProps) {
  const { hue, path } = useMemo(() => {
    const pattern = avatarPattern(seed);
    return { hue: pattern.hue, path: pattern.cells.map(([x, y]) => `M${x} ${y}h1v1h-1z`).join('') };
  }, [seed]);
  return (
    <svg role="img" aria-label={label} viewBox={`${-PAD} ${-PAD} ${VIEW} ${VIEW}`}
      className={cn('shrink-0 rounded-full', className)} data-testid="user-avatar">
      <rect x={-PAD} y={-PAD} width={VIEW} height={VIEW} fill={`hsl(${hue} 60% 55% / 0.16)`} />
      <path d={path} fill={`hsl(${hue} 60% 55%)`} shapeRendering="crispEdges" />
    </svg>
  );
}
