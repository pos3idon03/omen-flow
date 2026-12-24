import { useState, type ReactNode } from 'react';
import TopBar from '../components/layout/TopBar';
import {
  NODE_TYPE_COLORS,
  NODE_TYPE_LABELS,
  STRATEGY_LABELS,
} from '../types/node';
import { NODE_TYPE_DESCRIPTIONS } from '../utils/nodeDefaults';
import { EDGE_COLOR_APPROVED, EDGE_COLOR_NORMAL, EDGE_COLOR_REJECTED } from '../utils/flowHelpers';
import type { NodeType, ReasoningStrategy } from '../types/node';

function CollapsibleSection({
  title,
  defaultOpen = true,
  children,
}: {
  title: string;
  defaultOpen?: boolean;
  children: ReactNode;
}) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-2 w-full text-left group"
      >
        <svg
          className={`w-4 h-4 text-ink-muted transition-transform duration-200 ${open ? 'rotate-90' : ''}`}
          viewBox="0 0 20 20"
          fill="currentColor"
        >
          <path
            fillRule="evenodd"
            d="M7.21 14.77a.75.75 0 01.02-1.06L11.168 10 7.23 6.29a.75.75 0 111.04-1.08l4.5 4.25a.75.75 0 010 1.08l-4.5 4.25a.75.75 0 01-1.06-.02z"
            clipRule="evenodd"
          />
        </svg>
        <h2 className="text-xl font-semibold text-ink group-hover:text-accent-ink transition-colors">
          {title}
        </h2>
      </button>
      {open && <div className="mt-4">{children}</div>}
    </section>
  );
}

const EXECUTION_MODES = [
  {
    name: 'Solo',
    description:
      'ReAct loop: the LLM is invoked, inspects for tool_calls, executes them, and repeats until it produces a final text answer or hits MAX_TOOL_ROUNDS. No configuration changes for existing users. Remains the default when execution_mode is omitted.',
  },
  {
    name: 'Plan & Execute',
    description:
      'Two-phase approach for complex, multi-step tasks: (1) Planning — the LLM generates a structured step-by-step plan (list of steps). (2) Execution — each step is executed as a mini ReAct loop with tool access. (3) Synthesis — a final LLM call combines all step results into a coherent answer. Config: max_plan_steps (default 5).',
  },
  {
    name: 'Team (Crew)',
    description:
      'CrewAI-inspired pattern where a single agent node internally orchestrates multiple sub-agents that collaborate on a task. The user defines a team of roles within a single agent node. Internally: an internal coordinator, team members with role prompts and optional tool subsets, delegation chains supported. Config: members (name, role, tools), delegation (allow/deny), max_rounds.',
  },
  {
    name: 'Debate / Consensus',
    description:
      'Multiple perspectives argue for/against a position across rounds and converge on an answer. Useful for high-stakes decisions, risk assessment, and balanced analysis. Each perspective generates an argument based on its assigned stance; perspectives see each other\'s arguments and refine their positions. After max rounds or early convergence, a synthesis step resolves the debate. Consensus strategies: synthesis (balanced merge), majority (most-agreed position), strongest (best-argued perspective). Config: perspectives (name, stance), max_rounds (default 3), consensus_strategy.',
  },
  {
    name: 'Code Executor',
    description:
      'The agent can write and execute code in a sandboxed environment. Useful for data analysis, calculations, and programmatic tasks. LLM generates code (Python by default), code is executed in an isolated sandbox, execution results are fed back to the LLM, which refines or produces the final answer.',
  },
];

const NODE_ORDER: NodeType[] = ['trigger', 'start', 'agent', 'transformer', 'router', 'human', 'end'];

const WHEN_TO_USE: Partial<Record<NodeType, string>> = {
  agent:
    'Choose it when the step needs judgement or language: read a document, search, write, use a tool. Its knowledge, files and tools are set on the agent itself, so no extra step is needed for them.',
  transformer:
    'Choose it when the result must be the same every time: add up, compare with a limit, change a format. You describe it, the AI writes it, and it runs only after you approved the code.',
  router:
    'Choose it when the next step depends on the result. By rule: the first rule that fits wins, for example "status is ok". By decision model: for a question that no simple rule answers, such as what a message is about.',
  human:
    'Choose it when a person must agree before the workflow goes on. The reviewer sees what the steps before produced. A comment on a rejection goes along to the next step. You can set after how long a request expires. After 3 in a row in one run, the next request waits without a limit.',
};

