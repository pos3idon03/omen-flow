/**
 * Tile map data structures and utility functions.
 *
 * Provides wall auto-tiling (4-bit bitmask), tile queries,
 * and walkability checks used by the layout builder and scene renderer.
 */
import { TileType, type TileTypeValue, type OfficeLayout } from './types';

export const TILE_SIZE = 16;

export function getTileAt(layout: OfficeLayout, col: number, row: number): TileTypeValue {
  if (col < 0 || row < 0 || col >= layout.cols || row >= layout.rows) return TileType.VOID;
  return layout.tiles[row * layout.cols + col];
}

export function setTileAt(layout: OfficeLayout, col: number, row: number, value: TileTypeValue): void {
  if (col < 0 || row < 0 || col >= layout.cols || row >= layout.rows) return;
  layout.tiles[row * layout.cols + col] = value;
}

export function isWall(tile: TileTypeValue): boolean {
  return tile === TileType.WALL;
}

export function isFloor(tile: TileTypeValue): boolean {
  return (
    tile === TileType.FLOOR_WOOD ||
    tile === TileType.FLOOR_CARPET ||
    tile === TileType.FLOOR_TILE ||
    tile === TileType.HALLWAY ||
    tile === TileType.DOOR
  );
}

export function isWalkable(layout: OfficeLayout, col: number, row: number): boolean {
  const tile = getTileAt(layout, col, row);
  return isFloor(tile);
}

/**
 * Build a 4-bit neighbor bitmask for wall auto-tiling.
 *
 * Bits: N=1, E=2, S=4, W=8.
 * A bit is set if the neighbor in that direction is also a WALL tile.
 */
export function buildWallMask(layout: OfficeLayout, col: number, row: number): number {
  let mask = 0;
  if (isWall(getTileAt(layout, col, row - 1))) mask |= 1; // N
  if (isWall(getTileAt(layout, col + 1, row))) mask |= 2; // E
  if (isWall(getTileAt(layout, col, row + 1))) mask |= 4; // S
  if (isWall(getTileAt(layout, col - 1, row))) mask |= 8; // W
  return mask;
}

export function createEmptyLayout(cols: number, rows: number): OfficeLayout {
  return {
    cols,
    rows,
    tiles: new Array(cols * rows).fill(TileType.VOID),
    furniture: [],
    seats: [],
    rooms: [],
    clusters: [],
  };
}
