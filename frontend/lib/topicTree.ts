/** Topics als Baum: Reihenfolge mit Tiefe, Nachfahren und Pfad (Gegenstück zu backend/services/topic_scope.py). */
export interface TreeTopic {
  id: number;
  name: string;
  parent_id?: number | null;
}

export function orderTopicTree<T extends TreeTopic>(topics: T[]): Array<{ topic: T; depth: number }> {
  const ids = new Set(topics.map(topic => topic.id));
  const children = new Map<number | null, T[]>();
  for (const topic of topics) {
    const parent = topic.parent_id != null && ids.has(topic.parent_id) ? topic.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), topic]);
  }
  for (const list of children.values()) list.sort((a, b) => a.name.localeCompare(b.name, 'de'));
  const ordered: Array<{ topic: T; depth: number }> = [];
  const seen = new Set<number>();
  const visit = (parent: number | null, depth: number) => {
    for (const topic of children.get(parent) ?? []) {
      if (seen.has(topic.id)) continue;
      seen.add(topic.id);
      ordered.push({ topic, depth });
      visit(topic.id, depth + 1);
    }
  };
  visit(null, 0);
  // Zyklen aus Altdaten erscheinen trotzdem, auf oberster Stufe.
  for (const topic of topics) if (!seen.has(topic.id)) ordered.push({ topic, depth: 0 });
  return ordered;
}

/** Das Topic und alle darunter; als Eltern eines Topics kommen sie nicht in Frage. */
export function topicWithDescendants(topics: TreeTopic[], id: number): Set<number> {
  const found = new Set<number>([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const topic of topics) {
      if (topic.parent_id != null && found.has(topic.parent_id) && !found.has(topic.id)) {
        found.add(topic.id);
        grew = true;
      }
    }
  }
  return found;
}

export function topicPath(topics: TreeTopic[], id: number): string {
  const byId = new Map(topics.map(topic => [topic.id, topic]));
  const names: string[] = [];
  const seen = new Set<number>();
  let current = byId.get(id);
  while (current && !seen.has(current.id)) {
    seen.add(current.id);
    names.unshift(current.name);
    current = current.parent_id != null ? byId.get(current.parent_id) : undefined;
  }
  return names.join(' / ');
}
