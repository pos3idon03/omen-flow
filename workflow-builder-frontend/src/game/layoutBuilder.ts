/**
 * Open-plan office layout builder.
 *
 * Places department clusters side by side on a single open floor.
 * Each cluster has desks in rows, department-colored chairs, a label,
 * and decorative furniture. No walls between departments.
 */
import type { Department, OfficeAgent } from '../types/department';
import {
  TileType,
  FurnitureKind,
  type OfficeLayout,
  type PlacedFurniture,
  type Seat,
  type DeptCluster,
} from './types';
import { createEmptyLayout, setTileAt } from './tileMap';

const DESKS_PER_ROW = 3;
const DESK_COL_SPACING = 5;
const DESK_ROW_SPACING = 4;
const CLUSTER_PAD_X = 2;
const CLUSTER_PAD_Y = 2;
const CLUSTER_HEADER = 2;
const CLUSTER_GAP = 3;
const CLUSTERS_PER_ROW = 3;
const FLOOR_MARGIN = 2;

let uidCounter = 0;
function nextUid(): string {
  return `furn_${++uidCounter}`;
}

interface ClusterSize {
  dept: Department;
  agents: OfficeAgent[];
  innerW: number;
  innerH: number;
  totalW: number;
  totalH: number;
}

function computeCluster(dept: Department, agents: OfficeAgent[]): ClusterSize {
  const deskRows = Math.max(1, Math.ceil(agents.length / DESKS_PER_ROW));
  const deskCols = Math.min(agents.length || 1, DESKS_PER_ROW);

  const innerW = deskCols * DESK_COL_SPACING;
  const innerH = CLUSTER_HEADER + deskRows * DESK_ROW_SPACING + 1;
  const totalW = innerW + CLUSTER_PAD_X * 2;
  const totalH = innerH + CLUSTER_PAD_Y * 2;

  return { dept, agents, innerW, innerH, totalW, totalH };
}

function addFurniture(
  layout: OfficeLayout,
  kind: FurnitureKind,
  col: number,
  row: number,
  agentNodeId?: string,
  departmentId?: string,
): PlacedFurniture {
  const item: PlacedFurniture = { uid: nextUid(), kind, col, row, agentNodeId, departmentId };
  layout.furniture.push(item);
  return item;
}

function addSeat(
  layout: OfficeLayout,
  col: number,
  row: number,
  deskUid: string,
  agentNodeId: string | null,
): void {
  layout.seats.push({ uid: nextUid(), col, row, deskUid, agentNodeId });
}

function fillRect(
  layout: OfficeLayout,
  x: number, y: number, w: number, h: number,
  tile: number,
): void {
  for (let r = y; r < y + h; r++) {
    for (let c = x; c < x + w; c++) {
      setTileAt(layout, c, r, tile as never);
    }
  }
}

