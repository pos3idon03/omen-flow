/**
 * CharacterLayer: renders Humaaans-style agent characters at seat positions,
 * handles hover interactions (pointer events), and forwards AgentStatusEvent
 * updates to the character manager.
 */
import { useEffect, useRef, useImperativeHandle, forwardRef } from 'react';
import { Container } from 'pixi.js';
import type { Application as PixiApp } from 'pixi.js';
import type { OfficeLayout } from './types';
import type { OfficeAgent, AgentStatusEvent } from '../types/department';
import { TILE_SIZE } from './tileMap';
import {
  createCharacter,
  updateCharacterStatus,
  showTooltip,
  hideTooltip,
  destroyCharacter,
  type ManagedCharacter,
} from './characterManager';

export interface CharacterLayerHandle {
  handleAgentStatus: (event: AgentStatusEvent) => void;
}

interface CharacterLayerProps {
  layout: OfficeLayout;
  agents: OfficeAgent[];
  app: PixiApp;
  parent: Container;
  scale: number;
}

const CharacterLayer = forwardRef<CharacterLayerHandle, CharacterLayerProps>(
  function CharacterLayer({ layout, agents, app, parent, scale }, ref) {
    const charactersRef = useRef<Map<string, ManagedCharacter>>(new Map());
    const containerRef = useRef<Container | null>(null);
    const SCALED_TILE = TILE_SIZE * scale;

    useImperativeHandle(ref, () => ({
      handleAgentStatus: (event: AgentStatusEvent) => {
        const character = charactersRef.current.get(event.node_id);
        if (character) {
          updateCharacterStatus(character, event);
        }
      },
    }));

    useEffect(() => {
      const characters = new Map<string, ManagedCharacter>();
      const entityLayer = new Container();
      entityLayer.sortableChildren = true;

      layout.seats.forEach((seat) => {
        if (!seat.agentNodeId) return;
        const agent = agents.find((a) => a.node_id === seat.agentNodeId);
        if (!agent) return;

        const px = seat.col * SCALED_TILE + SCALED_TILE / 2;
        const py = seat.row * SCALED_TILE;

        const mc = createCharacter(agent, seat, px, py);
        mc.container.zIndex = py + SCALED_TILE + 1;

        mc.bodyContainer.on('pointerover', () => {
          mc.bodyContainer.alpha = 0.85;
          showTooltip(mc.container, agent);
          app.canvas.title = agent.node_name;
        });
        mc.bodyContainer.on('pointerout', () => {
          if (mc.state === 'idle') {
            mc.bodyContainer.alpha = 1;
          }
          hideTooltip(mc.container);
          app.canvas.title = '';
        });

        entityLayer.addChild(mc.container);
        characters.set(agent.node_id, mc);
      });

      parent.addChild(entityLayer);
      containerRef.current = entityLayer;
      charactersRef.current = characters;

      return () => {
        characters.forEach((mc) => { try { destroyCharacter(mc); } catch { /* gone */ } });
        characters.clear();
        try { parent.removeChild(entityLayer); } catch { /* destroyed */ }
        try { entityLayer.destroy({ children: true }); } catch { /* gone */ }
        containerRef.current = null;
      };
    }, [layout, agents, app, parent, scale, SCALED_TILE]);

    return null;
  },
);

export default CharacterLayer;
