import { Bot } from 'lucide-react';
import type { NodeProps } from '@xyflow/react';
import type { AgentLink } from '../../../types/node';
import BaseNode from './BaseNode';

export default function AgentNode({ data, selected }: NodeProps) {
  const d = data as Record<string, unknown>;
  const config = d.config as Record<string, unknown> | undefined;
  const badges: string[] = [];
  const link = config?.agent_link as AgentLink | undefined;
  if (link) badges.push(link.missing ? 'agent deleted' : link.version ? 'shared agent, fixed version' : 'shared agent');
  const execMode = config?.execution_mode as string | undefined;
  const modeLabels: Record<string, string> = {
    plan_execute: 'plan & execute',
    crew: 'crew',
    debate: 'debate',
    deep_agent: 'deep agent',
  };
  if (execMode && modeLabels[execMode]) badges.push(modeLabels[execMode]);
  if (execMode === 'crew') {
    const crewCfg = config?.crew_config as { members?: unknown[] } | undefined;
    if (crewCfg?.members?.length) badges.push(`${crewCfg.members.length} member(s)`);
  }
  if (execMode === 'debate') {
    const debateCfg = config?.debate_config as { perspectives?: unknown[] } | undefined;
    if (debateCfg?.perspectives?.length) badges.push(`${debateCfg.perspectives.length} perspective(s)`);
  }
  if (config?.output_format) badges.push(String(config.output_format));
  if (config?.capability) badges.push(String(config.capability));
  const skills = config?.skills as string[] | undefined;
  if (skills?.length) badges.push(`${skills.length} tool(s)`);

  return (
    <BaseNode
      nodeType="agent"
      icon={<Bot size={14} />}
      label={String(d.label || '')}
      description={String(d.description || '')}
      selected={selected}
      badges={badges}
    />
  );
}
