import { describe, expect, it } from 'vitest';
import { viewActionMatchesResult } from './chatViewActionCheck';
import type { AgentGraphViewAction, AgentStep, AgentViewAction } from '@/types/domain';

const base = { type: 'view_action', action_id: 'a', session_id: 1, turn_id: 1, project_id: 3, status: 'requested' } as const;

function result(name: string, id: string, payload: unknown): AgentStep {
  return { type: 'tool_result', name, id, result: JSON.stringify(payload) };
}

const flow = {
  root: { id: 1, name: 'PAY', file_path: 'app/PAY.cbl' },
  nodes: [{ id: 1, name: 'PAY', file_path: 'app/PAY.cbl' }, { id: 2, name: 'CALC' }],
  edges: [{ id: 10, source: 1, target: 2, resolution: 'resolved', start_line: 5, end_line: 5 }],
};

describe('viewActionMatchesResult', () => {
  it('accepts a call graph only for the root of the cited trace', () => {
    const steps = [result('trace_call_flow', 't1', flow)];
    const action = { ...base, view: 'callgraph', tool_call_id: 't1', target: { entity_id: 1 } } as AgentViewAction;
    expect(viewActionMatchesResult(action, steps)).toBe(true);
    expect(viewActionMatchesResult({ ...action, target: { entity_id: 2 } } as AgentViewAction, steps)).toBe(false);
    expect(viewActionMatchesResult({ ...action, tool_call_id: 'other' } as AgentViewAction, steps)).toBe(false);
  });

  it('accepts a code view only for the exact lines the tool returned', () => {
    const steps = [result('view_repo_file', 'v1', { file_path: 'app/PAY.cbl', start_line: 1, end_line: 20 })];
    const action = {
      ...base, view: 'code', tool_call_id: 'v1', target: { file_path: 'app/PAY.cbl', start_line: 1, end_line: 20 },
    } as AgentViewAction;
    expect(viewActionMatchesResult(action, steps)).toBe(true);
    const shifted = { ...action, target: { file_path: 'app/PAY.cbl', start_line: 2, end_line: 20 } } as AgentViewAction;
    expect(viewActionMatchesResult(shifted, steps)).toBe(false);
    const broken: AgentStep[] = [{ type: 'tool_result', name: 'view_repo_file', id: 'v1', result: '{kaputt' }];
    expect(viewActionMatchesResult(action, broken)).toBe(false);
  });

  it('accepts a graph neighborhood only when every parameter matches the tool result', () => {
    const target: AgentGraphViewAction['target'] = {
      focus_id: 'file:app/PAY.cbl', focus_label: 'PAY.cbl', direction: 'outgoing', hops: 1, limit: 40,
      relationships: ['code_dependency'],
    };
    const payload = { status: 'ok', ...target, nodes: [{ id: target.focus_id }], edges: [{ id: 'e1' }] };
    const action = { ...base, view: 'graph', tool_call_id: 'g1', target } as AgentViewAction;
    expect(viewActionMatchesResult(action, [result('show_graph_neighborhood', 'g1', payload)])).toBe(true);
    for (const changed of [{ direction: 'incoming' }, { edges: [] }, { nodes: [] }, { relationships: ['manual'] }]) {
      const steps = [result('show_graph_neighborhood', 'g1', { ...payload, ...changed })];
      expect(viewActionMatchesResult(action, steps)).toBe(false);
    }
  });

  it('accepts a walkthrough whose callgraph steps match a resolved traced edge', () => {
    const graphStep = {
      kind: 'callgraph', trace_tool_call_id: 't1', edge_id: 10, source_entity_id: 1, target_entity_id: 2,
      source_name: 'PAY', target_name: 'CALC', file_path: 'app/PAY.cbl', start_line: 5, end_line: 5, explanation: 'ruft',
    } as const;
    const codeStep = { file_path: 'app/PAY.cbl', start_line: 1, end_line: 3, explanation: 'Einstieg' };
    const target = { title: 'Ablauf', steps: [graphStep, codeStep] };
    const offer = result('offer_code_walkthrough', 'w1', { status: 'ok', ...target });
    const action = { ...base, view: 'walkthrough', tool_call_id: 'w1', target } as AgentViewAction;
    expect(viewActionMatchesResult(action, [result('trace_call_flow', 't1', flow), offer])).toBe(true);
    expect(viewActionMatchesResult(action, [offer])).toBe(false);
    const unresolved = { ...flow, edges: [{ ...flow.edges[0], resolution: 'unresolved' }] };
    expect(viewActionMatchesResult(action, [result('trace_call_flow', 't1', unresolved), offer])).toBe(false);
    const renamed = { ...action, target: { ...target, title: 'Anders' } } as AgentViewAction;
    expect(viewActionMatchesResult(renamed, [result('trace_call_flow', 't1', flow), offer])).toBe(false);
  });

  it('accepts a source walkthrough regardless of key order in its steps', () => {
    const step = { kind: 'document', chunk_id: 4, source_id: 2, file_path: 'ENG/1', excerpt: 'x', explanation: 'Regel' } as const;
    const reordered = { explanation: 'Regel', excerpt: 'x', file_path: 'ENG/1', source_id: 2, chunk_id: 4, kind: 'document' };
    const action = { ...base, view: 'walkthrough', tool_call_id: 's1', target: { title: 'Regel', steps: [step] } } as AgentViewAction;
    const steps = [result('offer_source_walkthrough', 's1', { status: 'ok', title: 'Regel', steps: [reordered] })];
    expect(viewActionMatchesResult(action, steps)).toBe(true);
  });
});
