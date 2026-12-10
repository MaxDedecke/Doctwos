import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import React from 'react';

vi.mock('@/lib/i18n/LanguageContext', () => ({ useLanguage: () => ({ t: (key: string) => key }) }));

import { MarkdownContent } from './MarkdownContent';
import { markdownImageUrl } from './MarkdownImage';

const raw = (path: string) => `http://localhost:8000/knowledge-sources/7/raw?path=${encodeURIComponent(path)}`;

describe('markdownImageUrl', () => {
  it('löst relative Bilder gegen den Ordner des Dokuments in seiner Quelle auf', () => {
    expect(markdownImageUrl('bilder/ablauf.png', 'docs/handbuch.md', '7')).toBe(raw('docs/bilder/ablauf.png'));
    expect(markdownImageUrl('../img/a%20b.svg?raw=true', 'docs/handbuch.md', '7')).toBe(raw('img/a b.svg'));
    expect(markdownImageUrl('/assets/logo.png', 'docs/handbuch.md', '7')).toBe(raw('assets/logo.png'));
  });

  it('lädt nichts von außen und nichts ohne Quelle', () => {
    expect(markdownImageUrl('https://img.shields.io/badge/v1.svg', 'README.md', '7')).toBeNull();
    expect(markdownImageUrl('//cdn.example/x.png', 'README.md', '7')).toBeNull();
    expect(markdownImageUrl('javascript:alert(1)', 'README.md', '7')).toBeNull();
    expect(markdownImageUrl('bild.png', undefined, undefined)).toBeNull();
  });

  it('zeigt eingebettete Rasterbilder, aber kein eingebettetes SVG', () => {
    expect(markdownImageUrl('data:image/png;base64,iVBORw0KGgo=', undefined, undefined)).toBe('data:image/png;base64,iVBORw0KGgo=');
    expect(markdownImageUrl('data:image/svg+xml;base64,PHN2Zz4=', 'a.md', '7')).toBeNull();
  });
});

describe('MarkdownImage in der Dokumentansicht', () => {
  it('zeigt das Bild aus der Quelle und fällt auf den Platzhalter zurück, wenn es fehlt', () => {
    const { container } = render(
      <MarkdownContent onFileClick={() => {}} content={'Ablauf:\n\n![Ablauf](bilder/ablauf.png)'} theme="dark" basePath="docs/handbuch.md" baseSourceId="7" />,
    );
    const img = container.querySelector('img')!;
    expect(img.getAttribute('src')).toBe(raw('docs/bilder/ablauf.png'));
    expect(img.getAttribute('alt')).toBe('Ablauf');
    fireEvent.error(img);
    expect(container.querySelector('img')).toBeNull();
    expect(screen.getByRole('img', { name: 'Ablauf' }).getAttribute('title')).toBe('bilder/ablauf.png');
  });

  it('bleibt im Chat (ohne Quelle) beim Platzhalter', () => {
    const { container } = render(<MarkdownContent onFileClick={() => {}} content={'![Ablauf](bilder/ablauf.png)'} theme="dark" />);
    expect(container.querySelector('img')).toBeNull();
  });
});
