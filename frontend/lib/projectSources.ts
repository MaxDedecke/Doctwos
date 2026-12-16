import { api } from '@/app/services/api';

/**
 * Wissensquellen, die sich nur mit Adresse und Token anmelden und deren Projekte man ausdrücklich aus der Instanz
 * auswählt. Der Schlüssel ist der Quelltyp, wie ihn der Anlege-Dialog anzeigt.
 */
export interface ProjectSource {
  code: string;
  defaultUrl: string;
  urlPlaceholder: string;
  hintKey: string;
  labelKey: string;
  placeholderKey: string;
  requiredKey: string;
  loadKey: string;
  loadFailedKey: string;
  isProject: (value: string) => boolean;
  listProjects: (data: { url: string; token: string; verify_ssl?: boolean }) => Promise<{ data: unknown }>;
}

export const PROJECT_SOURCES: Record<string, ProjectSource | undefined> = {
  Asana: {
    code: 'asana',
    defaultUrl: 'https://app.asana.com',
    urlPlaceholder: 'https://app.asana.com',
    hintKey: 'settings.sourcesSetup.asanaHint',
    labelKey: 'settings.sourcesSetup.asanaProjectsLabel',
    placeholderKey: 'settings.sourcesSetup.asanaProjectsPlaceholder',
    requiredKey: 'settings.sourcesSetup.asanaProjectsRequired',
    loadKey: 'settings.sourcesSetup.loadAsanaProjects',
    loadFailedKey: 'settings.sourcesSetup.asanaProjectsLoadFailed',
    isProject: value => /^\d+$/.test(value),
    listProjects: data => api.listAsanaProjects(data),
  },
  OpenProject: {
    code: 'openproject',
    defaultUrl: '',
    urlPlaceholder: 'https://openproject.company.com',
    hintKey: 'settings.sourcesSetup.openprojectHint',
    labelKey: 'settings.sourcesSetup.openprojectProjectsLabel',
    placeholderKey: 'settings.sourcesSetup.openprojectProjectsPlaceholder',
    requiredKey: 'settings.sourcesSetup.openprojectProjectsRequired',
    loadKey: 'settings.sourcesSetup.loadOpenprojectProjects',
    loadFailedKey: 'settings.sourcesSetup.openprojectProjectsLoadFailed',
    isProject: value => value.toUpperCase() !== 'ALL',
    listProjects: data => api.listOpenProjectProjects(data),
  },
};
