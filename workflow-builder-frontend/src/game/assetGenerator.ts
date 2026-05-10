/**
 * Flat-vector texture generator for the office scene.
 *
 * Generates clean modern-style sprites using PixiJS v8 Graphics:
 * - Floors with subtle patterns (wood, carpet, tile)
 * - Walls with flat color panels and shadow/highlight edges
 * - Furniture: desks, chairs, plants, bookshelves, etc.
 * - Status bubbles, labels, and UI textures
 *
 * All textures use smooth shapes, rounded corners, and flat fills
 * following a Humaaans-inspired design language.
 */
import { Graphics, Texture, Rectangle } from 'pixi.js';
import type { Renderer } from 'pixi.js';

const TILE = 16;

let _renderer: Renderer | null = null;
const _cache = new Map<string, Texture>();

export function setRenderer(renderer: Renderer): void {
  _renderer = renderer;
}

export function clearTextureCache(): void {
  _cache.forEach((t) => t.destroy(true));
  _cache.clear();
}

export function getTexture(key: string): Texture | undefined {
  return _cache.get(key);
}

export function hasTexture(key: string): boolean {
  return _cache.has(key);
}

function store(g: Graphics, key: string, w: number, h: number): void {
  if (!_renderer) return;
  const texture = _renderer.generateTexture({
    target: g,
    frame: new Rectangle(0, 0, w, h),
    resolution: 2,
  });
  _cache.set(key, texture);
  g.destroy();
}

// ── Color helpers ───────────────────────────────────────────

function hexToRgb(hex: string): { r: number; g: number; b: number } {
  const c = hex.replace('#', '');
  return {
    r: parseInt(c.substring(0, 2), 16),
    g: parseInt(c.substring(2, 4), 16),
    b: parseInt(c.substring(4, 6), 16),
  };
}

function rgbToNum(r: number, g: number, b: number): number {
  return (r << 16) | (g << 8) | b;
}

function darken(hex: string, amount: number): number {
  const { r, g, b } = hexToRgb(hex);
  return rgbToNum(Math.max(0, r - amount), Math.max(0, g - amount), Math.max(0, b - amount));
}

function lighten(hex: string, amount: number): number {
  const { r, g, b } = hexToRgb(hex);
  return rgbToNum(Math.min(255, r + amount), Math.min(255, g + amount), Math.min(255, b + amount));
}

function hexToNum(hex: string): number {
  const { r, g, b } = hexToRgb(hex);
  return rgbToNum(r, g, b);
}

export function hashString(str: string): number {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) - hash + str.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}

function numToHex(n: number): string {
  return '#' + ((n >> 16) & 0xff).toString(16).padStart(2, '0') +
    ((n >> 8) & 0xff).toString(16).padStart(2, '0') +
    (n & 0xff).toString(16).padStart(2, '0');
}

function fr(g: Graphics, color: number, x: number, y: number, w: number, h: number): void {
  g.rect(x, y, w, h);
  g.fill(color);
}

// ── Floor textures ──────────────────────────────────────────

export function generateFloorWood(key: string, hue: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const base = hexToNum(hue);
  const dark = darken(hue, 8);
  const light = lighten(hue, 6);

  g.rect(0, 0, TILE, TILE);
  g.fill(base);

  g.rect(0, 4, TILE, 0.5);
  g.rect(0, 8, TILE, 0.5);
  g.rect(0, 12, TILE, 0.5);
  g.fill({ color: dark, alpha: 0.3 });

  g.rect(6, 0, 0.5, 5);
  g.rect(12, 4, 0.5, 5);
  g.rect(4, 8, 0.5, 5);
  g.fill({ color: dark, alpha: 0.2 });

  g.rect(3, 2, 1, 0.5);
  g.rect(10, 6, 1, 0.5);
  g.rect(7, 10, 1, 0.5);
  g.fill({ color: light, alpha: 0.2 });

  store(g, key, TILE, TILE);
}

export function generateFloorCarpet(key: string, hue: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const base = hexToNum(hue);
  const dot = darken(hue, 6);

  g.rect(0, 0, TILE, TILE);
  g.fill(base);

  for (let y = 1; y < TILE; y += 3) {
    for (let x = (y % 6 < 3 ? 1 : 2); x < TILE; x += 3) {
      g.circle(x, y, 0.4);
    }
  }
  g.fill({ color: dot, alpha: 0.15 });

  store(g, key, TILE, TILE);
}

