import { useCallback, useEffect, useRef, useState } from 'react';
import { ClipboardCheck, Palette, Wrench } from 'lucide-react';
import Button from '../shared/Button';
import PlannerChat from '../planner/PlannerChat';
import { getPlannerConversation, startAgentPlanner } from '../../api/agents';
import { useTemplateStore } from '../../stores/templateStore';
import { CATEGORIES } from '../../utils/artifacts';
import { usePlanner } from '../../hooks/usePlanner';
import { parsePlannedPrompt, type PlannedPrompt } from '../../utils/parsePlannedPrompt';
import type {
  AgentPlannerRequest,
  AgentPlannerStreamEvent,
  PlannerAnalysis,
  PlannerConversation,
  PlannerConversationMessage,
  PlannerRecommendedArtifact,
  PlannerRecommendedTool,
  PlannerToolSelection,
} from '../../types/agent';
import type { PlannerLine } from '../../types/planner';

interface AgentPlannerChatPanelProps {
  initialIntent?: string;
  conversationId: string | null;
  onConversationCreated?: (id: string) => void;
  /** With the text that a new conversation begins with. */
  onBegin?: (text: string) => void;
  onUsePrompt?: (prompt: PlannedPrompt) => void;
  /** False while another panel is shown in its place. */
  active?: boolean;
}

interface ChatLine extends PlannerLine {
  /** The tools that the person ticked for this answer, and what it was made from. Not known in an older conversation. */
  tools?: PlannerRecommendedTool[];
  /** All that were recommended for it, also those that the person left out. */
  artifacts?: PlannerRecommendedArtifact[] | null;
  analysis?: PlannerAnalysis;
}

const PHASES: Record<string, string> = {
  prompt_generator: 'Generating Prompt',
  analysis: 'Analyzing Intent',
  synthesis: 'Synthesizing Prompt',
};

/** A choice of tools is shown as such while it is open, not as a message. */
async function readConversation(id: string): Promise<PlannerConversation> {
  const talk = await getPlannerConversation(id);
  return { ...talk, messages: talk.messages.filter((m) => m.metadata?.type !== 'tool_selection') };
}

const lineOf = ({ role, content, metadata }: PlannerConversationMessage): ChatLine => ({
  role,
  content,
  tools: metadata?.recommended_tools,
  artifacts: metadata?.recommended_artifacts,
  analysis: metadata?.analysis,
});

/** The lines of the log for an event about a phase. */
function logged({ type, phase, content }: AgentPlannerStreamEvent): string[] {
  if (type === 'phase_update') return content ? [content] : [];
  return [`${type === 'phase_start' ? 'Start' : 'Done'}: ${phase || 'unknown'}`];
}

interface ChoiceCardProps {
  name: string;
  kind?: string;
  reason: string;
  checked: boolean;
  onToggle: () => void;
}

function ChoiceCard({ name, kind, reason, checked, onToggle }: ChoiceCardProps) {
  return (
    <label className="flex items-start gap-2 cursor-pointer rounded border border-line bg-surface p-2">
      <input type="checkbox" className="mt-0.5" checked={checked} onChange={onToggle} />
      <span className="flex flex-col gap-0.5 min-w-0 break-words">
        <span className="text-xs font-medium text-ink">{name}</span>
        {kind && <span className="text-xs text-ink-subtle">{kind}</span>}
        <span className="text-xs text-ink-muted">{reason}</span>
      </span>
    </label>
  );
}

/** The set with the item, or without it when it was there. */
function toggled(set: Set<string>, item: string): Set<string> {
  const next = new Set(set);
  if (!next.delete(item)) next.add(item);
  return next;
}

const isLogo = ({ category }: PlannerRecommendedArtifact) => category === 'logo';

/** All but the logos, and one logo: the one that the person ticked, or else the first. `choices` has what the person decided, by id. */
function tickedOf(artifacts: PlannerRecommendedArtifact[], choices: Record<string, boolean>): PlannerRecommendedArtifact[] {
  const logos = artifacts.filter(isLogo);
  const logo = logos.find(({ id }) => choices[id]) ?? logos[0];
  return artifacts.filter((one) => (!isLogo(one) || one === logo) && choices[one.id] !== false);
}

