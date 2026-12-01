import { describe, expect, it } from 'vitest';
import { chatFocusRequestFields, createChatMetadata, createChatTurnFocus, getChatTurnFocus } from './chatFocus';

describe('source filters in the chat focus', () => {
  it('travel with the turn focus into the request and survive a retry from the stored question', () => {
    const focus = createChatTurnFocus(null, { id: 7, name: 'Jira', filters: { state: 'open' } }, null);

    expect(chatFocusRequestFields(focus).source_filters).toEqual({ state: 'open' });
    const stored = { metadata: createChatMetadata(focus) };
    expect(chatFocusRequestFields(getChatTurnFocus(stored)).source_filters).toEqual({ state: 'open' });
  });

  it('send no filter when none is chosen', () => {
    const focus = createChatTurnFocus(null, { id: 7, name: 'Jira', filters: null }, null);
    expect(focus.source).toEqual({ id: 7, name: 'Jira' });
    expect(chatFocusRequestFields(focus).source_filters).toBeNull();
  });
});
