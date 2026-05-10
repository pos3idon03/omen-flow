import type { Department, OfficeAgent } from '../types/department';

// ── Tile types ───────────────────────────────────────────────

export const TileType = {
  VOID: 255,
  WALL: 0,
  FLOOR_WOOD: 1,
  FLOOR_CARPET: 2,
  FLOOR_TILE: 3,
  HALLWAY: 4,
  DOOR: 5,
} as const;
export type TileTypeValue = (typeof TileType)[keyof typeof TileType];

// ── Furniture types ──────────────────────────────────────────

export const FurnitureKind = {
  DESK: 'desk',
  CHAIR: 'chair',
  BOOKSHELF: 'bookshelf',
  PLANT: 'plant',
  PLANT_SUCCULENT: 'plant_succulent',
  PLANT_CACTUS: 'plant_cactus',
  SOFA: 'sofa',
  COFFEE_MACHINE: 'coffee_machine',
  WHITEBOARD: 'whiteboard',
  WATER_COOLER: 'water_cooler',
} as const;
export type FurnitureKind = (typeof FurnitureKind)[keyof typeof FurnitureKind];

export interface PlacedFurniture {
  uid: string;
  kind: FurnitureKind;
  col: number;
  row: number;
  agentNodeId?: string;
  departmentId?: string;
}

// ── Floor color ──────────────────────────────────────────────

export interface FloorColor {
  hue: string;
  floorType: TileTypeValue;
}

// ── Seat ─────────────────────────────────────────────────────

export interface Seat {
  uid: string;
  col: number;
  row: number;
  deskUid: string;
  agentNodeId: string | null;
}

// ── Department cluster (open-plan) ──────────────────────────

export interface DeptCluster {
  departmentId: string;
  department: Department;
  agents: OfficeAgent[];
  x: number;
  y: number;
  width: number;
  height: number;
}

// ── Room definition (kept for backward compat, maps to cluster) ──

export interface RoomDef {
  departmentId: string;
  department: Department;
  agents: OfficeAgent[];
  x: number;
  y: number;
  width: number;
  height: number;
  floorType: TileTypeValue;
  floorHue: string;
  doorCol: number;
  doorRow: number;
}

// ── Office layout ────────────────────────────────────────────

export interface OfficeLayout {
  cols: number;
  rows: number;
  tiles: TileTypeValue[];
  furniture: PlacedFurniture[];
  seats: Seat[];
  rooms: RoomDef[];
  clusters: DeptCluster[];
}

// ── Character state ──────────────────────────────────────────

export const CharacterState = {
  IDLE: 'idle',
  THINKING: 'thinking',
  WORKING: 'working',
} as const;
export type CharacterState = (typeof CharacterState)[keyof typeof CharacterState];
