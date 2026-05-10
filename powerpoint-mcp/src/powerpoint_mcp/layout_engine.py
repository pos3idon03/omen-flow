"""Layered graph layout algorithm for automatic diagram positioning.

Assigns nodes to layers via topological sort, then distributes them
within each layer to minimize edge crossings and produce a clean
hierarchical layout suitable for flowcharts and data-flow diagrams.

Also provides linear process layout and grid alignment utilities.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field


@dataclass
class LayoutNode:
    id: str
    layer: int = 0
    column: int = 0
    x: float = 0.0
    y: float = 0.0
    width: float = 2.5
    height: float = 1.2


@dataclass
class LayoutEdge:
    from_id: str
    to_id: str
    label: str | None = None


@dataclass
class LayoutResult:
    nodes: dict[str, LayoutNode] = field(default_factory=dict)
    edges: list[LayoutEdge] = field(default_factory=list)
    total_width: float = 0.0
    total_height: float = 0.0


@dataclass
class ProcessStep:
    """Positioned step in a linear process diagram."""
    index: int
    label: str
    x: float
    y: float
    width: float
    height: float


@dataclass
class ProcessLayout:
    """Result of a linear process diagram layout."""
    steps: list[ProcessStep] = field(default_factory=list)
    total_width: float = 0.0
    total_height: float = 0.0
    title_y: float = 0.3


@dataclass
class GridCell:
    """A shape's target position after grid alignment."""
    shape_index: int
    x: float
    y: float
    width: float
    height: float


@dataclass
class GridAlignmentResult:
    """Result of auto-aligning shapes to a grid."""
    cells: list[GridCell] = field(default_factory=list)
    columns: int = 0
    rows: int = 0


def compute_layout(
    node_ids: list[str],
    edges: list[tuple[str, str, str | None]],
    *,
    direction: str = "top_to_bottom",
    node_width: float = 2.5,
    node_height: float = 1.2,
    spacing_x: float = 1.0,
    spacing_y: float = 1.0,
    margin_top: float = 1.0,
    margin_left: float = 0.5,
    slide_width: float = 13.333,
) -> LayoutResult:
    """Compute positions for a directed graph using layered layout.

    Args:
        node_ids: Ordered list of unique node identifiers.
        edges: List of (from_id, to_id, label) tuples.
        direction: "top_to_bottom" or "left_to_right".
        node_width / node_height: Default node dimensions in inches.
        spacing_x / spacing_y: Gap between nodes in inches.
        margin_top / margin_left: Outer margins in inches.
        slide_width: Slide width for centering.

    Returns:
        LayoutResult with positioned nodes and edge list.
    """
    adjacency: dict[str, list[str]] = defaultdict(list)
    in_degree: dict[str, int] = {nid: 0 for nid in node_ids}
    edge_labels: dict[tuple[str, str], str | None] = {}

    for from_id, to_id, label in edges:
        adjacency[from_id].append(to_id)
        in_degree.setdefault(to_id, 0)
        in_degree[from_id] = in_degree.get(from_id, 0)
        in_degree[to_id] += 1
        edge_labels[(from_id, to_id)] = label

    layers = _assign_layers(node_ids, adjacency, in_degree)
    _order_within_layers(layers, adjacency)

    result = LayoutResult()
    result.edges = [
        LayoutEdge(from_id=f, to_id=t, label=edge_labels.get((f, t)))
        for f, t, _ in edges
    ]

    max_layer_width = 0.0
    for layer_nodes in layers.values():
        layer_w = len(layer_nodes) * node_width + max(0, len(layer_nodes) - 1) * spacing_x
        max_layer_width = max(max_layer_width, layer_w)

    content_left = max(margin_left, (slide_width - max_layer_width) / 2)

    for layer_idx, layer_nodes in sorted(layers.items()):
        layer_count = len(layer_nodes)
        layer_w = layer_count * node_width + max(0, layer_count - 1) * spacing_x
        layer_left = max(margin_left, (slide_width - layer_w) / 2)

        for col_idx, nid in enumerate(layer_nodes):
            node = LayoutNode(
                id=nid,
                layer=layer_idx,
                column=col_idx,
                width=node_width,
                height=node_height,
            )

            if direction == "left_to_right":
                node.x = margin_left + layer_idx * (node_width + spacing_x)
                total_layer_h = layer_count * node_height + max(0, layer_count - 1) * spacing_y
                node.y = margin_top + col_idx * (node_height + spacing_y)
            else:
                node.x = layer_left + col_idx * (node_width + spacing_x)
                node.y = margin_top + layer_idx * (node_height + spacing_y)

            result.nodes[nid] = node

    if result.nodes:
        all_nodes = list(result.nodes.values())
        max_right = max(n.x + n.width for n in all_nodes)
        max_bottom = max(n.y + n.height for n in all_nodes)
        result.total_width = max_right + margin_left
        result.total_height = max_bottom + margin_top

    return result


