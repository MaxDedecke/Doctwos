import { expect, it } from 'vitest';
import { orderTopicTree, topicPath, topicWithDescendants } from './topicTree';

const topics = [
  { id: 3, name: 'Urteile', parent_id: 1 },
  { id: 1, name: 'DiMa', parent_id: null },
  { id: 2, name: 'GRA', parent_id: 1 },
  { id: 4, name: 'Anlagen', parent_id: 2 },
  { id: 5, name: 'Allgemein', parent_id: 99 },
];

it('orders topics depth first with siblings alphabetically and orphans on top level', () => {
  expect(orderTopicTree(topics).map(({ topic, depth }) => `${depth}:${topic.name}`))
    .toEqual(['0:Allgemein', '0:DiMa', '1:GRA', '2:Anlagen', '1:Urteile']);
});

it('collects descendants and builds the path', () => {
  expect([...topicWithDescendants(topics, 1)].sort()).toEqual([1, 2, 3, 4]);
  expect(topicPath(topics, 4)).toBe('DiMa / GRA / Anlagen');
});

it('survives cycles from old data', () => {
  const cyclic = [{ id: 1, name: 'A', parent_id: 2 }, { id: 2, name: 'B', parent_id: 1 }];
  expect(orderTopicTree(cyclic)).toHaveLength(2);
  expect(topicPath(cyclic, 1)).toBe('B / A');
});