export function buildLayout(departments: Department[], agents: OfficeAgent[]): OfficeLayout {
  uidCounter = 0;

  if (departments.length === 0) {
    return createEmptyLayout(20, 15);
  }

  const agentsByDept = new Map<string, OfficeAgent[]>();
  agents.forEach((a) => {
    const list = agentsByDept.get(a.department_id) || [];
    list.push(a);
    agentsByDept.set(a.department_id, list);
  });

  const clusters = departments.map((dept) =>
    computeCluster(dept, agentsByDept.get(dept.id) || []),
  );

  // Arrange clusters in rows
  const gridRows: ClusterSize[][] = [];
  for (let i = 0; i < clusters.length; i += CLUSTERS_PER_ROW) {
    gridRows.push(clusters.slice(i, i + CLUSTERS_PER_ROW));
  }

  // Compute total dimensions
  let totalW = 0;
  let totalH = 0;
  const rowHeights: number[] = [];

  for (const row of gridRows) {
    let rowW = 0;
    let rowH = 0;
    for (const cs of row) {
      rowW += cs.totalW;
      rowH = Math.max(rowH, cs.totalH);
    }
    rowW += (row.length - 1) * CLUSTER_GAP;
    totalW = Math.max(totalW, rowW);
    rowH += CLUSTER_GAP;
    rowHeights.push(rowH);
    totalH += rowH;
  }

  const mapW = totalW + FLOOR_MARGIN * 2;
  const mapH = totalH + FLOOR_MARGIN * 2;
  const layout = createEmptyLayout(Math.max(mapW, 20), Math.max(mapH, 15));

  // Fill entire area with floor
  fillRect(layout, 0, 0, layout.cols, layout.rows, TileType.FLOOR_WOOD);

  // Place each cluster
  let cursorY = FLOOR_MARGIN;

  for (let ri = 0; ri < gridRows.length; ri++) {
    const row = gridRows[ri];
    const rowH = rowHeights[ri];
    let cursorX = FLOOR_MARGIN;

    for (const cs of row) {
      const clusterX = cursorX;
      const clusterY = cursorY;

      placeCluster(layout, cs, clusterX, clusterY);

      cursorX += cs.totalW + CLUSTER_GAP;
    }

    cursorY += rowH;
  }

  // Add shared decorative furniture along edges
  addSharedFurniture(layout);

  return layout;
}

function placeCluster(
  layout: OfficeLayout,
  cs: ClusterSize,
  x: number,
  y: number,
): void {
  const deskStartX = x + CLUSTER_PAD_X;
  const deskStartY = y + CLUSTER_PAD_Y + CLUSTER_HEADER;

  cs.agents.forEach((agent, aIdx) => {
    const ac = aIdx % DESKS_PER_ROW;
    const ar = Math.floor(aIdx / DESKS_PER_ROW);
    const deskCol = deskStartX + ac * DESK_COL_SPACING;
    const deskRow = deskStartY + ar * DESK_ROW_SPACING;

    const desk = addFurniture(layout, FurnitureKind.DESK, deskCol, deskRow, agent.node_id, cs.dept.id);
    addFurniture(layout, FurnitureKind.CHAIR, deskCol, deskRow + 2, agent.node_id, cs.dept.id);
    addSeat(layout, deskCol, deskRow + 2, desk.uid, agent.node_id);
  });

  // Record cluster
  const cluster: DeptCluster = {
    departmentId: cs.dept.id,
    department: cs.dept,
    agents: cs.agents,
    x,
    y,
    width: cs.totalW,
    height: cs.totalH,
  };
  layout.clusters.push(cluster);

  // Also push to rooms for backward compat
  layout.rooms.push({
    departmentId: cs.dept.id,
    department: cs.dept,
    agents: cs.agents,
    x,
    y,
    width: cs.totalW,
    height: cs.totalH,
    floorType: TileType.FLOOR_WOOD,
    floorHue: '#D4A574',
    doorCol: x + Math.floor(cs.totalW / 2),
    doorRow: y + cs.totalH,
  });
}

function addSharedFurniture(layout: OfficeLayout): void {
  const plantVariants: FurnitureKind[] = [
    FurnitureKind.PLANT,
    FurnitureKind.PLANT_SUCCULENT,
    FurnitureKind.PLANT_CACTUS,
  ];

  // Plants along edges
  if (layout.rows > 4 && layout.cols > 4) {
    addFurniture(layout, plantVariants[0], 0, 0);
    addFurniture(layout, plantVariants[1], layout.cols - 2, 0);
    addFurniture(layout, plantVariants[2], 0, layout.rows - 2);
  }

  // Coffee machine and water cooler at the bottom
  if (layout.cols > 10) {
    addFurniture(layout, FurnitureKind.COFFEE_MACHINE, layout.cols - 3, layout.rows - 2);
    addFurniture(layout, FurnitureKind.WATER_COOLER, layout.cols - 5, layout.rows - 2);
  }
}
