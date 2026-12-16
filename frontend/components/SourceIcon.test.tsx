import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { getConnectorMetadata, SOURCE_KINDS, safeInstanceIcon, SourceIcon, sourceKindOf } from './SourceIcon';

const PNG = 'data:image/png;base64,iVBORw0KGgo=';

describe('sourceKindOf', () => {
  it('maps API types case-insensitively and unknown web systems to web', () => {
    expect(sourceKindOf('Jira')).toBe('jira');
    expect(sourceKindOf('GitLabIssues')).toBe('gitlabissues');
    expect(sourceKindOf('gitlab_issues')).toBe('gitlabissues');
    expect(sourceKindOf('ServiceNow')).toBe('web');
    expect(sourceKindOf('')).toBeNull();
    expect(sourceKindOf(undefined)).toBeNull();
  });

  it('gives every ticket and wiki system its own glyph', () => {
    const glyphs = (['jira', 'gitlabissues', 'asana', 'openproject', 'confluence'] as const).map(kind => SOURCE_KINDS[kind].glyph);
    expect(new Set(glyphs).size).toBe(glyphs.length);
  });
});

describe('safeInstanceIcon', () => {
  it('accepts only image data URLs', () => {
    expect(safeInstanceIcon(PNG)).toBe(PNG);
    expect(safeInstanceIcon('data:image/svg+xml;base64,PHN2Zz4=')).toBe('data:image/svg+xml;base64,PHN2Zz4=');
    expect(safeInstanceIcon('https://jira.example.org/favicon.ico')).toBeNull();
    expect(safeInstanceIcon('data:text/html;base64,PGh0bWw+')).toBeNull();
    expect(safeInstanceIcon('javascript:alert(1)')).toBeNull();
    expect(safeInstanceIcon(null)).toBeNull();
  });
});

describe('SourceIcon', () => {
  it('shows the instance favicon when the sync stored one', () => {
    const { container } = render(<SourceIcon type="Jira" iconUrl={PNG} />);
    const img = container.querySelector('img');
    expect(img?.getAttribute('src')).toBe(PNG);
    expect(img?.dataset.sourceIcon).toBe('instance');
  });

  it('falls back to the glyph without favicon or when the favicon does not load', () => {
    const { container, rerender } = render(<SourceIcon type="Jira" iconUrl="https://evil.example/x.ico" />);
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('svg')?.dataset.sourceIcon).toBe('glyph');

    rerender(<SourceIcon type="OpenProject" iconUrl={PNG} />);
    fireEvent.error(container.querySelector('img')!);
    expect(container.querySelector('svg')?.dataset.sourceIcon).toBe('glyph');
  });

  it('uses the bundled Git logo for Git sources', () => {
    const { container } = render(<SourceIcon type="git" />);
    expect(container.querySelector('img')?.getAttribute('src')).toBe('/source-icons/git.svg');
  });

  it('gives connector cards the colours of their type', () => {
    expect(getConnectorMetadata('asana').iconColor).toBe('text-ds-rose-400');
    expect(getConnectorMetadata('folderwatch').badgeColor).toContain('ds-emerald');
    expect(getConnectorMetadata('unbekannt').iconColor).toBe('text-ds-zinc-400');
  });
});
