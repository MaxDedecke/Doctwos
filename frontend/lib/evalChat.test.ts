import { afterEach, expect, it, vi } from 'vitest';
import { api } from '@/app/services/api';
import { askEvalQuestion } from './evalChat';

afterEach(() => vi.restoreAllMocks());

const stream = (events: object[]) => new Response(new ReadableStream({
  start(controller) {
    for (const event of events) controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`));
    controller.close();
  },
}), { status: 200 });

it('collects answer, sources and tool calls of one chat turn and removes the helper session', async () => {
  const fetch = vi.spyOn(api, 'fetch').mockResolvedValue(stream([
    { type: 'session', session_id: 77 },
    { type: 'tool_call', name: 'answer_context', arguments: {} },
    { type: 'content_chunk', content: 'Zwischen' },
    { type: 'sources', sources: [{ file: 'src/W.cbl', lines: [4, 6] }] },
    { type: 'answer', content: 'Warnung 235008 (W.cbl:4)' },
  ]));
  const remove = vi.spyOn(api, 'deleteChatSession').mockResolvedValue({} as never);

  const result = await askEvalQuestion('Wann?', 3, 21);

  expect(JSON.parse(String(fetch.mock.calls[0][1]?.body))).toMatchObject({ message: 'Wann?', mode: 'evidence', project_id: 3, llm_profile_id: 21 });
  expect(result).toMatchObject({ answer: 'Warnung 235008 (W.cbl:4)', sources: [{ file: 'src/W.cbl', lines: [4, 6] }], toolCalls: 1, error: null });
  expect(remove).toHaveBeenCalledWith(77);
});

it('reports a failed request as an error instead of throwing', async () => {
  vi.spyOn(api, 'fetch').mockResolvedValue(new Response('kaputt', { status: 502 }));
  const result = await askEvalQuestion('Wann?', 3, 21);
  expect(result.error).toBe('HTTP 502');
});
