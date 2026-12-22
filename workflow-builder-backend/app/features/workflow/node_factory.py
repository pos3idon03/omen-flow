"""NodeFactory: creates graph-executable callables from node configs."""

from typing import Any, Callable

from app.graph.nodes.agent_node import create_agent_node
from app.graph.nodes.supervisor_node import create_supervisor_node
from app.graph.nodes.human_node import create_human_node
from app.graph.nodes.router_node import create_router_node
from app.graph.nodes.transformer_node import create_transformer_node
from app.graph.nodes.rag_node import create_rag_node
from app.graph.nodes.evaluator_node import create_evaluator_node
from app.graph.nodes.sequential_evaluator_node import create_sequential_evaluator_node
from app.graph.nodes.final_response_node import create_final_response_node
from app.graph.nodes.document_ingestion_node import create_document_ingestion_node
from app.models.nodes import CONTROL_FLOW_TYPES
from app.utils.errors import InvalidNodeConfigError
from app.utils.logger import get_logger
from app.utils.model_calls import Caller, node_of

logger = get_logger(__name__)

_FACTORY_MAP: dict[str, Callable] = {
    "agent": create_agent_node,
    "supervisor": create_supervisor_node,
    "human": create_human_node,
    "router": create_router_node,
    "transformer": create_transformer_node,
    "rag": create_rag_node,
    "evaluator": create_evaluator_node,
    "sequential_evaluator": create_sequential_evaluator_node,
    "final_response": create_final_response_node,
    "document_ingestion": create_document_ingestion_node,
}


async def create_node_callable(
    node_type: str,
    node_config: dict[str, Any],
) -> Callable:
    """Dispatch to the appropriate graph/nodes factory and return a callable.

    Each callable has signature (state: WorkflowState) -> dict.
    Control-flow nodes (start/end) should never reach this function;
    the compiler skips them before calling the factory.
    """
    if node_type in CONTROL_FLOW_TYPES:
        raise InvalidNodeConfigError(
            node_type,
            "Control-flow nodes (start/end) do not produce callables",
        )
    factory = _FACTORY_MAP.get(node_type)
    if factory is None:
        raise InvalidNodeConfigError(
            node_type,
            f"No factory registered. Valid types: {', '.join(_FACTORY_MAP)}",
        )
    logger.info("Creating callable for node type '%s'", node_type)
    name = node_config.get("node_name") or node_type
    return node_of(
        Caller("node", name, name, node_type, workflow_name=node_config.get("_workflow_name") or ""), await factory(node_config),
    )
