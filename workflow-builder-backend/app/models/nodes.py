"""Node models: base class and all specialized node types including control-flow nodes."""

import uuid
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.models.enums import ApprovalMode, Capability, ExecutionMode, Format, RouterType, TriggerService
from app.models.llm import LLMConfig
from app.models.prompt import Prompt
from app.models.tool import Tool


class BaseNode(BaseModel):
    id: uuid.UUID = Field(default_factory=uuid.uuid4)
    node_type: str
    name: str = ""
    description: str = ""


class ApprovalConfig(BaseModel):
    """Reusable approval/notification configuration for per-skill guards on agents and gate on supervisors."""
    enabled: bool = False
    notification_channel: Optional[Literal["approvals_page", "slack", "chat"]] = None
    slack_channel_id: Optional[str] = None
    slack_bot_id: Optional[str] = None
    operational_role_id: Optional[str] = None


class PlanExecuteConfig(BaseModel):
    """Settings specific to the Plan & Execute execution mode."""
    max_plan_steps: int = 5


class CrewMember(BaseModel):
    """A single member in a crew team with a dedicated role and tool subset."""
    name: str
    role: str
    tools: list[str] = Field(default_factory=list)


class CrewConfig(BaseModel):
    """Settings specific to the Team (Crew) execution mode."""
    members: list[CrewMember] = Field(default_factory=list)
    delegation: str = "deny"
    max_rounds: int = 5


class Perspective(BaseModel):
    """A single perspective in a debate with a name and assigned stance."""
    name: str
    stance: str


class DebateConfig(BaseModel):
    """Settings specific to the Debate / Consensus execution mode."""
    perspectives: list[Perspective] = Field(default_factory=list)
    max_rounds: int = 3
    consensus_strategy: str = "synthesis"


class CodeExecConfig(BaseModel):
    """Settings specific to the Code Executor execution mode."""
    language: str = "python"
    timeout_seconds: int = 30
    max_executions: int = 5
    allowed_packages: list[str] = Field(default_factory=list)


class AgentNode(BaseNode):
    node_type: Literal["agent"] = "agent"
    llm_config: Optional[LLMConfig] = None
    prompt: Optional[Prompt] = None
    skills: list[Tool] = Field(default_factory=list)
    output_format: Format = Format.MARKDOWN
    capability: Capability = Capability.READ_ONLY
    max_iterations: int = 10
    max_tool_rounds: int = 30
    tool_timeout: int = 60
    max_tool_result_chars: int = 50_000
    max_llm_retries: int = 3
    parallel_tool_calls: bool = True
    max_context_messages: int = 10
    skill_approval_configs: dict[str, ApprovalConfig] = Field(default_factory=dict)
    execution_mode: ExecutionMode = ExecutionMode.SOLO
    plan_config: Optional[PlanExecuteConfig] = None
    crew_config: Optional[CrewConfig] = None
    debate_config: Optional[DebateConfig] = None
    code_exec_config: Optional[CodeExecConfig] = None
    strategy: Optional[str] = None
    template_ids: list[str] = Field(default_factory=list)
    logo_placement: Optional[dict[str, str]] = None  # see app/features/templates/placement.py


class SupervisorNode(BaseNode):
    node_type: Literal["supervisor"] = "supervisor"
    llm_config: Optional[LLMConfig] = None
    prompt: Optional[Prompt] = None
    max_iterations: int = 10
    gate_config: Optional[ApprovalConfig] = None
    strategy: Optional[str] = None


class HumanNode(BaseNode):
    node_type: Literal["human"] = "human"
    approval_mode: ApprovalMode = ApprovalMode.INPUT
    llm_config: Optional[LLMConfig] = None
    notification_channel: Optional[Literal["approvals_page", "slack", "chat", "trigger"]] = None
    slack_channel_id: Optional[str] = None
    slack_bot_id: Optional[str] = None
    operational_role_id: Optional[str] = None