def compute_process_layout(
    step_labels: list[str],
    *,
    direction: str = "horizontal",
    node_width: float = 2.2,
    node_height: float = 1.4,
    spacing: float = 0.3,
    margin_top: float = 1.8,
    margin_left: float = 0.5,
    slide_width: float = 13.333,
    slide_height: float = 7.5,
) -> ProcessLayout:
    """Compute positions for a linear process diagram (no branching).

    Places steps in a single row (horizontal) or column (vertical)
    centered on the slide with equal spacing.

    Args:
        step_labels: Ordered labels for each process step.
        direction: "horizontal" or "vertical".
        node_width / node_height: Step shape dimensions.
        spacing: Gap between steps.
        margin_top: Top margin (below title area).
        margin_left: Left margin.
        slide_width / slide_height: Slide dimensions for centering.

    Returns:
        ProcessLayout with positioned steps.
    """
    n = len(step_labels)
    result = ProcessLayout()

    if direction == "horizontal":
        total_w = n * node_width + max(0, n - 1) * spacing
        start_x = max(margin_left, (slide_width - total_w) / 2)
        center_y = margin_top + (slide_height - margin_top) / 2 - node_height / 2

        for i, label in enumerate(step_labels):
            step = ProcessStep(
                index=i,
                label=label,
                x=start_x + i * (node_width + spacing),
                y=center_y,
                width=node_width,
                height=node_height,
            )
            result.steps.append(step)

        result.total_width = total_w
        result.total_height = node_height
    else:
        total_h = n * node_height + max(0, n - 1) * spacing
        start_y = max(margin_top, (slide_height - total_h) / 2)
        center_x = (slide_width - node_width) / 2

        for i, label in enumerate(step_labels):
            step = ProcessStep(
                index=i,
                label=label,
                x=center_x,
                y=start_y + i * (node_height + spacing),
                width=node_width,
                height=node_height,
            )
            result.steps.append(step)

        result.total_width = node_width
        result.total_height = total_h

    return result


