import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_FEATURES, type FeaturesConfig } from '@/lib/features';
import { SettingsModal } from './SettingsModal';

const state = vi.hoisted(() => ({
  settings: {} as Record<string, unknown>,
  features: null as unknown,
  getKnowledgeSources: vi.fn(),
}));

vi.mock('@/app/services/api', () => ({ api: { getKnowledgeSources: state.getKnowledgeSources } }));
vi.mock('@/components/settings/SettingsContext', () => ({ useSettings: () => state.settings }));
vi.mock('@/lib/FeaturesContext', () => ({ useFeatures: () => state.features }));
const language = vi.hoisted(() => ({ t: (key: string) => key, language: 'de' }));
vi.mock('@/lib/i18n/LanguageContext', () => ({ useLanguage: () => language }));

// Die Reiter haben eigene Tests; hier zählt nur, welcher wann erscheint und wie sie zueinander weiterleiten.
vi.mock('@/components/settings/tabs/ProjectsTab', () => ({
  ProjectsTab: ({ onNewProject }: { onNewProject: () => void }) => <button type="button" onClick={onNewProject}>tab:projects</button>,
}));
vi.mock('@/components/settings/tabs/ProjectSetupTab', () => ({
  ProjectSetupTab: ({ onDone }: { onDone: () => void }) => <button type="button" onClick={onDone}>tab:project-setup</button>,
}));
vi.mock('@/components/settings/tabs/SourcesTab', () => ({
  SourcesTab: (props: { selectedSourceRepoId: string; onSetupSource: (type: string) => void; onAttachGit: (id: number) => void }) => (
    <div>
      <span>tab:sources repo={props.selectedSourceRepoId}</span>
      <button type="button" onClick={() => props.onSetupSource('Jira')}>setup-jira</button>
      <button type="button" onClick={() => props.onAttachGit(5)}>attach-git</button>
    </div>
  ),
}));
vi.mock('@/components/settings/tabs/SourcesSetupTab', () => ({
  SourcesSetupTab: ({ activeSourceType, onDone }: { activeSourceType: string; onDone: () => void }) =>
    <button type="button" onClick={onDone}>tab:sources-setup {activeSourceType}</button>,
}));
vi.mock('@/components/settings/tabs/GitSetupTab', () => ({
  GitSetupTab: ({ targetProjectId, onDone }: { targetProjectId: number | null; onDone: () => void }) =>
    <button type="button" onClick={onDone}>tab:git-setup {targetProjectId}</button>,
}));
vi.mock('@/components/settings/tabs/AiSettingsTab', () => ({ AiSettingsTab: () => <span>tab:ai</span> }));
vi.mock('@/components/settings/tabs/ConfigSettingsTab', () => ({ ConfigSettingsTab: () => <span>tab:config</span> }));
vi.mock('@/components/settings/tabs/CorporateSettingsTab', () => ({ CorporateSettingsTab: () => <span>tab:corporate</span> }));
vi.mock('@/components/settings/tabs/EvaluationSettingsTab', () => ({ EvaluationSettingsTab: () => <span>tab:evaluation</span> }));
vi.mock('@/components/settings/tabs/LayoutSettingsTab', () => ({ LayoutSettingsTab: () => <span>tab:layout</span> }));
vi.mock('@/components/settings/tabs/LicenseSettingsTab', () => ({ LicenseSettingsTab: () => <span>tab:license</span> }));
vi.mock('@/components/settings/tabs/LogsSettingsTab', () => ({ LogsSettingsTab: () => <span>tab:logs</span> }));
vi.mock('@/components/settings/tabs/McpSettingsTab', () => ({ McpSettingsTab: () => <span>tab:mcp</span> }));
vi.mock('@/components/settings/tabs/TeamsSettingsTab', () => ({ TeamsSettingsTab: () => <span>tab:teams</span> }));
vi.mock('@/components/settings/tabs/UsersSettingsTab', () => ({ UsersSettingsTab: () => <span>tab:users</span> }));

