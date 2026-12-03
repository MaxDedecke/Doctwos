import { afterEach, expect, it } from 'vitest';
import { chatFocusRequestFields, createChatTurnFocus, getChatTurnFocus } from './chatFocus';
import { getChatTopics, setChatTopics, toggleChatTopic } from './chatTopicFilter';

afterEach(() => setChatTopics(null, []));

it('keeps the topic choice per project and toggles entries', () => {
  toggleChatTopic(7, { id: 1, path: 'DiMa' });
  toggleChatTopic(7, { id: 2, path: 'DiMa / GRA' });
  toggleChatTopic(7, { id: 1, path: 'DiMa' });
  expect(getChatTopics(7)).toEqual([{ id: 2, path: 'DiMa / GRA' }]);
  expect(getChatTopics(8)).toEqual([]);
});

it('sends topic ids with the turn and keeps them in the stored focus', () => {
  const focus = createChatTurnFocus({ id: 7, name: 'Rente' }, null, null, [{ id: 2, path: 'DiMa / GRA' }]);
  expect(chatFocusRequestFields(focus).topic_ids).toEqual([2]);
  expect(getChatTurnFocus({ metadata: { focus } }).topics).toEqual([{ id: 2, path: 'DiMa / GRA' }]);
  expect(chatFocusRequestFields(createChatTurnFocus(null, null, null)).topic_ids).toBeNull();
});