export function generateFloorTile(key: string, hue: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const base = hexToNum(hue);
  const grout = darken(hue, 15);

  g.rect(0, 0, TILE, TILE);
  g.fill(base);

  g.rect(0, 0, TILE, 0.5);
  g.rect(0, 8, TILE, 0.5);
  g.rect(0, 0, 0.5, TILE);
  g.rect(8, 0, 0.5, TILE);
  g.fill({ color: grout, alpha: 0.25 });

  store(g, key, TILE, TILE);
}

// ── Hallway floor ───────────────────────────────────────────

export function generateHallwayFloor(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();

  g.rect(0, 0, TILE, TILE);
  g.fill(0x475569);

  g.rect(0, 0, TILE, 0.5);
  g.rect(0, 8, TILE, 0.5);
  g.rect(0, 0, 0.5, TILE);
  g.rect(8, 0, 0.5, TILE);
  g.fill({ color: 0x334155, alpha: 0.3 });

  store(g, key, TILE, TILE);
}

// ── Wall textures ───────────────────────────────────────────

export function generateWallTile(key: string, mask: number, color: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = TILE;
  const H = 24;

  const base = hexToNum(color);
  const dark = darken(color, 20);
  const light = lighten(color, 12);
  const lighter = lighten(color, 25);

  const hasN = (mask & 1) !== 0;
  const hasE = (mask & 2) !== 0;
  const hasS = (mask & 4) !== 0;
  const hasW = (mask & 8) !== 0;

  g.rect(0, 0, W, H);
  g.fill(base);

  if (!hasN) {
    g.rect(0, 0, W, 2);
    g.fill(lighter);
    g.rect(0, 2, W, 1);
    g.fill({ color: light, alpha: 0.5 });
  }

  if (!hasS) {
    g.rect(0, H - 2, W, 2);
    g.fill(dark);
  }

  if (!hasW) {
    g.rect(0, 0, 2, H);
    g.fill(dark);
    g.rect(2, 0, 1, H);
    g.fill({ color: lighter, alpha: 0.3 });
  }

  if (!hasE) {
    g.rect(W - 2, 0, 2, H);
    g.fill(dark);
  }

  if (!hasN && !hasW) {
    g.rect(0, 0, 3, 2);
    g.fill(lighter);
  }

  store(g, key, W, H);
}

export function generateWallSet(prefix: string, color: string): void {
  for (let mask = 0; mask < 16; mask++) {
    generateWallTile(`${prefix}_${mask}`, mask, color);
  }
}

// ── Furniture textures ──────────────────────────────────────

export function generateDeskTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 32;
  const H = 20;

  g.roundRect(0, 3, W, 8, 2);
  g.fill(0xd4a574);
  g.roundRect(1, 3, W - 2, 1, 0.5);
  g.fill({ color: 0xe0b88a, alpha: 0.6 });

  g.rect(2, 11, 2, 9);
  g.rect(W - 4, 11, 2, 9);
  g.fill(0xc49464);

  g.roundRect(10, 0, 12, 8, 1);
  g.fill(0x334155);
  g.roundRect(11, 1, 10, 6, 1);
  g.fill(0x4a90d9);
  g.rect(14, 8, 4, 2);
  g.fill(0x475569);
  g.rect(12, 10, 8, 1);
  g.fill(0x475569);

  g.roundRect(3, 5, 5, 2, 0.5);
  g.fill(0x64748b);
  g.rect(4, 6, 3, 0.5);
  g.fill({ color: 0x94a3b8, alpha: 0.5 });

  g.roundRect(25, 5, 3, 4, 1);
  g.fill(0x64748b);

  g.roundRect(1, 4, 2, 3, 0.5);
  g.fill(0xf1f5f9);
  g.rect(1, 5, 2, 1.5);
  g.fill(0xd97706);

  store(g, key, W, H);
}

export function generateChairTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 16;
  const H = 18;

  g.roundRect(3, 0, 10, 7, 2);
  g.fill(0x475569);
  g.roundRect(4, 1, 8, 5, 1.5);
  g.fill(0x64748b);

  g.roundRect(3, 7, 10, 4, 1.5);
  g.fill(0x475569);
  g.roundRect(4, 8, 8, 2, 1);
  g.fill(0x64748b);

  g.rect(7, 11, 2, 2);
  g.fill(0x334155);

  g.roundRect(4, 13, 8, 1.5, 0.5);
  g.fill(0x334155);

  g.rect(3, 14, 2, 4);
  g.rect(11, 14, 2, 4);
  g.fill(0x1e293b);

  store(g, key, W, H);
}