class RouterNode(BaseNode):
    node_type: Literal["router"] = "router"
    router_type: RouterType = RouterType.RULE


class TransformerNode(BaseNode):
    node_type: Literal["transformer"] = "transformer"
    transform_type: str = "json"
    # transform_type "code": an AI-generated step, which runs only while its code has the approved hash
    description_of_step: str = ""
    code: str = ""
    sample_input: str = ""
    approved_code_hash: Optional[str] = None


class StartNode(BaseNode):
    node_type: Literal["start"] = "start"


class EndNode(BaseNode):
    node_type: Literal["end"] = "end"


class TriggerNode(BaseNode):
    """Marker node indicating which trigger service type this workflow accepts.

    Actual bot tokens and email credentials are now managed globally via
    trigger channels (see ``trigger_channels`` table).
    """
    node_type: Literal["trigger"] = "trigger"
    trigger_service: TriggerService = TriggerService.CHAT


class RAGNode(BaseNode):
    """Retrieves context from a GraphRAG store for downstream agent consumption."""
    node_type: Literal["rag"] = "rag"
    rag_store_id: str = ""
    top_k: int = 5
    use_graph: bool = True
    use_vector: bool = True


class DocumentIngestionNode(BaseNode):
    """Pre-processes documents into an ephemeral RAG store for downstream agents."""
    node_type: Literal["document_ingestion"] = "document_ingestion"
    embedding_model: Optional[str] = None
    chunking_strategy: str = "fixed"
    chunk_size: int = 1000
    chunk_overlap: int = 100


class EvaluatorNode(BaseNode):
    """Quality gate that validates agent output against the plan step."""
    node_type: Literal["evaluator"] = "evaluator"


class FinalResponseNode(BaseNode):
    """Synthesises all agent outputs into a polished user response."""
    node_type: Literal["final_response"] = "final_response"









CONTROL_FLOW_TYPES: set[str] = {"start", "end", "trigger"}

USER_CREATABLE_TYPES: set[str] = {"agent", "transformer", "router", "human", "start", "end", "trigger"}

# The engine still runs them, but no workflow gets a new one.
RETIRED_TYPES: set[str] = {"supervisor", "rag", "document_ingestion"}

SYSTEM_AUTO_TYPES: set[str] = {"evaluator", "final_response"}

NODE_TYPE_MAP: dict[str, type[BaseNode]] = {
    "agent": AgentNode,
    "supervisor": SupervisorNode,
    "human": HumanNode,
    "router": RouterNode,
    "transformer": TransformerNode,
    "start": StartNode,
    "end": EndNode,
    "trigger": TriggerNode,
    "rag": RAGNode,
    "document_ingestion": DocumentIngestionNode,
    "evaluator": EvaluatorNode,
    "final_response": FinalResponseNode,
}


class NodeContainer(BaseModel):
    """Registry container holding references to all specialized nodes in a workflow."""
    agent_nodes: list[AgentNode] = Field(default_factory=list)
    supervisor_nodes: list[SupervisorNode] = Field(default_factory=list)
    human_nodes: list[HumanNode] = Field(default_factory=list)
    router_nodes: list[RouterNode] = Field(default_factory=list)
    transformer_nodes: list[TransformerNode] = Field(default_factory=list)
    start_nodes: list[StartNode] = Field(default_factory=list)
    end_nodes: list[EndNode] = Field(default_factory=list)
    trigger_nodes: list[TriggerNode] = Field(default_factory=list)
    rag_nodes: list[RAGNode] = Field(default_factory=list)

    def all_nodes(self) -> list[BaseNode]:
        return (
            self.trigger_nodes
            + self.start_nodes
            + self.agent_nodes
            + self.supervisor_nodes
            + self.human_nodes
            + self.router_nodes
            + self.transformer_nodes
            + self.rag_nodes
            + self.end_nodes
        )
