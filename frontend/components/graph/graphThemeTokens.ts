/** Farbklassen des Wissensgraphen je Thema; Panel und Detailbausteine teilen sie. */
export function graphThemeTokens(isDark: boolean) {
  return {
    border: isDark ? 'border-ds-zinc-800' : 'border-ds-zinc-200',
    textMain: isDark ? 'text-ds-zinc-100' : 'text-ds-zinc-900',
    textMuted: isDark ? 'text-ds-zinc-500' : 'text-ds-zinc-400',
    chipBase: isDark ? 'border-ds-zinc-700 hover:border-ds-zinc-500' : 'border-ds-zinc-300 hover:border-ds-zinc-400',
    iconBtn: isDark ? 'text-ds-zinc-500 hover:text-ds-zinc-200 hover:bg-ds-zinc-800' : 'text-ds-zinc-400 hover:text-ds-zinc-700 hover:bg-ds-zinc-100',
    badge: isDark ? 'bg-ds-zinc-800 text-ds-zinc-400' : 'bg-ds-zinc-100 text-ds-zinc-500',
    connRow: isDark ? 'hover:bg-ds-zinc-800/60' : 'hover:bg-ds-zinc-50',
  };
}

export type GraphThemeTokens = ReturnType<typeof graphThemeTokens>;
