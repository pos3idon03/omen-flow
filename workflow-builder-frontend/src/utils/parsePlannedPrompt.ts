import type { PlannerRecommendedArtifact } from '../types/agent';
import type { PromptConfig } from '../types/node';

const SECTIONS = ['role', 'sop', 'constraints', 'output structure', 'recommended tools'];
const HEADING = new RegExp(`^ {0,3}#{1,6}[ \\t]*\\**section[ \\t]*(\\d)[ \\t]*:[ \\t]*(${SECTIONS.join('|')})[ \\t*]*$`, 'gim');

export interface PlannedPrompt {
  /** Only the sections that the answer has. */
  fields: Partial<Omit<PromptConfig, 'examples'>>;
  /** Names of tools. */
  tools: string[];
  /** Those that the person did not leave out. The text of an answer has none. */
  artifacts?: PlannerRecommendedArtifact[];
}

/**
 * Divides an answer of the planner (agent_planner_prompt.py of the backend). Null when it is no finished prompt.
 * Section 4 is a document with headings of its own, so only a numbered heading that comes after the last one counts.
 */
export function parsePlannedPrompt(answer: string): PlannedPrompt | null {
  const texts: (string | undefined)[] = [];
  let open = -1;
  let start = 0;
  const close = (end: number) => {
    // Models like to draw a line between the sections
    if (open >= 0) texts[open] = answer.slice(start, end).trim().replace(/(^|\n)\s*-{3,}$/, '').trim() || undefined;
  };
  for (const heading of answer.matchAll(HEADING)) {
    const section = SECTIONS.indexOf(heading[2].toLowerCase());
    if (section <= open || section + 1 !== Number(heading[1])) continue;
    close(heading.index);
    open = section;
    start = heading.index + heading[0].length;
  }
  close(answer.length);

  const [role, task, constraints, structure, tools = ''] = texts;
  if (!role || !task) return null;
  return {
    fields: { role, task, ...(constraints && { constraints }), ...(structure && { structure }) },
    tools: toolNames(tools),
  };
}

/** `- **name** — reason`: the bold text, or what stands before the dash or colon. */
function toolNames(list: string): string[] {
  return [...list.matchAll(/^(?:[-*+]|\d+[.)])[ \t]+(?:\*\*(.+?)\*\*|(.+?)(?=[ \t]+[-–—][ \t]|:|$))/gm)]
    .map(([, bold, plain]) => (bold ?? plain).replace(/`/g, '').replace(/:\s*$/, '').trim())
    .filter((name) => name && !/^no external mcp tools/i.test(name));
}
