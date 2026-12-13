/**
 * RoomLayer: renders an open-plan office with a uniform floor,
 * department-colored chairs, desks, decorative furniture,
 * and floating department cluster labels.
 */
import { useEffect, useRef } from 'react';
import { Container, Sprite, Text, Graphics } from 'pixi.js';
import type { Application as PixiApp } from 'pixi.js';
import { FurnitureKind, type OfficeLayout, type PlacedFurniture } from './types';
import { TILE_SIZE } from './tileMap';
import { fitLabel } from './fitLabel';
import {
  getTexture,
  generateFloorWood,
  generateDeskTexture,
  generateChairTexture,
  generateDeptChairTexture,
  generateBookshelfTexture,
  generatePlantTexture,
  generateSofaTexture,
  generateCoffeeMachineTexture,
  generateWhiteboardTexture,
  generateWaterCoolerTexture,
} from './assetGenerator';

const LABEL_FONT = 'IBM Plex Sans, system-ui, -apple-system, sans-serif';

interface RoomLayerProps {
  layout: OfficeLayout;
  app: PixiApp;
  parent: Container;
  scale: number;
}

function hexToPixiColor(hex: string): number {
  return parseInt(hex.replace('#', ''), 16);
}

const chairKey = (color: string) => `chair_dept_${color}`;

function generateTextures(layout: OfficeLayout): void {
  generateFloorWood('floor_main', '#D4A574');
  generateDeskTexture('desk');
  generateChairTexture('chair');
  generatePlantTexture('plant_0', 0);
  generatePlantTexture('plant_1', 1);
  generatePlantTexture('plant_2', 2);
  generateBookshelfTexture('bookshelf');
  generateSofaTexture('sofa');
  generateCoffeeMachineTexture('coffee_machine');
  generateWhiteboardTexture('whiteboard');
  generateWaterCoolerTexture('water_cooler');

  for (const cluster of layout.clusters) {
    generateDeptChairTexture(chairKey(cluster.department.color), cluster.department.color);
  }
}

function getFurnitureTextureKey(furn: PlacedFurniture, layout: OfficeLayout): string | null {
  switch (furn.kind) {
    case FurnitureKind.DESK: return 'desk';
    case FurnitureKind.CHAIR: {
      const cluster = layout.clusters.find((c) => c.departmentId === furn.departmentId);
      return cluster ? chairKey(cluster.department.color) : 'chair';
    }
    case FurnitureKind.BOOKSHELF: return 'bookshelf';
    case FurnitureKind.PLANT: return 'plant_0';
    case FurnitureKind.PLANT_SUCCULENT: return 'plant_1';
    case FurnitureKind.PLANT_CACTUS: return 'plant_2';
    case FurnitureKind.SOFA: return 'sofa';
    case FurnitureKind.COFFEE_MACHINE: return 'coffee_machine';
    case FurnitureKind.WHITEBOARD: return 'whiteboard';
    case FurnitureKind.WATER_COOLER: return 'water_cooler';
    default: return null;
  }
}

export default function RoomLayer({ layout, app, parent, scale }: RoomLayerProps) {
  const containerRef = useRef<Container | null>(null);
  const SCALED_TILE = TILE_SIZE * scale;

  useEffect(() => {
    const floorLayer = new Container();
    const entityLayer = new Container();
    entityLayer.sortableChildren = true;
    const uiLayer = new Container();
    uiLayer.zIndex = 10000;

    const root = new Container();
    root.addChild(floorLayer);
    root.addChild(entityLayer);
    root.addChild(uiLayer);

    generateTextures(layout);

    // Render uniform floor
    const floorTex = getTexture('floor_main');
    if (floorTex) {
      for (let r = 0; r < layout.rows; r++) {
        for (let c = 0; c < layout.cols; c++) {
          const img = new Sprite(floorTex);
          img.position.set(c * SCALED_TILE, r * SCALED_TILE);
          img.scale.set(scale);
          floorLayer.addChild(img);
        }
      }
    }

    // Render furniture
    layout.furniture.forEach((furn) => {
      const textureKey = getFurnitureTextureKey(furn, layout);
      if (!textureKey) return;
      const tex = getTexture(textureKey);
      if (!tex) return;

      const px = furn.col * SCALED_TILE;
      const py = furn.row * SCALED_TILE;

      const img = new Sprite(tex);
      img.position.set(px, py);
      img.scale.set(scale);
      img.zIndex = py + tex.height * scale;
      entityLayer.addChild(img);
    });

    // Render department cluster labels and subtle zones
    layout.clusters.forEach((cluster) => {
      const cx = (cluster.x + cluster.width / 2) * SCALED_TILE;
      const cy = cluster.y * SCALED_TILE;
      const deptColor = hexToPixiColor(cluster.department.color);

      // Subtle zone highlight
      const zone = new Graphics();
      zone.roundRect(
        cluster.x * SCALED_TILE + 2,
        cluster.y * SCALED_TILE + 2,
        cluster.width * SCALED_TILE - 4,
        cluster.height * SCALED_TILE - 4,
        8,
      );
      zone.fill({ color: deptColor, alpha: 0.06 });
      zone.roundRect(
        cluster.x * SCALED_TILE + 2,
        cluster.y * SCALED_TILE + 2,
        cluster.width * SCALED_TILE - 4,
        cluster.height * SCALED_TILE - 4,
        8,
      );
      zone.stroke({ color: deptColor, width: 1.5, alpha: 0.2 });
      floorLayer.addChild(zone);

      // Department color dot
      const dot = new Graphics();
      dot.circle(cx - 6, cy + 12, 4);
      dot.fill(deptColor);
      uiLayer.addChild(dot);

      // Department name label
      const nameLabel = new Text({
        text: cluster.department.name,
        style: {
          fontSize: 13,
          fontFamily: LABEL_FONT,
          fontWeight: '600',
          fill: '#e2e8f0',
          dropShadow: {
            alpha: 0.5,
            blur: 3,
            color: '#000000',
            distance: 1,
          },
        },
      });
      nameLabel.anchor.set(0, 0.5);
      nameLabel.position.set(cx, cy + 12);
      // A long name stops at the edge of its zone; the full one shows where the pointer rests on it.
      const cut = fitLabel(nameLabel, cluster.department.name, (cluster.x + cluster.width) * SCALED_TILE - cx - 8);
      if (cut) {
        nameLabel.eventMode = 'static';
        nameLabel.on('pointerover', () => { app.canvas.title = cluster.department.name; });
        nameLabel.on('pointerout', () => { app.canvas.title = ''; });
      }
      uiLayer.addChild(nameLabel);

      // Agent count
      const countLabel = new Text({
        text: `${cluster.agents.length} agent${cluster.agents.length !== 1 ? 's' : ''}`,
        style: { fontSize: 9, fontFamily: LABEL_FONT, fill: '#94a3b8' },
      });
      countLabel.anchor.set(0.5, 0);
      countLabel.position.set(cx, cy + 24);
      uiLayer.addChild(countLabel);
    });

    parent.addChild(root);
    containerRef.current = root;

    return () => {
      try { parent.removeChild(root); } catch { /* destroyed */ }
      try { root.destroy({ children: true }); } catch { /* gone */ }
      containerRef.current = null;
    };
  }, [layout, app, parent, scale, SCALED_TILE]);

  return null;
}
