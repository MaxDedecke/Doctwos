import { expect, it } from 'vitest';
import { linkFocusFromSelection, linkMatchesFocus } from './linkManagerFocus';
import { buildUnifiedLinks } from './linkManagerUnified';
import type { EntityDocLink, KnowledgeLink } from './linkManagerTypes';

const t = (key: string) => key;
const entityLink = (id: number, file: string, name: string, docPath: string | null = null): EntityDocLink => ({
  id, entity_id: id, entity: { id, name, type: 'program', file_path: file, start_line: 1, end_line: 9, source_id: 7 },
  doc_title: `Doku ${id}`, doc_url: null, doc_source_id: 9, doc_path: docPath, source_type: 'Confluence',
  score: 0.8, link_type: 'semantic', status: 'pending', context: null, created_by: 'auto',
});
const docLink: KnowledgeLink = {
  id: 50, score: 0.6, link_type: 'semantic', status: 'pending', context: null, created_by: 'auto',
  source_a: { type: 'document', title: 'Fachkonzept', url: 'https://wiki/x/1', source_type: 'Confluence', doc_source_id: 21, doc_path: 'DRV/1' },
  source_b: { type: 'document', title: 'Handbuch', url: null, source_type: 'Local', doc_source_id: 22, doc_path: 'handbuch.pdf' },
};
const links = buildUnifiedLinks([entityLink(1, 'src/ZAHLUNG.cbl', 'ZAHLUNG', 'DRV/1'), entityLink(2, 'src/BUCHUNG.cbl', 'BUCHUNG')], [docLink], t, 'de');
const empty = { selectedFile: null, selectedDoc: null, selectedEntity: null, selectedLine: null };
const shown = (selection: Parameters<typeof linkFocusFromSelection>[0]) =>
  links.filter(link => linkMatchesFocus(link, linkFocusFromSelection(selection))).map(link => link.id);

it('follows the selected code file, narrowed to the selected object in it', () => {
  expect(shown({ ...empty, selectedFile: 'src/ZAHLUNG.cbl' })).toEqual(['e-1']);
  expect(shown({ ...empty, selectedFile: 'src/ZAHLUNG.cbl', selectedEntity: { id: 3, name: 'ANDERS', type: 'paragraph', file_path: 'src/ZAHLUNG.cbl' } as never })).toEqual([]);
  expect(shown(empty)).toHaveLength(3);
});

it('follows a selected document by source and index path, and a web page by its address', () => {
  expect(shown({ ...empty, selectedDoc: { id: 22, name: 'handbuch.pdf' } })).toEqual(['k-50']);
  expect(shown({ ...empty, selectedDoc: { id: 9, name: 'DRV/1#Abschnitt' } })).toEqual(['e-1']);
  expect(shown({ ...empty, selectedDoc: { id: 21, name: 'https://wiki/x/1', isWebOrigin: true } })).toEqual(['k-50']);
  expect(linkFocusFromSelection({ ...empty, selectedDoc: { id: 22, name: 'ordner/handbuch.pdf' } })?.label).toBe('handbuch.pdf');
});