def compute_grid_alignment(
    shapes: list[dict[str, float]],
    *,
    strategy: str = "grid",
    slide_width: float = 13.333,
    slide_height: float = 7.5,
    margin: float = 0.5,
    title_height: float = 1.2,
) -> GridAlignmentResult:
    """Compute new positions for shapes using a specified alignment strategy.

    Args:
        shapes: List of dicts with keys: index, width, height (current dims).
        strategy: "grid", "center_all", "distribute_horizontal", "distribute_vertical".
        slide_width / slide_height: Slide bounds.
        margin: Edge margins.
        title_height: Reserved space at top for title.

    Returns:
        GridAlignmentResult with new positions for each shape.
    """
    if not shapes:
        return GridAlignmentResult()

    n = len(shapes)
    result = GridAlignmentResult()
    usable_w = slide_width - 2 * margin
    usable_h = slide_height - title_height - 2 * margin
    top_start = title_height + margin

    if strategy == "center_all":
        cx = slide_width / 2
        cy = top_start + usable_h / 2
        for s in shapes:
            result.cells.append(GridCell(
                shape_index=int(s["index"]),
                x=cx - s["width"] / 2,
                y=cy - s["height"] / 2,
                width=s["width"],
                height=s["height"],
            ))
        result.columns = 1
        result.rows = 1

    elif strategy == "distribute_horizontal":
        avg_w = sum(s["width"] for s in shapes) / n
        total_needed = n * avg_w
        spacing = (usable_w - total_needed) / max(1, n - 1) if n > 1 else 0
        spacing = max(spacing, 0.2)
        start_x = margin
        cy = top_start + usable_h / 2

        for i, s in enumerate(shapes):
            result.cells.append(GridCell(
                shape_index=int(s["index"]),
                x=start_x + i * (avg_w + spacing),
                y=cy - s["height"] / 2,
                width=s["width"],
                height=s["height"],
            ))
        result.columns = n
        result.rows = 1

    elif strategy == "distribute_vertical":
        avg_h = sum(s["height"] for s in shapes) / n
        total_needed = n * avg_h
        spacing = (usable_h - total_needed) / max(1, n - 1) if n > 1 else 0
        spacing = max(spacing, 0.2)
        cx = slide_width / 2
        start_y = top_start

        for i, s in enumerate(shapes):
            result.cells.append(GridCell(
                shape_index=int(s["index"]),
                x=cx - s["width"] / 2,
                y=start_y + i * (avg_h + spacing),
                width=s["width"],
                height=s["height"],
            ))
        result.columns = 1
        result.rows = n

    else:  # grid
        import math
        cols = math.ceil(math.sqrt(n))
        rows = math.ceil(n / cols)
        result.columns = cols
        result.rows = rows

        cell_w = usable_w / cols
        cell_h = usable_h / rows

        for i, s in enumerate(shapes):
            row = i // cols
            col = i % cols
            cx = margin + col * cell_w + cell_w / 2
            cy = top_start + row * cell_h + cell_h / 2
            result.cells.append(GridCell(
                shape_index=int(s["index"]),
                x=cx - s["width"] / 2,
                y=cy - s["height"] / 2,
                width=s["width"],
                height=s["height"],
            ))

    return result


# ---------------------------------------------------------------------------
# Internal helpers for layered graph layout
# ---------------------------------------------------------------------------

def _assign_layers(
    node_ids: list[str],
    adjacency: dict[str, list[str]],
    in_degree: dict[str, int],
) -> dict[int, list[str]]:
    """Assign each node to a layer using Kahn's algorithm (topological BFS)."""
    layers: dict[int, list[str]] = defaultdict(list)
    node_layer: dict[str, int] = {}

    queue: deque[str] = deque()
    remaining_in = dict(in_degree)

    for nid in node_ids:
        if remaining_in.get(nid, 0) == 0:
            queue.append(nid)
            node_layer[nid] = 0

    while queue:
        nid = queue.popleft()
        layer = node_layer[nid]
        layers[layer].append(nid)

        for child in adjacency.get(nid, []):
            remaining_in[child] -= 1
            child_layer = max(node_layer.get(child, 0), layer + 1)
            node_layer[child] = child_layer
            if remaining_in[child] == 0:
                queue.append(child)

    placed = set(node_layer.keys())
    for nid in node_ids:
        if nid not in placed:
            max_layer = max(layers.keys()) + 1 if layers else 0
            layers[max_layer].append(nid)
            node_layer[nid] = max_layer

    return dict(layers)


def _order_within_layers(
    layers: dict[int, list[str]],
    adjacency: dict[str, list[str]],
) -> None:
    """Reorder nodes within each layer to reduce edge crossings.

    Uses the barycenter heuristic: position each node at the average
    column index of its parents in the previous layer.
    """
    if len(layers) <= 1:
        return

    reverse_adj: dict[str, list[str]] = defaultdict(list)
    for src, targets in adjacency.items():
        for tgt in targets:
            reverse_adj[tgt].append(src)

    node_col: dict[str, int] = {}
    for layer_nodes in layers.values():
        for col, nid in enumerate(layer_nodes):
            node_col[nid] = col

    for layer_idx in sorted(layers.keys()):
        if layer_idx == 0:
            continue

        layer_nodes = layers[layer_idx]
        bary: dict[str, float] = {}

        for nid in layer_nodes:
            parents = reverse_adj.get(nid, [])
            if parents:
                bary[nid] = sum(node_col.get(p, 0) for p in parents) / len(parents)
            else:
                bary[nid] = node_col.get(nid, 0)

        layer_nodes.sort(key=lambda n: bary.get(n, 0))

        for col, nid in enumerate(layer_nodes):
            node_col[nid] = col
