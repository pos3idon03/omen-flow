/**
 * OfficeRenderer: top-level React component that bridges the PixiJS Application
 * and the office visualization. Preloads Humaaans SVG assets, creates a
 * pixi-viewport for pan/zoom, builds the office layout, and coordinates
 * RoomLayer + CharacterLayer.
 */
import { useEffect, useRef, useState, forwardRef, useImperativeHandle, useCallback } from 'react';
import { Container, Text, Graphics } from 'pixi.js';
import type { Application as PixiApp } from 'pixi.js';
import { Viewport } from 'pixi-viewport';
import type { Department, OfficeAgent, AgentStatusEvent } from '../types/department';
import type { OfficeLayout } from './types';
import { TILE_SIZE } from './tileMap';
import { buildLayout } from './layoutBuilder';
import { setRenderer, clearTextureCache } from './assetGenerator';
import { loadCharacterAssets, areAssetsLoaded } from './assetLoader';
import RoomLayer from './RoomLayer';
import CharacterLayer, { type CharacterLayerHandle } from './CharacterLayer';

const SCALE = 3;
const SCALED_TILE = TILE_SIZE * SCALE;
const LABEL_FONT = 'IBM Plex Sans, system-ui, -apple-system, sans-serif';

export interface OfficeRendererHandle {
  fitCamera: () => void;
  handleAgentStatus: (event: AgentStatusEvent) => void;
}

interface OfficeRendererProps {
  app: PixiApp;
  departments: Department[];
  agents: OfficeAgent[];
}

const OfficeRenderer = forwardRef<OfficeRendererHandle, OfficeRendererProps>(
  function OfficeRenderer({ app, departments, agents }, ref) {
    const viewportRef = useRef<Viewport | null>(null);
    const charLayerRef = useRef<CharacterLayerHandle>(null);
    const [viewportReady, setViewportReady] = useState(false);
    const [assetsReady, setAssetsReady] = useState(areAssetsLoaded());
    const [layout, setLayout] = useState<OfficeLayout | null>(null);
    const emptyStateRef = useRef<Container | null>(null);

    const fitCamera = useCallback(() => {
      const vp = viewportRef.current;
      if (!layout || !vp) return;

      const mapW = layout.cols * SCALED_TILE;
      const mapH = layout.rows * SCALED_TILE;
      const zx = vp.screenWidth / mapW;
      const zy = vp.screenHeight / mapH;
      const zoom = Math.min(zx, zy, 2) * 0.9;
      vp.setZoom(Math.max(0.3, Math.min(zoom, 2)));
      vp.moveCenter(mapW / 2, mapH / 2);
    }, [layout]);

    useImperativeHandle(ref, () => ({
      fitCamera,
      handleAgentStatus: (event: AgentStatusEvent) => {
        charLayerRef.current?.handleAgentStatus(event);
      },
    }));

    // Preload Humaaans SVG assets
    useEffect(() => {
      if (assetsReady) return;
      let cancelled = false;
      loadCharacterAssets().then(() => {
        if (!cancelled) setAssetsReady(true);
      });
      return () => { cancelled = true; };
    }, [assetsReady]);

    // Initialize viewport once
    useEffect(() => {
      if (!app.renderer) return;
      setRenderer(app.renderer);

      const vp = new Viewport({
        screenWidth: app.screen.width,
        screenHeight: app.screen.height,
        events: app.renderer.events,
      });
      vp.drag().pinch().wheel().decelerate()
        .clampZoom({ minScale: 0.3, maxScale: 4 });

      app.stage.addChild(vp);
      viewportRef.current = vp;
      setViewportReady(true);

      const onResize = () => {
        vp.resize(app.screen.width, app.screen.height);
      };
      app.renderer.on('resize', onResize);

      return () => {
        setViewportReady(false);
        viewportRef.current = null;
        try { app.renderer?.off('resize', onResize); } catch { /* destroyed */ }
        try { app.stage?.removeChild(vp); } catch { /* gone */ }
        try { vp.destroy({ children: true }); } catch { /* already cleaned */ }
        clearTextureCache();
      };
    }, [app]);

    // Build layout when data changes
    useEffect(() => {
      if (!viewportReady || !assetsReady) return;
      // The textures stay: the sprites of the old layout are drawn until React has replaced them.
      if (app.renderer) setRenderer(app.renderer);

      if (departments.length === 0) {
        setLayout(null);
        return;
      }

      const newLayout = buildLayout(departments, agents);
      setLayout(newLayout);
    }, [departments, agents, app, viewportReady, assetsReady]);

    // Fit camera after layout is set
    useEffect(() => {
      if (layout) {
        requestAnimationFrame(() => fitCamera());
      }
    }, [layout, fitCamera]);

    // Render empty state when no departments
    useEffect(() => {
      const vp = viewportRef.current;
      if (!vp || !viewportReady || departments.length > 0) return;

      const emptyContainer = renderEmptyState(vp, app);
      emptyStateRef.current = emptyContainer;

      return () => {
        if (emptyStateRef.current) {
          try { vp.removeChild(emptyStateRef.current); } catch { /* gone */ }
          try { emptyStateRef.current.destroy({ children: true }); } catch { /* gone */ }
          emptyStateRef.current = null;
        }
      };
    }, [viewportReady, departments.length === 0, app]);

    const vp = viewportRef.current;
    if (!viewportReady || !assetsReady || !vp || !layout || departments.length === 0) return null;

    return (
      <>
        <RoomLayer layout={layout} app={app} parent={vp} scale={SCALE} />
        <CharacterLayer
          ref={charLayerRef}
          layout={layout}
          agents={agents}
          app={app}
          parent={vp}
          scale={SCALE}
        />
      </>
    );
  },
);

function renderEmptyState(parent: Container, app: PixiApp): Container {
  const wrapper = new Container();
  const cx = app.screen.width / 2;
  const cy = app.screen.height / 2;

  const bg = new Graphics();
  bg.roundRect(cx - 200, cy - 55, 400, 110, 12);
  bg.fill({ color: 0x0f172a, alpha: 0.85 });
  bg.roundRect(cx - 200, cy - 55, 400, 110, 12);
  bg.stroke({ color: 0x334155, width: 1, alpha: 0.5 });
  wrapper.addChild(bg);

  const t1 = new Text({
    text: 'No departments yet',
    style: { fontSize: 18, fontFamily: LABEL_FONT, fontWeight: '600', fill: '#94a3b8' },
  });
  t1.anchor.set(0.5, 0.5);
  t1.position.set(cx, cy - 16);
  wrapper.addChild(t1);

  const t2 = new Text({
    text: 'Create departments and assign agents to see them here',
    style: { fontSize: 12, fontFamily: LABEL_FONT, fill: '#64748b' },
  });
  t2.anchor.set(0.5, 0.5);
  t2.position.set(cx, cy + 12);
  wrapper.addChild(t2);

  parent.addChild(wrapper);
  return wrapper;
}

export default OfficeRenderer;
