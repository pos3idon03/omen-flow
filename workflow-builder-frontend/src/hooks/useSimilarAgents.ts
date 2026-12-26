import { useCallback, useRef, useState } from 'react';
import { findSimilarAgents } from '../api/agents';
import type { SimilarAgent } from '../types/agent';

/** Looks for agents that may already do what somebody describes, before they build another one. */
export function useSimilarAgents() {
  const [similar, setSimilar] = useState<SimilarAgent[]>([]);
  const [looking, setLooking] = useState(false);
  const lookedFor = useRef('');
  /** Of the newest look: an older one, or one of a window that was closed, says nothing any more. */
  const turn = useRef(0);

  const forget = useCallback(() => {
    turn.current += 1;
    lookedFor.current = '';
    setSimilar([]);
    setLooking(false);
  }, []);

  /**
   * What was found, or null when it does not matter any more. A text is looked for once: the second time the person
   * has seen the answer and goes on. A failure finds nothing.
   */
  const look = useCallback(async (text: string): Promise<SimilarAgent[] | null> => {
    const wish = text.trim().slice(0, 4000);
    if (!wish || wish === lookedFor.current) return [];
    turn.current += 1;
    const mine = turn.current;
    setLooking(true);
    const found = await findSimilarAgents(wish).catch(() => []);
    if (mine !== turn.current) return null;
    lookedFor.current = wish;
    setSimilar(found);
    setLooking(false);
    return found;
  }, []);

  return { similar, looking, look, forget };
}