function features(settings: Partial<FeaturesConfig['settings']> = {}): FeaturesConfig {
  return { ...DEFAULT_FEATURES, settings: { ...DEFAULT_FEATURES.settings, ...settings } };
}

function setup({ admin = false, syncing = false, project = null as { id: number } | null, feature = {} } = {}) {
  state.settings = {
    theme: 'dark',
    selectedProject: project,
    connectedSources: [{ id: 1, sync_status: syncing ? 'syncing' : 'synced' }],
    setConnectedSources: vi.fn(),
    currentUser: { id: 1, is_admin: admin },
  };
  state.features = features(feature);
}

const tabs = () => screen.getAllByRole('button').map(button => button.id).filter(Boolean).map(id => id.replace('settings-tab-btn-', ''));

beforeEach(() => {
  vi.useFakeTimers();
  state.getKnowledgeSources.mockReset();
});

afterEach(() => vi.useRealTimers());

describe('SettingsModal', () => {
  it('renders nothing while closed', () => {
    setup();
    const { container } = render(<SettingsModal isOpen={false} onClose={vi.fn()} />);
    expect(container.innerHTML).toBe('');
  });

  it('shows admin tabs only to admins and honours the feature switches', () => {
    setup();
    const { unmount } = render(<SettingsModal isOpen onClose={vi.fn()} />);
    expect(tabs()).toEqual(['projects', 'sources', 'mcp', 'ai', 'logs', 'layout']);
    unmount();
    setup({ admin: true, feature: { ai: false, logs: false } });
    render(<SettingsModal isOpen onClose={vi.fn()} />);
    expect(tabs()).toEqual(['projects', 'sources', 'teams', 'users', 'config', 'corporate', 'license', 'mcp', 'layout']);
  });

  it('starts on the sources tab of the selected project and leads through the setup steps', () => {
    setup({ project: { id: 7 } });
    const onClose = vi.fn();
    render(<SettingsModal isOpen onClose={onClose} />);
    expect(screen.getByText('tab:sources repo=7')).toBeTruthy();
    fireEvent.click(screen.getByText('setup-jira'));
    fireEvent.click(screen.getByText('tab:sources-setup Jira'));
    fireEvent.click(screen.getByText('attach-git'));
    fireEvent.click(screen.getByText('tab:git-setup 5'));
    fireEvent.click(screen.getByText('tab:projects'));
    fireEvent.click(screen.getByText('tab:project-setup'));
    expect(screen.getByText('tab:projects')).toBeTruthy();
    fireEvent.click(document.getElementById('settings-tab-btn-logs') as HTMLElement);
    expect(screen.getByText('tab:logs')).toBeTruthy();
    fireEvent.click(screen.getByText('common.close'));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it('reloads the sources every four seconds only while one is syncing', async () => {
    state.getKnowledgeSources.mockResolvedValue({ data: [{ id: 1, sync_status: 'synced' }] });
    setup();
    const { unmount } = render(<SettingsModal isOpen onClose={vi.fn()} />);
    await act(async () => { vi.advanceTimersByTime(8000); });
    expect(state.getKnowledgeSources).not.toHaveBeenCalled();
    unmount();

    setup({ syncing: true });
    render(<SettingsModal isOpen onClose={vi.fn()} />);
    await act(async () => { vi.advanceTimersByTime(4000); });
    expect(state.getKnowledgeSources).toHaveBeenCalledOnce();
    expect(state.settings.setConnectedSources).toHaveBeenCalledWith([{ id: 1, sync_status: 'synced' }]);
    fireEvent.click(document.getElementById('settings-tab-btn-projects') as HTMLElement);
    await act(async () => { vi.advanceTimersByTime(8000); });
    expect(state.getKnowledgeSources).toHaveBeenCalledOnce();
  });
});
