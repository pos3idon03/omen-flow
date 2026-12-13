/** An answer of the planner as the models write it: section 4 holds a document with headings of its own. */
export const ANSWER = `### Section 1: Role
#### Identity
You are a business planner.

#### Persona
Careful, direct

### Section 2: SOP
**Step 1:** Ask for the market.
**Step 2:** If nothing is known, search with Word.

### Section 3: Constraints
#### Negative Constraints
- Never invent a number.

### Section 4: Output Structure
\`\`\`markdown
# Business Plan
## 1. Executive Summary
## Constraints
- Budget
### Section 2: Market
\`\`\`
## Role
#### Quality Self-Check

### Section 5: Recommended Tools
- **Word** — writes the plan
  - only at the end
- **Crystal Ball** — looks ahead`;

export const STRUCTURE = ANSWER.split('Output Structure\n')[1].split('\n\n### Section 5')[0];
