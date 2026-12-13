import { describe, expect, it } from 'vitest';
import { parsePlannedPrompt } from '../utils/parsePlannedPrompt';
import { ANSWER, STRUCTURE } from './plannedPrompt';

describe('an answer of the planner', () => {
  it('is divided only at its numbered headings', () => {
    expect(parsePlannedPrompt(ANSWER)).toEqual({
      fields: {
        role: '#### Identity\nYou are a business planner.\n\n#### Persona\nCareful, direct',
        task: '**Step 1:** Ask for the market.\n**Step 2:** If nothing is known, search with Word.',
        constraints: '#### Negative Constraints\n- Never invent a number.',
        structure: STRUCTURE,
      },
      tools: ['Word', 'Crystal Ball'],
    });
    expect(STRUCTURE).toMatch(/^```markdown\n# Business Plan[^]*## Role\n#### Quality Self-Check$/);
  });

  it.each([
    ['another level and case', '# SECTION 1: ROLE\nA\n## section 2: sop\nB'],
    ['spaces round the colon', '### Section 1 : Role \nA\n###  Section 2:SOP\nB'],
    ['bold headings and Windows lines', '### **Section 1: Role**\r\nA\r\n### **Section 2: SOP**\r\nB'],
    ['lines between the sections', '### Section 1: Role\nA\n\n---\n\n### Section 2: SOP\nB\n\n---\n'],
    ['a sentence before', 'Here it is.\n\n### Section 1: Role\nA\n### Section 2: SOP\nB'],
  ])('is read with %s', (_what, answer) => {
    expect(parsePlannedPrompt(answer)).toEqual({ fields: { role: 'A', task: 'B' }, tools: [] });
  });

  it('gives no field for a section that is missing or empty', () => {
    const read = parsePlannedPrompt('### Section 1: Role\nA\n### Section 2: SOP\nB\n### Section 3: Constraints\n\n### Section 4: Output Structure\nD');
    expect(read?.fields).toEqual({ role: 'A', task: 'B', structure: 'D' });
  });

  it.each([
    'Select which of the proposed MCP tools to include.',
    '## Role\nYou are\n## SOP\nStep 1',
    '### Section 1: Role\nA\n### Section 2: SOP\n',
    '### Section 2: SOP\nB',
  ])('is no prompt without both Role and SOP: %j', (answer) => {
    expect(parsePlannedPrompt(answer)).toBeNull();
  });

  it.each([
    ['- **Word**: for text\n* `Excel` - for tables\n1. **Maps:** for places\n- e-mail', ['Word', 'Excel', 'Maps', 'e-mail']],
    ['**No external MCP tools are enabled for this agent.**', []],
    ['- **No external MCP tools are enabled for this agent.**', []],
  ])('names the tools of %j', (list, tools) => {
    expect(parsePlannedPrompt(`### Section 1: Role\nA\n### Section 2: SOP\nB\n### Section 5: Recommended Tools\n${list}`)?.tools).toEqual(tools);
  });
});
