import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { LanguageProvider } from '@/lib/i18n/LanguageContext';
import type { Project } from '@/types/domain';
import { ProjectPicker, projectInitials } from './ProjectPicker';

const projects: Project[] = [
  { id: 1, name: 'AWS CardDemo', color: '#ea580c' },
  { id: 2, name: 'Apache Syncope', color: '#2563eb' },
  { id: 3, name: 'JUnit', color: '#ffe014' },
  { id: 4, name: 'Spring Web Services' },
  { id: 5, name: 'Apache Camel' },
  { id: 6, name: 'BS2000-Demo KONTO' },
  { id: 7, name: 'Alt', is_archived: true },
];

function renderPicker(selected: Project | null = null) {
  const onSelect = vi.fn();
  render(
    <LanguageProvider>
      <ProjectPicker theme="dark" projects={projects} selectedProject={selected} onSelect={onSelect} />
    </LanguageProvider>,
  );
  return onSelect;
}

describe('ProjectPicker', () => {
  it('derives initials from the first two words or the first two letters', () => {
    expect(projectInitials('AWS CardDemo')).toBe('AC');
    expect(projectInitials('JUnit')).toBe('JU');
    expect(projectInitials('BS2000-Demo KONTO')).toBe('BD');
  });

  it('lists the general context first and hides archived projects', () => {
    renderPicker(projects[1]);
    fireEvent.click(screen.getByRole('button', { name: /Projekt auswählen|Select project/ }));
    const options = screen.getAllByRole('option');
    expect(options).toHaveLength(7);
    expect(options[0].textContent).toMatch(/Allgemein|General/);
    expect(screen.getByRole('option', { name: /Apache Syncope/ }).getAttribute('aria-selected')).toBe('true');
    expect(screen.queryByRole('option', { name: /Alt/ })).toBeNull();
  });

  it('filters by search text and picks the highlighted project with Enter', () => {
    const onSelect = renderPicker();
    fireEvent.click(screen.getByRole('button', { name: /Projekt auswählen|Select project/ }));
    const search = screen.getByRole('combobox');
    fireEvent.change(search, { target: { value: 'apache' } });
    expect(screen.getAllByRole('option').map(o => o.textContent)).toEqual(['ASApache Syncope', 'ACApache Camel']);
    fireEvent.keyDown(search, { key: 'ArrowDown' });
    fireEvent.keyDown(search, { key: 'Enter' });
    expect(onSelect).toHaveBeenCalledWith(projects[4]);
    expect(screen.queryByRole('listbox')).toBeNull();
  });

  it('selects the general context by click and closes on Escape', () => {
    const onSelect = renderPicker(projects[0]);
    const trigger = screen.getByRole('button', { name: /Projekt auswählen|Select project/ });
    fireEvent.click(trigger);
    fireEvent.click(screen.getAllByRole('option')[0]);
    expect(onSelect).toHaveBeenCalledWith(null);
    fireEvent.click(trigger);
    fireEvent.keyDown(screen.getByRole('combobox'), { key: 'Escape' });
    expect(screen.queryByRole('listbox')).toBeNull();
  });
});
