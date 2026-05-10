import { describe, it, expect } from 'vitest';
import {
  getTileAt,
  setTileAt,
  isWall,
  isFloor,
  isWalkable,
  buildWallMask,
  createEmptyLayout,
} from '../game/tileMap';
import { TileType } from '../game/types';

describe('tileMap', () => {
  describe('createEmptyLayout', () => {
    it('creates layout with correct dimensions', () => {
      const layout = createEmptyLayout(10, 8);
      expect(layout.cols).toBe(10);
      expect(layout.rows).toBe(8);
      expect(layout.tiles.length).toBe(80);
      expect(layout.furniture).toEqual([]);
      expect(layout.seats).toEqual([]);
      expect(layout.rooms).toEqual([]);
    });

    it('fills all tiles with VOID', () => {
      const layout = createEmptyLayout(5, 5);
      layout.tiles.forEach((tile) => {
        expect(tile).toBe(TileType.VOID);
      });
    });
  });

  describe('getTileAt / setTileAt', () => {
    it('gets and sets tiles by column and row', () => {
      const layout = createEmptyLayout(10, 10);
      setTileAt(layout, 3, 4, TileType.WALL);
      expect(getTileAt(layout, 3, 4)).toBe(TileType.WALL);
    });

    it('returns VOID for out-of-bounds coordinates', () => {
      const layout = createEmptyLayout(5, 5);
      expect(getTileAt(layout, -1, 0)).toBe(TileType.VOID);
      expect(getTileAt(layout, 0, -1)).toBe(TileType.VOID);
      expect(getTileAt(layout, 5, 0)).toBe(TileType.VOID);
      expect(getTileAt(layout, 0, 5)).toBe(TileType.VOID);
    });

    it('ignores out-of-bounds writes silently', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, -1, 0, TileType.WALL);
      setTileAt(layout, 99, 0, TileType.WALL);
      expect(layout.tiles.every((t) => t === TileType.VOID)).toBe(true);
    });
  });

  describe('isWall / isFloor', () => {
    it('identifies wall tiles', () => {
      expect(isWall(TileType.WALL)).toBe(true);
      expect(isWall(TileType.FLOOR_WOOD)).toBe(false);
      expect(isWall(TileType.VOID)).toBe(false);
    });

    it('identifies floor tiles', () => {
      expect(isFloor(TileType.FLOOR_WOOD)).toBe(true);
      expect(isFloor(TileType.FLOOR_CARPET)).toBe(true);
      expect(isFloor(TileType.FLOOR_TILE)).toBe(true);
      expect(isFloor(TileType.HALLWAY)).toBe(true);
      expect(isFloor(TileType.DOOR)).toBe(true);
      expect(isFloor(TileType.WALL)).toBe(false);
      expect(isFloor(TileType.VOID)).toBe(false);
    });
  });

  describe('isWalkable', () => {
    it('returns true for floor tiles', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 2, TileType.FLOOR_WOOD);
      expect(isWalkable(layout, 2, 2)).toBe(true);
    });

    it('returns false for walls and void', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 1, 1, TileType.WALL);
      expect(isWalkable(layout, 1, 1)).toBe(false);
      expect(isWalkable(layout, 0, 0)).toBe(false);
    });
  });

  describe('buildWallMask', () => {
    it('returns 0 for isolated wall tile', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 2, TileType.WALL);
      expect(buildWallMask(layout, 2, 2)).toBe(0);
    });

    it('sets N bit when wall is above', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 1, TileType.WALL);
      setTileAt(layout, 2, 2, TileType.WALL);
      expect(buildWallMask(layout, 2, 2) & 1).toBe(1);
    });

    it('sets E bit when wall is to the right', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 2, TileType.WALL);
      setTileAt(layout, 3, 2, TileType.WALL);
      expect(buildWallMask(layout, 2, 2) & 2).toBe(2);
    });

    it('sets S bit when wall is below', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 2, TileType.WALL);
      setTileAt(layout, 2, 3, TileType.WALL);
      expect(buildWallMask(layout, 2, 2) & 4).toBe(4);
    });

    it('sets W bit when wall is to the left', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 2, TileType.WALL);
      setTileAt(layout, 1, 2, TileType.WALL);
      expect(buildWallMask(layout, 2, 2) & 8).toBe(8);
    });

    it('returns 15 for wall surrounded by walls on all sides', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 1, TileType.WALL);
      setTileAt(layout, 3, 2, TileType.WALL);
      setTileAt(layout, 2, 3, TileType.WALL);
      setTileAt(layout, 1, 2, TileType.WALL);
      setTileAt(layout, 2, 2, TileType.WALL);
      expect(buildWallMask(layout, 2, 2)).toBe(15);
    });

    it('handles corner walls correctly (N+E = 3)', () => {
      const layout = createEmptyLayout(5, 5);
      setTileAt(layout, 2, 2, TileType.WALL);
      setTileAt(layout, 2, 1, TileType.WALL);
      setTileAt(layout, 3, 2, TileType.WALL);
      expect(buildWallMask(layout, 2, 2)).toBe(3);
    });
  });
});
