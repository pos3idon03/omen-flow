import { describe, it, expect } from 'vitest';
import { buildLayout } from '../game/layoutBuilder';
import { TileType, FurnitureKind } from '../game/types';
import { getTileAt, isWalkable } from '../game/tileMap';
import type { Department, OfficeAgent } from '../types/department';

function makeDept(id: string, name: string, color = '#4A90D9'): Department {
  return { id, name, description: '', color, icon: '' };
}

function makeAgent(nodeId: string, deptId: string, name?: string): OfficeAgent {
  return {
    node_id: nodeId,
    node_name: name || `Agent ${nodeId}`,
    node_type: 'llm_agent',
    workflow_id: 'wf1',
    workflow_name: 'Test Workflow',
    department_id: deptId,
    description: '',
  };
}

describe('layoutBuilder', () => {
  describe('buildLayout with no departments', () => {
    it('returns a small empty layout', () => {
      const layout = buildLayout([], []);
      expect(layout.cols).toBeGreaterThanOrEqual(15);
      expect(layout.rows).toBeGreaterThanOrEqual(10);
      expect(layout.rooms).toHaveLength(0);
      expect(layout.furniture).toHaveLength(0);
    });
  });

  describe('buildLayout with one department, no agents', () => {
    it('creates one room with walls and floor', () => {
      const depts = [makeDept('d1', 'Engineering')];
      const layout = buildLayout(depts, []);

      expect(layout.rooms).toHaveLength(1);
      const room = layout.rooms[0];
      expect(room.departmentId).toBe('d1');
      expect(room.department.name).toBe('Engineering');

      // Room border should be walls
      expect(getTileAt(layout, room.x, room.y)).toBe(TileType.WALL);
      expect(getTileAt(layout, room.x + room.width - 1, room.y)).toBe(TileType.WALL);

      // Room interior should be a floor type
      const interior = getTileAt(layout, room.x + 2, room.y + 2);
      expect([TileType.FLOOR_WOOD, TileType.FLOOR_CARPET, TileType.FLOOR_TILE]).toContain(interior);
    });

    it('places decorative furniture even without agents', () => {
      const depts = [makeDept('d1', 'Design')];
      const layout = buildLayout(depts, []);

      const plants = layout.furniture.filter(
        (f) =>
          f.kind === FurnitureKind.PLANT ||
          f.kind === FurnitureKind.PLANT_SUCCULENT ||
          f.kind === FurnitureKind.PLANT_CACTUS,
      );
      expect(plants.length).toBeGreaterThanOrEqual(1);
    });
  });

  describe('buildLayout with agents', () => {
    it('creates desks and seats for each agent', () => {
      const depts = [makeDept('d1', 'Backend')];
      const agents = [
        makeAgent('a1', 'd1', 'Agent Alpha'),
        makeAgent('a2', 'd1', 'Agent Beta'),
      ];
      const layout = buildLayout(depts, agents);

      const desks = layout.furniture.filter((f) => f.kind === FurnitureKind.DESK);
      expect(desks).toHaveLength(2);

      const chairs = layout.furniture.filter((f) => f.kind === FurnitureKind.CHAIR);
      expect(chairs).toHaveLength(2);

      expect(layout.seats).toHaveLength(2);
      expect(layout.seats[0].agentNodeId).toBe('a1');
      expect(layout.seats[1].agentNodeId).toBe('a2');
    });

    it('creates a door opening in each room', () => {
      const depts = [makeDept('d1', 'Ops')];
      const layout = buildLayout(depts, [makeAgent('a1', 'd1')]);

      const room = layout.rooms[0];
      const doorTile = getTileAt(layout, room.doorCol, room.doorRow);
      expect(doorTile).toBe(TileType.DOOR);
    });
  });

  describe('multi-department layout', () => {
    it('creates separate rooms for each department', () => {
      const depts = [
        makeDept('d1', 'Frontend', '#E74C3C'),
        makeDept('d2', 'Backend', '#2ECC71'),
        makeDept('d3', 'DevOps', '#9B59B6'),
      ];
      const agents = [
        makeAgent('a1', 'd1'),
        makeAgent('a2', 'd1'),
        makeAgent('a3', 'd2'),
        makeAgent('a4', 'd3'),
      ];
      const layout = buildLayout(depts, agents);

      expect(layout.rooms).toHaveLength(3);
      expect(layout.rooms[0].agents).toHaveLength(2);
      expect(layout.rooms[1].agents).toHaveLength(1);
      expect(layout.rooms[2].agents).toHaveLength(1);
    });

    it('rooms do not overlap', () => {
      const depts = [
        makeDept('d1', 'A'),
        makeDept('d2', 'B'),
        makeDept('d3', 'C'),
        makeDept('d4', 'D'),
      ];
      const layout = buildLayout(depts, []);

      for (let i = 0; i < layout.rooms.length; i++) {
        for (let j = i + 1; j < layout.rooms.length; j++) {
          const a = layout.rooms[i];
          const b = layout.rooms[j];
          const overlaps =
            a.x < b.x + b.width &&
            a.x + a.width > b.x &&
            a.y < b.y + b.height &&
            a.y + a.height > b.y;
          expect(overlaps).toBe(false);
        }
      }
    });
  });

  describe('furniture placement integrity', () => {
    it('all furniture is inside room boundaries', () => {
      const depts = [makeDept('d1', 'QA')];
      const agents = Array.from({ length: 6 }, (_, i) => makeAgent(`a${i}`, 'd1'));
      const layout = buildLayout(depts, agents);
      const room = layout.rooms[0];

      const deskAndChairs = layout.furniture.filter(
        (f) => f.kind === FurnitureKind.DESK || f.kind === FurnitureKind.CHAIR,
      );

      deskAndChairs.forEach((f) => {
        expect(f.col).toBeGreaterThanOrEqual(room.x);
        expect(f.col).toBeLessThan(room.x + room.width);
        expect(f.row).toBeGreaterThanOrEqual(room.y);
        expect(f.row).toBeLessThan(room.y + room.height);
      });
    });

    it('adds bookshelves for rooms with enough width', () => {
      const depts = [makeDept('d1', 'Library')];
      const agents = Array.from({ length: 3 }, (_, i) => makeAgent(`a${i}`, 'd1'));
      const layout = buildLayout(depts, agents);

      const bookshelves = layout.furniture.filter((f) => f.kind === FurnitureKind.BOOKSHELF);
      expect(bookshelves.length).toBeGreaterThanOrEqual(1);
    });
  });
});
