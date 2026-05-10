import AgentNode from './AgentNode';
import SupervisorNode from './SupervisorNode';
import RouterNode from './RouterNode';
import HumanNode from './HumanNode';
import TransformerNode from './TransformerNode';
import StartNode from './StartNode';
import EndNode from './EndNode';
import TriggerNode from './TriggerNode';
import RAGNode from './RAGNode';
import DocumentIngestionNode from './DocumentIngestionNode';

export const nodeTypes = {
  agent: AgentNode,
  supervisor: SupervisorNode,
  router: RouterNode,
  human: HumanNode,
  transformer: TransformerNode,
  start: StartNode,
  end: EndNode,
  trigger: TriggerNode,
  rag: RAGNode,
  document_ingestion: DocumentIngestionNode,
};