/** The planner that writes the prompt of an agent. */
export default function AgentPlannerChatPanel({
  initialIntent = '',
  conversationId,
  onConversationCreated,
  onBegin,
  onUsePrompt,
  active = true,
}: AgentPlannerChatPanelProps) {
  const [toolSelection, setToolSelection] = useState<PlannerToolSelection | null>(null);
  const [selectedToolSet, setSelectedToolSet] = useState<Set<string>>(new Set());
  /** Of recommended artifacts, see `tickedOf`. The server does not keep them, so they can also be made at the answer. */
  const [choices, setChoices] = useState<Record<string, boolean>>({});
  const fetchTemplates = useTemplateStore((s) => s.fetchTemplates);
  const autoStartedRef = useRef(false);

  const choose = useCallback((selection: PlannerToolSelection | null) => {
    setToolSelection(selection);
    setSelectedToolSet(new Set(selection?.recommended_tools?.map((t) => t.name)));
  }, []);

  const chat = usePlanner<AgentPlannerRequest, PlannerConversation, ChatLine, AgentPlannerStreamEvent>({
    conversationId,
    onConversationCreated,
    initialText: initialIntent,
    start: startAgentPlanner,
    read: readConversation,
    lineOf,
    resultIn: (event) => {
      if (event.type === 'awaiting_tool_selection') {
        choose(event);
        return null;
      }
      if (event.type !== 'result' || !event.content) return undefined;
      choose(null);
      return {
        role: 'assistant',
        content: event.content,
        tools: event.recommended_tools,
        artifacts: event.recommended_artifacts,
        analysis: event.analysis,
      };
    },
    onOpen: (talk) => {
      choose(talk?.tool_selection ?? null);
      if (!talk) setChoices({});
    },
    isAnswered: (talk) => !!talk.tool_selection,
    outdatedCodes: ['choice_not_open'],
  });
  const { messages, running, ask, say } = chat;

  const last = messages[messages.length - 1];
  const analysis = toolSelection?.analysis ?? last?.analysis;
  const proposedTools = toolSelection?.recommended_tools ?? [];
  const usedTools = last?.tools ?? [];
  const artifacts = (toolSelection ?? { recommended_artifacts: last?.artifacts }).recommended_artifacts ?? [];
  const ticked = tickedOf(artifacts, choices);
  const hasArtifacts = messages.some((line) => line.artifacts?.length) || artifacts.length > 0;
  const log = chat.progress.flatMap(logged);
  const phase = chat.progress.filter((event) => event.type === 'phase_start').pop()?.phase ?? '';

  const runPlanner = useCallback((text: string) => {
    if (!say(text, (intent) => ({ intent, include_tool_recommendations: true }))) return;
    choose(null);
    if (!conversationId) onBegin?.(text);
  }, [choose, say, conversationId, onBegin]);

  const runPlannerSynthesis = () => {
    const intent = messages.filter((m) => m.role === 'user').pop()?.content;
    if (!toolSelection || running || !intent) return;
    void ask({
      intent,
      include_tool_recommendations: true,
      selected_tool_names: Array.from(selectedToolSet),
    });
  };

  useEffect(() => {
    if (!initialIntent.trim() || autoStartedRef.current) return;
    // Not from an effect that React runs twice: the first request would be one that nobody follows.
    const timer = setTimeout(() => {
      autoStartedRef.current = true;
      runPlanner(initialIntent);
    });
    return () => clearTimeout(timer);
  }, [initialIntent, runPlanner]);

  // "Use this prompt" has to know which of the chosen ones is a logo, and what is still stored.
  useEffect(() => {
    if (hasArtifacts) void fetchTemplates();
  }, [hasArtifacts, fetchTemplates]);

  const chooseArtifacts = (isChosen: (one: PlannerRecommendedArtifact) => boolean) =>
    setChoices((prev) => ({ ...prev, ...Object.fromEntries(artifacts.map((one) => [one.id, isChosen(one)])) }));

  const toggleArtifact = (own: PlannerRecommendedArtifact) => {
    const isTicked = !ticked.includes(own);
    chooseArtifacts((one) => (one === own ? isTicked : ticked.includes(one) && !(isTicked && isLogo(own) && isLogo(one))));
  };

  const selectAll = () => {
    setSelectedToolSet(new Set(proposedTools.map((t) => t.name)));
    const logo = ticked.find(isLogo) ?? artifacts.find(isLogo);
    chooseArtifacts((one) => !isLogo(one) || one === logo);
  };

  const clearAll = () => {
    setSelectedToolSet(new Set());
    chooseArtifacts(() => false);
  };

  /** "Use this prompt", at an answer that is one. */
  const useButton = (line: ChatLine) => {
    const planned = onUsePrompt ? parsePlannedPrompt(line.content) : null;
    return planned && (
      <Button
        size="sm"
        type="button"
        onClick={() => onUsePrompt?.({
          ...planned,
          tools: line.tools?.map((t) => t.name) ?? planned.tools,
          artifacts: tickedOf(line.artifacts ?? [], choices),
        })}
      >
        <ClipboardCheck size={12} />
        Use this prompt
      </Button>
    );
  };

  const artifactCards = artifacts.map((one) => (
    <ChoiceCard
      key={one.id}
      name={one.name}
      kind={CATEGORIES.find(({ value }) => value === one.category)?.label ?? one.category}
      reason={one.reason}
      checked={ticked.includes(one)}
      onToggle={() => toggleArtifact(one)}
    />
  ));
  const oneLogo = artifacts.filter(isLogo).length > 1 && (
    <p className="my-2 text-xs text-ink-muted">An agent has one logo. Tick the one that fits.</p>
  );

  return (
    <PlannerChat
      chat={chat}
      title="Agent Planner"
      doing={PHASES[phase] || phase}
      onSend={() => runPlanner(chat.input)}
      sendLabel="Generate"
      boxLabel="What the agent should do"
      placeholder="Describe what the agent should do..."
      isClosed={!!toolSelection}
      actionsOf={useButton}
      active={active}
    >
      {log.length > 0 && (
        <div className="rounded-lg border border-line bg-surface-sunken/60 p-2">
          <p className="text-xs text-ink-subtle mb-1">Reasoning progress</p>
          <div className="space-y-1">
            {log.map((line, idx) => (
              <p key={idx} className="text-xs text-ink-muted">{line}</p>
            ))}
          </div>
        </div>
      )}

      {toolSelection && (
        <div className="rounded-lg border border-accent/40 bg-accent-soft p-3 space-y-3">
          <div className="flex items-center gap-1.5">
            <Wrench size={12} className="text-accent-ink" />
            <p className="text-xs font-medium text-accent-ink">Confirm MCP tools</p>
          </div>
          <p className="text-xs text-ink-muted">{toolSelection.message || 'Select which MCP tools to include in the agent prompt, then confirm.'}</p>
          <div className="space-y-2 max-h-48 overflow-y-auto">
            {proposedTools.length === 0 ? (
              <p className="text-xs text-ink-muted">
                No tools were proposed for this intent. You can still generate a prompt without MCP tools.
              </p>
            ) : (
              proposedTools.map((tool) => (
                <ChoiceCard
                  key={tool.name}
                  name={tool.name}
                  reason={tool.reason}
                  checked={selectedToolSet.has(tool.name)}
                  onToggle={() => setSelectedToolSet((prev) => toggled(prev, tool.name))}
                />
              ))
            )}
          </div>
          {artifacts.length > 0 && (
            <fieldset className="min-w-0">
              <legend className="mb-2 text-xs font-medium text-accent-ink">Templates / Artifacts</legend>
              {oneLogo}
              <div className="space-y-2 max-h-48 overflow-y-auto">{artifactCards}</div>
            </fieldset>
          )}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" type="button" onClick={selectAll}>
              Select all
            </Button>
            <Button size="sm" variant="secondary" type="button" onClick={clearAll}>
              Clear all
            </Button>
            <Button
              size="sm"
              type="button"
              onClick={runPlannerSynthesis}
              disabled={running}
            >
              Generate prompt
            </Button>
          </div>
        </div>
      )}

      {analysis && (
        <div className="rounded-lg border border-line bg-surface-sunken/60 p-3 space-y-2">
          <p className="text-xs font-medium text-ink-subtle">Analysis</p>
          <div className="space-y-1.5">
            <div>
              <span className="text-xs text-ink-muted font-medium">Logic Archetype: </span>
              <span className="text-xs text-accent-ink">{analysis.logic_archetype.replace(/_/g, ' ')}</span>
            </div>
            {analysis.failure_points.length > 0 && (
              <div>
                <p className="text-xs text-ink-muted font-medium mb-0.5">Critical Failure Points:</p>
                <ul className="list-disc list-inside space-y-0.5">
                  {analysis.failure_points.map((fp, i) => (
                    <li key={i} className="text-xs text-ink-muted">{fp}</li>
                  ))}
                </ul>
              </div>
            )}
            {analysis.negative_constraints.length > 0 && (
              <div>
                <p className="text-xs text-ink-muted font-medium mb-0.5">Negative Constraints:</p>
                <ul className="list-disc list-inside space-y-0.5">
                  {analysis.negative_constraints.map((nc, i) => (
                    <li key={i} className="text-xs text-ink-muted">{nc}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      )}

      {!toolSelection && usedTools.length > 0 && (
        <div className="rounded-lg border border-accent/40 bg-accent-soft p-3 space-y-2">
          <div className="flex items-center gap-1.5">
            <Wrench size={12} className="text-accent-ink" />
            <p className="text-xs font-medium text-accent-ink">Tools in this prompt</p>
          </div>
          <div className="space-y-1.5">
            {usedTools.map((tool, idx) => (
              <div key={idx} className="flex flex-col gap-0.5">
                <span className="text-xs font-medium text-ink">{tool.name}</span>
                <span className="text-xs text-ink-muted">{tool.reason}</span>
              </div>
            ))}
          </div>
        </div>
      )}

      {!toolSelection && artifacts.length > 0 && (
        <fieldset className="min-w-0 rounded-lg border border-accent/40 bg-accent-soft p-3">
          <legend className="sr-only">Templates / Artifacts for this agent</legend>
          <div aria-hidden className="flex items-center gap-1.5">
            <Palette size={12} className="text-accent-ink" />
            <p className="text-xs font-medium text-accent-ink">Templates / Artifacts for this agent</p>
          </div>
          <p className="my-2 text-xs text-ink-muted">"Use this prompt" adds those that are ticked.</p>
          {oneLogo}
          <div className="space-y-2">{artifactCards}</div>
        </fieldset>
      )}
    </PlannerChat>
  );
}
