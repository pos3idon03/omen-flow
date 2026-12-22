import AgentNode from './AgentNode';
import RouterNode from './RouterNode';
import HumanNode from './HumanNode';
import TransformerNode from './TransformerNode';
import StartNode from './StartNode';
import EndNode from './EndNode';
import TriggerNode from './TriggerNode';

export const nodeTypes = {
  agent: AgentNode,
  router: RouterNode,
  human: HumanNode,
  transformer: TransformerNode,
  start: StartNode,
  end: EndNode,
  trigger: TriggerNode,
};
