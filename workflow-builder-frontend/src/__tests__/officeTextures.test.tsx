import { describe, it, expect, vi } from 'vitest';
import { render } from '@testing-library/react';
import type { Application } from 'pixi.js';

/** A PixiJS object on which every property and every method exists. */
vi.mock('pixi.js', () => {
  const anything = (): unknown => new Proxy(function () {}, {
    get: (target: Record<string | symbol, unknown>, key) => (key in target ? target[key] : (target[key] = anything())),
    set: (target, key, value) => { target[key] = value; return true; },
    apply: () => undefined,
  });
  const Thing = function () { return anything(); };
  return { Container: Thing, Graphics: Thing, Text: Thing, Sprite: Thing, Rectangle: Thing, Texture: { EMPTY: {} }, Assets: {} };
});
vi.mock('pixi-viewport', async () => ({
  Viewport: vi.fn().mockImplementation(() => {
    const viewport: Record<string, unknown> = { screenWidth: 800, screenHeight: 600 };
    for (const name of ['drag', 'pinch', 'wheel', 'decelerate', 'clampZoom']) viewport[name] = () => viewport;
    for (const name of ['setZoom', 'moveCenter', 'addChild', 'removeChild', 'destroy', 'resize']) viewport[name] = vi.fn();
    return viewport;
  }),
}));
vi.mock('../game/assetLoader', () => ({ loadCharacterAssets: vi.fn(), areAssetsLoaded: () => true }));
vi.mock('../game/CharacterLayer', () => ({ default: () => null }));

import OfficeRenderer from '../game/OfficeRenderer';

const department = { id: 'd1', name: 'Sales', description: '', color: '#cc3344', icon: '' };

function office() {
  const textures: { height: number; destroy: ReturnType<typeof vi.fn> }[] = [];
  const renderer = {
    events: {}, on: vi.fn(), off: vi.fn(),
    generateTexture: () => {
      const texture = { height: 16, destroy: vi.fn() };
      textures.push(texture);
      return texture;
    },
  };
  const app = {
    renderer, stage: { addChild: vi.fn(), removeChild: vi.fn() }, screen: { width: 800, height: 600 },
  } as unknown as Application;
  const shown = (color = department.color) => (
    <OfficeRenderer app={app} departments={[{ ...department, color }] as never} agents={[]} />
  );
  return { textures, shown };
}

describe('the pictures of the office', () => {
  it('stay usable while new data arrives, because the old sprites are drawn until they are replaced', () => {
    const { textures, shown } = office();
    const { rerender } = render(shown());
    expect(textures.length).toBeGreaterThan(0);
    rerender(shown());
    expect(textures.filter((t) => t.destroy.mock.calls.length > 0)).toEqual([]);
  });

  it('are made anew for a department that got another color', () => {
    const { textures, shown } = office();
    const { rerender } = render(shown());
    const before = textures.length;
    rerender(shown('#00aa00'));
    expect(textures.length).toBe(before + 1);
  });

  it('are released when the office is left', () => {
    const { textures, shown } = office();
    render(shown()).unmount();
    expect(textures.length).toBeGreaterThan(0);
    expect(textures.every((t) => t.destroy.mock.calls.length === 1)).toBe(true);
  });
});