export function generateDeptChairTexture(key: string, deptColor: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 16;
  const H = 18;

  const base = hexToNum(deptColor);
  const dark = darken(deptColor, 30);
  const light = lighten(deptColor, 20);

  g.roundRect(3, 0, 10, 7, 2);
  g.fill(base);
  g.roundRect(4, 1, 8, 5, 1.5);
  g.fill(light);

  g.roundRect(3, 7, 10, 4, 1.5);
  g.fill(base);
  g.roundRect(4, 8, 8, 2, 1);
  g.fill(light);

  g.rect(7, 11, 2, 2);
  g.fill(0x475569);

  g.roundRect(4, 13, 8, 1.5, 0.5);
  g.fill(0x475569);

  g.rect(3, 14, 2, 4);
  g.rect(11, 14, 2, 4);
  g.fill(0x334155);

  store(g, key, W, H);
}

export function generateBookshelfTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 32;
  const H = 32;

  g.roundRect(0, 0, W, H, 2);
  g.fill(0xd4a574);

  const shelfY = [1, 9, 17, 25];
  const bookColors = [0x6366f1, 0xef4444, 0x10b981, 0xf59e0b, 0x8b5cf6, 0xec4899, 0x06b6d4, 0x84cc16];

  for (let s = 0; s < shelfY.length; s++) {
    const sy = shelfY[s];
    g.rect(2, sy, W - 4, 6);
    g.fill(0xc49464);
    g.roundRect(1, sy + 6, W - 2, 1.5, 0.5);
    g.fill(0xbe8c5a);

    let bx = 3;
    for (let b = 0; b < 6 && bx < W - 5; b++) {
      const bw = 2 + (b % 3 === 0 ? 1 : 0);
      const bh = 4 + ((s + b) % 2);
      g.roundRect(bx, sy + 6 - bh, bw, bh, 0.5);
      g.fill(bookColors[(s * 6 + b) % bookColors.length]);
      bx += bw + 0.8;
    }
  }

  g.rect(0, 0, 2, H);
  g.rect(W - 2, 0, 2, H);
  g.fill(0xbe8c5a);

  store(g, key, W, H);
}

export function generatePlantTexture(key: string, variant: number = 0): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 16;
  const H = 28;

  g.roundRect(4, 19, 8, 7, 1);
  g.fill(0xd97706);
  g.roundRect(3, 18, 10, 2, 1);
  g.fill(0xb45309);
  g.roundRect(5, 25, 6, 2, 1);
  g.fill(0xb45309);

  if (variant === 0) {
    g.roundRect(6, 4, 4, 15, 2);
    g.fill(0x16a34a);
    g.roundRect(3, 2, 10, 8, 4);
    g.fill(0x22c55e);
    g.roundRect(5, 0, 6, 5, 3);
    g.fill(0x16a34a);
    g.circle(8, 4, 2);
    g.fill({ color: 0x4ade80, alpha: 0.6 });
  } else if (variant === 1) {
    g.roundRect(5, 10, 6, 9, 3);
    g.fill(0x059669);
    g.roundRect(4, 12, 8, 5, 4);
    g.fill(0x10b981);
    g.circle(8, 14, 1.5);
    g.fill({ color: 0x6ee7b7, alpha: 0.5 });
  } else {
    g.rect(7, 5, 2, 14);
    g.fill(0x16a34a);
    g.roundRect(3, 6, 4, 6, 2);
    g.fill(0x22c55e);
    g.roundRect(9, 8, 4, 6, 2);
    g.fill(0x22c55e);
    g.circle(7, 4, 3);
    g.fill(0xf472b6);
  }

  store(g, key, W, H);
}

export function generateSofaTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 48;
  const H = 24;

  g.roundRect(0, 4, W, 16, 4);
  g.fill(0x7c3aed);
  g.roundRect(4, 6, 12, 10, 3);
  g.fill(0x8b5cf6);
  g.roundRect(18, 6, 12, 10, 3);
  g.fill(0x8b5cf6);
  g.roundRect(32, 6, 12, 10, 3);
  g.fill(0x8b5cf6);

  g.roundRect(0, 2, 4, 18, 2);
  g.fill(0x6d28d9);
  g.roundRect(44, 2, 4, 18, 2);
  g.fill(0x6d28d9);

  g.roundRect(2, 20, 4, 4, 1);
  g.roundRect(42, 20, 4, 4, 1);
  g.fill(0x4c1d95);

  store(g, key, W, H);
}