const ARROWS = [
  { name: 'Plain arrow', color: EDGE_COLOR_NORMAL, description: 'The next step always follows. Agents, Code steps and Start have one arrow out.' },
  { name: 'Arrows of a Decision', color: EDGE_COLOR_NORMAL, description: 'Draw one to each step it can choose. The rule that takes an arrow is written on it.' },
  { name: 'Approved', color: EDGE_COLOR_APPROVED, description: 'Followed when the reviewer approves. Without it the run ends there.' },
  { name: 'Rejected', color: EDGE_COLOR_REJECTED, description: 'Followed when the reviewer rejects, or does not answer in time. It may lead back to an earlier step, which then gets the comment. Without it the run ends there.' },
];

const STRATEGY_DETAILS: Record<ReasoningStrategy, string> = {
  cot: 'Step-by-step reasoning before the final answer. Best for math, logic, and multi-step analysis.',
  cod: 'Iterative drafting with minimal notes (5 words max per step). Faster token usage with comparable accuracy.',
  tot: 'Generate multiple reasoning paths and select the best one. Good for problems with multiple valid approaches.',
  aot: 'Break problems into smallest independent atomic sub-problems. Effective for complex, decomposable tasks.',
  ltm: 'Solve sub-problems from easiest to hardest, building on prior solutions. Good for graduated difficulty.',
  'self-consistent': 'Generate three reasoning paths and take the consensus answer. Reduces random errors.',
  'self-refine': 'Answer, critique, then refine. Produces higher-quality output through self-evaluation.',
  reflexion: 'Concise answer, brief critique, then refined answer. Balanced quality-to-token ratio.',
};

