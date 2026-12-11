import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SessionFilterBar } from './SessionFilterBar';

// Radix öffnet Menüs über Pointer-Ereignisse, die jsdom nicht nachbildet; der Inhalt wird hier direkt gezeigt.
vi.mock('@/components/ui/dropdown-menu', async () => {
  const React = await import('react');
  const pass = ({ children }: { children?: React.ReactNode }) => React.createElement(React.Fragment, null, children);
  return {
    DropdownMenu: pass,
    DropdownMenuTrigger: pass,
    DropdownMenuContent: ({ children }: { children?: React.ReactNode }) => React.createElement('div', { role: 'menu' }, children),
    DropdownMenuSeparator: () => React.createElement('hr'),
    DropdownMenuItem: ({ children, onSelect, role, ...rest }: { children?: React.ReactNode; onSelect?: () => void; role?: string; 'aria-checked'?: boolean }) =>
      React.createElement('button', { type: 'button', role, onClick: onSelect, 'aria-checked': rest['aria-checked'] }, children),
  };
});
vi.mock('@/lib/i18n/LanguageContext', () => ({ useLanguage: () => ({ t: (key: string) => key, language: 'de' }) }));

const topics = [
  { id: 1, name: 'Zahlungsverkehr', color: 'emerald', parent_id: null, project_id: 3, path: 'Zahlungsverkehr' },
  { id: 2, name: 'Lastschrift', color: 'rose', parent_id: 1, project_id: 3, path: 'Zahlungsverkehr > Lastschrift' },
];

describe('SessionFilterBar', () => {
  it('zeigt ein gestaltetes Menü statt eines nativen Auswahlfelds und wählt ein Unterthema', () => {
    const onTopic = vi.fn();
    const { container } = render(<SessionFilterBar theme="dark" topics={topics} topicId={null} onTopic={onTopic} />);

    expect(container.querySelector('select')).toBeNull();
    expect(screen.getByTestId('session-topic-filter').textContent).toContain('sidebar.sessionAllTopics');
    fireEvent.click(screen.getByText('Lastschrift'));
    expect(onTopic).toHaveBeenCalledWith(2);
  });

  it('nennt das gewählte Paket im Auslöser, markiert es und setzt auf alle zurück', () => {
    const onTopic = vi.fn();
    render(<SessionFilterBar theme="light" topics={topics} topicId={2} onTopic={onTopic} />);

    const trigger = screen.getByTestId('session-topic-filter');
    expect(trigger.textContent).toContain('Lastschrift');
    expect(trigger.getAttribute('title')).toBe('Zahlungsverkehr > Lastschrift');
    const checked = screen.getAllByRole('menuitemradio').filter(item => item.getAttribute('aria-checked') === 'true');
    expect(checked.map(item => item.textContent)).toEqual(['Lastschrift']);

    fireEvent.click(screen.getAllByRole('menuitemradio')[0]);
    expect(onTopic).toHaveBeenCalledWith(null);
  });
});