export function generateCoffeeMachineTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 16;
  const H = 28;

  g.roundRect(2, 3, 12, 21, 2);
  g.fill(0x475569);
  g.roundRect(3, 4, 10, 19, 1.5);
  g.fill(0x64748b);

  g.roundRect(1, 1, 14, 3, 1);
  g.fill(0x334155);

  g.roundRect(4, 6, 8, 4, 1);
  g.fill(0x1e293b);
  g.circle(6, 8, 1.5);
  g.fill(0x22c55e);

  g.roundRect(4, 12, 8, 6, 1);
  g.fill(0x1e293b);
  g.roundRect(5, 14, 5, 4, 1);
  g.fill(0xf1f5f9);
  g.rect(6, 15, 3, 2);
  g.fill(0xd97706);

  g.circle(5, 22, 1.5);
  g.fill(0xef4444);
  g.circle(9, 22, 1.5);
  g.fill(0x22c55e);

  g.roundRect(1, 24, 14, 4, 1);
  g.fill(0x334155);

  store(g, key, W, H);
}

export function generateWhiteboardTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 32;
  const H = 24;

  g.roundRect(0, 0, W, H, 2);
  g.fill(0x94a3b8);
  g.roundRect(2, 2, W - 4, H - 6, 1);
  g.fill(0xf8fafc);

  g.roundRect(4, 4, 10, 1, 0.5);
  g.fill(0x6366f1);
  g.roundRect(4, 7, 14, 1, 0.5);
  g.fill(0x6366f1);
  g.roundRect(4, 10, 8, 1, 0.5);
  g.fill(0x6366f1);

  g.roundRect(4, 13, 12, 1, 0.5);
  g.fill(0xef4444);
  g.roundRect(20, 4, 6, 1, 0.5);
  g.fill(0x10b981);

  g.roundRect(4, H - 4, W - 8, 2, 0.5);
  g.fill(0x64748b);
  g.circle(7, H - 3, 1.5);
  g.fill(0xef4444);
  g.circle(12, H - 3, 1.5);
  g.fill(0x3b82f6);
  g.circle(17, H - 3, 1.5);
  g.fill(0x22c55e);

  store(g, key, W, H);
}

export function generateWaterCoolerTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 14;
  const H = 28;

  g.roundRect(3, 0, 8, 10, 2);
  g.fill(0x7dd3fc);
  g.roundRect(4, 1, 6, 8, 1.5);
  g.fill(0xbae6fd);
  g.circle(6, 4, 1);
  g.fill({ color: 0xffffff, alpha: 0.5 });

  g.rect(5, 10, 4, 2);
  g.fill(0x7dd3fc);

  g.roundRect(2, 12, 10, 10, 2);
  g.fill(0xe2e8f0);
  g.roundRect(3, 13, 8, 8, 1.5);
  g.fill(0xf1f5f9);

  g.circle(4, 16, 1.5);
  g.fill(0x3b82f6);
  g.circle(10, 16, 1.5);
  g.fill(0xef4444);

  g.rect(3, 19, 8, 1);
  g.fill(0xcbd5e1);

  g.roundRect(2, 22, 2, 6, 0.5);
  g.roundRect(10, 22, 2, 6, 0.5);
  g.fill(0x94a3b8);

  store(g, key, W, H);
}

export function generateDoorTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 16;
  const H = 4;

  g.roundRect(0, 0, W, H, 1);
  g.fill(0xd4a574);
  g.rect(0, 0, W, 1);
  g.fill({ color: 0xe0b88a, alpha: 0.5 });

  store(g, key, W, H);
}

export function generateBubbleTexture(key: string): void {
  if (_cache.has(key)) return;
  const g = new Graphics();
  const W = 80;
  const H = 28;

  g.roundRect(0, 0, W, H - 6, 8);
  g.fill(0xffffff);
  g.poly([14, H - 6, 22, H - 6, 10, H]);
  g.fill(0xffffff);
  g.roundRect(0, 0, W, H - 6, 8);
  g.stroke({ color: 0xcbd5e1, width: 1 });

  store(g, key, W, H);
}

export function generateLabelBg(
  key: string,
  width: number,
  height: number,
  bgColor: number,
  borderColor: number,
): void {
  if (_cache.has(key)) return;
  const g = new Graphics();

  g.roundRect(0, 0, width, height, 6);
  g.fill({ color: bgColor, alpha: 0.85 });
  g.roundRect(0, 0, width, height, 6);
  g.stroke({ color: borderColor, width: 1, alpha: 0.4 });

  store(g, key, width, height);
}

// Legacy character exports — no longer used for rendering but kept for hashString
export function generateCharacterTexture(_key: string, _name: string): void { /* noop */ }
export function generateSittingCharacterTexture(_key: string, _name: string): void { /* noop */ }