export default function DocumentationPage() {
  return (
    <div className="flex flex-col h-full bg-canvas">
      <TopBar title="Documentation" />
      <main className="flex-1 overflow-y-auto p-4 md:p-6">
        <div className="max-w-3xl mx-auto space-y-12">
          {/* Section 1: Agent Execution Modes */}
          <CollapsibleSection title="Agent Execution Modes">
            <p className="text-sm text-ink-muted mb-6">
              Agent nodes support configurable execution patterns. All modes share
              the same WorkflowState contract (messages, actions, invocations),
              making them transparent to the rest of the LangGraph orchestration
              layer.
            </p>
            <div className="space-y-4">
              {EXECUTION_MODES.map((mode) => (
                <div
                  key={mode.name}
                  className="bg-surface border border-line rounded-lg p-4"
                >
                  <h3 className="text-base font-semibold text-ink mb-2">
                    {mode.name}
                  </h3>
                  <p className="text-sm text-ink leading-relaxed">
                    {mode.description}
                  </p>
                </div>
              ))}
            </div>
          </CollapsibleSection>

          {/* Section 2: Steps and arrows of a workflow */}
          <CollapsibleSection title="Steps and Arrows of a Workflow">
            <h3 className="text-base font-semibold text-ink mb-2">Let the AI propose one</h3>
            <p className="text-sm text-ink-muted mb-8">
              You need not draw a workflow yourself. As a Builder, press <strong className="font-medium text-ink">Plan with AI</strong> on
              the Workflows page and say what should happen. The planner asks what it needs to know, and shows the steps as
              a diagram with a reason for each. Ask for changes until it fits, and approve it. Then create the workflow, or
              download it as a file for the import. Nothing is created before you approve. For a step that makes images or
              videos, the planner proposes a model with its options and says what one costs, when the price is known.
            </p>
            <h3 className="text-base font-semibold text-ink mb-2">Change a workflow with the AI</h3>
            <p className="text-sm text-ink-muted mb-8">
              Open the workflow and press <strong className="font-medium text-ink">Change with AI</strong>. Say what should be
              different, and you get a list: which step to open, which field to change, and the new text to copy. You make each
              change yourself and tick it. Nothing in this workflow is changed for you. With{' '}
              <strong className="font-medium text-ink">Create a changed copy</strong> you get a new workflow with all the
              changes, and this one stays as it is.
            </p>

            <h3 className="text-base font-semibold text-ink mt-2 mb-3">
              Steps
            </h3>
            <div className="space-y-3 mb-8">
              {NODE_ORDER.map((type) => (
                <div
                  key={type}
                  className="flex items-start gap-3 bg-surface border border-line rounded-lg p-3"
                >
                  <span
                    className="shrink-0 w-3 h-3 rounded-full mt-1"
                    style={{ backgroundColor: NODE_TYPE_COLORS[type] }}
                  />
                  <div>
                    <p className="text-sm font-medium text-ink">
                      {NODE_TYPE_LABELS[type]}
                    </p>
                    <p className="text-xs text-ink-subtle mt-0.5">
                      {NODE_TYPE_DESCRIPTIONS[type]}.
                    </p>
                    {WHEN_TO_USE[type] && <p className="text-sm text-ink-muted mt-1">{WHEN_TO_USE[type]}</p>}
                  </div>
                </div>
              ))}
            </div>

            <h3 className="text-base font-semibold text-ink mb-2">Two ways to ask a person</h3>
            <p className="text-sm text-ink-muted mb-8">
              An Approval step stops the whole flow and lets the answer choose the way. To ask only before an agent uses
              one tool, such as sending an email, put a guard on that tool in the Skills tab of the agent: the agent
              waits, and then goes on with its work.
            </p>

            <h3 className="text-base font-semibold text-ink mt-6 mb-3">
              Arrows
            </h3>
            <div className="space-y-3">
              {ARROWS.map((edge) => (
                <div
                  key={edge.name}
                  className="flex items-start gap-3 bg-surface border border-line rounded-lg p-3"
                >
                  <span
                    className="shrink-0 w-3 h-3 rounded-full mt-1"
                    style={{ backgroundColor: edge.color }}
                  />
                  <div>
                    <p className="text-sm font-medium text-ink">
                      {edge.name}
                    </p>
                    <p className="text-xs text-ink-subtle mt-0.5">
                      {edge.description}
                    </p>
                  </div>
                </div>
              ))}
            </div>
          </CollapsibleSection>

          <CollapsibleSection title="Templates / Artifacts">
            <p className="text-sm text-ink-muted mb-3">
              Images, logos, color palettes and documents are stored once under Settings and used in all agents and
              workflows. Choose them in the tab <strong className="font-medium text-ink">Templates / Artifacts</strong> of
              an agent or a step, or upload a new one there. Everyone who can sign in to the builder can see them.
            </p>
            <ul className="list-disc space-y-1.5 pl-4 text-sm text-ink-muted marker:text-ink-subtle">
              <li>Write a good description: agents and planners choose by it.</li>
              <li>An agent that makes images gets chosen images as references, if its model takes them, and colors as codes.</li>
              <li>The app puts the logo onto the finished image, in the corner and size you choose. It is not sent to the model.</li>
              <li>An agent that makes videos takes one image as the first frame, if its model can. It uses no logo.</li>
            </ul>
          </CollapsibleSection>

          {/* Section 3: Reasoning Strategies */}
          <CollapsibleSection title="Reasoning Strategies">
            <p className="text-sm text-ink-muted mb-4">
              Strategies append a reasoning instruction to the system prompt,
              guiding how the LLM approaches the task. Available on agents
              via the Config tab.
            </p>
            <div className="space-y-2">
              {(Object.entries(STRATEGY_LABELS) as [ReasoningStrategy, string][]).map(
                ([key, label]) => (
                  <div
                    key={key}
                    className="flex items-start gap-3 bg-surface border border-line rounded-lg p-3"
                  >
                    <span className="shrink-0 text-xs font-mono text-accent-ink bg-accent-soft border border-accent/40 px-2 py-0.5 rounded mt-0.5">
                      {key}
                    </span>
                    <div>
                      <p className="text-sm font-medium text-ink">
                        {label}
                      </p>
                      <p className="text-xs text-ink-subtle mt-0.5">
                        {STRATEGY_DETAILS[key]}
                      </p>
                    </div>
                  </div>
                ),
              )}
            </div>
          </CollapsibleSection>
        </div>
      </main>
    </div>
  );
}
