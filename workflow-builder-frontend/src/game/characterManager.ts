/**
 * Manages Humaaans-style character sprites composed from layered SVG parts
 * (head + torso + bottom). Uses GSAP for idle breathing, status bubbles,
 * tooltips, and name labels.
 */
import { Container, Sprite, Text, Graphics } from 'pixi.js';
import gsap from 'gsap';
import type { OfficeAgent, AgentStatusEvent } from '../types/department';
import { CharacterState, type Seat } from './types';
import { getCharacterParts, hashString } from './assetLoader';
import { fitLabel } from './fitLabel';

const CHAR_SCALE = 0.45;
/** Seats are 240 wide: a name wider than this would run into the one at the next desk. */
const NAME_MAX_WIDTH = 200;
const LABEL_FONT = 'IBM Plex Sans, system-ui, -apple-system, sans-serif';

const LABEL_STYLE = {
  fontSize: 11,
  fontFamily: LABEL_FONT,
  fontWeight: '600' as const,
  fill: '#ffffff',
  letterSpacing: 0.3,
};

const BADGE_STYLE = {
  fontSize: 8,
  fontFamily: LABEL_FONT,
  fontWeight: '500' as const,
  fill: '#ffffff',
};

const BUBBLE_STYLE = {
  fontSize: 9,
  fontFamily: LABEL_FONT,
  fill: '#333333',
};

export interface ManagedCharacter {
  agent: OfficeAgent;
  container: Container;
  bodyContainer: Container;
  headSprite: Sprite;
  torsoSprite: Sprite;
  bottomSprite: Sprite;
  nameLabel: Text;
  nameBg: Graphics;
  badges: Container;
  bubble: Container | null;
  state: CharacterState;
  seatCol: number;
  seatRow: number;
  tweens: gsap.core.Tween[];
}

export function createCharacter(
  agent: OfficeAgent,
  seat: Seat,
  pixelX: number,
  pixelY: number,
): ManagedCharacter {
  const parts = getCharacterParts(agent.node_name);
  const container = new Container();
  container.position.set(pixelX, pixelY);

  const bodyContainer = new Container();
  bodyContainer.scale.set(CHAR_SCALE);

  // Stack: bottom at y=0, torso above bottom, head above torso
  const bottomSprite = new Sprite(parts.bottom);
  bottomSprite.anchor.set(0.5, 0);
  bottomSprite.position.set(0, 0);

  const torsoSprite = new Sprite(parts.torso);
  torsoSprite.anchor.set(0.5, 1);
  torsoSprite.position.set(0, -2);

  const headSprite = new Sprite(parts.head);
  headSprite.anchor.set(0.5, 1);
  const headY = -2 - torsoSprite.height + 6;
  headSprite.position.set(0, headY);

  bodyContainer.addChild(bottomSprite);
  bodyContainer.addChild(torsoSprite);
  bodyContainer.addChild(headSprite);

  container.addChild(bodyContainer);

  bodyContainer.eventMode = 'static';
  bodyContainer.cursor = 'pointer';

  const breathTween = gsap.to(headSprite, {
    y: headSprite.y - 1.5,
    duration: (1800 + hashString(agent.node_id) % 600) / 1000,
    yoyo: true,
    repeat: -1,
    ease: 'sine.inOut',
  });

  const nameBg = new Graphics();
  container.addChild(nameBg);

  const labelY = headY * CHAR_SCALE - 16;
  const nameLabel = new Text({ text: agent.node_name, style: LABEL_STYLE });
  nameLabel.anchor.set(0.5, 0.5);
  nameLabel.position.set(0, labelY);
  fitLabel(nameLabel, agent.node_name, NAME_MAX_WIDTH);
  container.addChild(nameLabel);

  const labelW = nameLabel.width + 14;
  const labelH = nameLabel.height + 8;
  nameBg.roundRect(
    -labelW / 2,
    nameLabel.y - labelH / 2,
    labelW,
    labelH,
    6,
  );
  nameBg.fill({ color: 0x1e293b, alpha: 0.85 });

  const badges = new Container();
  badges.position.set(0, nameLabel.y + labelH / 2 + 4);
  container.addChild(badges);

  const typeText = getShortType(agent.node_type);
  if (typeText) {
    addBadge(badges, typeText, 0x6366f1, 0);
  }

  return {
    agent,
    container,
    bodyContainer,
    headSprite,
    torsoSprite,
    bottomSprite,
    nameLabel,
    nameBg,
    badges,
    bubble: null,
    state: CharacterState.IDLE,
    seatCol: seat.col,
    seatRow: seat.row,
    tweens: [breathTween],
  };
}

function addBadge(parent: Container, text: string, color: number, offsetX: number): void {
  const label = new Text({ text, style: BADGE_STYLE });
  label.anchor.set(0.5, 0.5);
  label.position.set(offsetX, 0);

  const bg = new Graphics();
  const pw = label.width + 10;
  const ph = label.height + 4;
  bg.roundRect(offsetX - pw / 2, -ph / 2, pw, ph, 4);
  bg.fill({ color, alpha: 0.85 });
  parent.addChild(bg);
  parent.addChild(label);
}

function getShortType(nodeType: string): string {
  const lower = nodeType.toLowerCase();
  if (lower.includes('llm') || lower.includes('ai')) return 'AI';
  if (lower.includes('tool')) return 'TOOL';
  if (lower.includes('decision') || lower.includes('router')) return 'ROUTER';
  if (lower.includes('start')) return 'START';
  if (lower.includes('end')) return 'END';
  if (lower.includes('human')) return 'HUMAN';
  if (lower.includes('code')) return 'CODE';
  if (lower.includes('review')) return 'REVIEW';
  return nodeType.substring(0, 4).toUpperCase();
}

export function updateCharacterStatus(
  character: ManagedCharacter,
  event: AgentStatusEvent,
): void {
  if (event.status === 'idle') {
    character.state = CharacterState.IDLE;
    removeBubble(character);
    character.bodyContainer.alpha = 1;
  } else if (event.status === 'thinking') {
    character.state = CharacterState.THINKING;
    showBubble(character, 'Thinking...', true);
    character.bodyContainer.alpha = 0.9;
  } else {
    character.state = CharacterState.WORKING;
    const detail = event.detail.length > 22
      ? event.detail.substring(0, 20) + '...'
      : event.detail;
    showBubble(character, detail, false);
    character.bodyContainer.alpha = 0.95;
  }
}

function showBubble(character: ManagedCharacter, text: string, isThinking: boolean): void {
  removeBubble(character);

  const bubbleContainer = new Container();
  bubbleContainer.position.set(0, character.nameLabel.y - 20);

  const bubbleW = Math.max(70, text.length * 6 + 24);
  const bubbleG = new Graphics();
  bubbleG.roundRect(-bubbleW / 2, -14, bubbleW, 28, 8);
  bubbleG.fill({ color: 0xffffff, alpha: 0.95 });
  bubbleG.roundRect(-bubbleW / 2, -14, bubbleW, 28, 8);
  bubbleG.stroke({
    color: isThinking ? 0x7c3aed : 0x10b981,
    width: 1.5,
    alpha: 0.8,
  });
  bubbleG.poly([-4, 14, 4, 14, 0, 20]);
  bubbleG.fill({ color: 0xffffff, alpha: 0.95 });
  bubbleContainer.addChild(bubbleG);

  const dot = new Graphics();
  dot.circle(-bubbleW / 2 + 10, 0, 4);
  dot.fill(isThinking ? 0x7c3aed : 0x10b981);
  bubbleContainer.addChild(dot);

  const label = new Text({
    text,
    style: { ...BUBBLE_STYLE, fill: isThinking ? '#7C3AED' : '#10b981' },
  });
  label.anchor.set(0.5, 0.5);
  label.position.set(4, 0);
  bubbleContainer.addChild(label);

  character.container.addChild(bubbleContainer);
  character.bubble = bubbleContainer;

  bubbleContainer.alpha = 0;
  bubbleContainer.scale.set(0.5);
  const showTween = gsap.to(bubbleContainer, {
    alpha: 1,
    pixi: { scaleX: 1, scaleY: 1 },
    duration: 0.25,
    ease: 'back.out(1.7)',
  });
  character.tweens.push(showTween);

  if (isThinking) {
    let dotCount = 0;
    const thinkTween = gsap.to({}, {
      duration: 0.4,
      repeat: -1,
      onRepeat: () => {
        if (!character.bubble) return;
        dotCount = (dotCount + 1) % 4;
        label.text = `Thinking${'.'.repeat(dotCount)}`;
      },
    });
    character.tweens.push(thinkTween);
  }
}

function removeBubble(character: ManagedCharacter): void {
  if (!character.bubble) return;
  const b = character.bubble;
  character.bubble = null;

  gsap.to(b, {
    alpha: 0,
    pixi: { scaleX: 0.5, scaleY: 0.5 },
    duration: 0.15,
    onComplete: () => { try { b.destroy({ children: true }); } catch { /* already gone */ } },
  });
}

export function showTooltip(container: Container, agent: OfficeAgent): void {
  hideTooltip(container);

  const tooltipW = 160;
  const tooltipH = 64;
  const tooltipContainer = new Container();
  tooltipContainer.label = 'tooltip';

  const bg = new Graphics();
  bg.roundRect(-tooltipW / 2, -100, tooltipW, tooltipH, 8);
  bg.fill({ color: 0x0f172a, alpha: 0.95 });
  bg.roundRect(-tooltipW / 2, -100, tooltipW, tooltipH, 8);
  bg.stroke({ color: 0x6366f1, width: 1.5, alpha: 0.6 });
  tooltipContainer.addChild(bg);

  const t1 = new Text({
    text: agent.node_name,
    style: { fontSize: 10, fontFamily: LABEL_FONT, fontWeight: '600', fill: '#ffffff' },
  });
  t1.anchor.set(0.5, 0);
  t1.position.set(0, -94);
  fitLabel(t1, agent.node_name, tooltipW - 16);
  tooltipContainer.addChild(t1);

  const t2 = new Text({
    text: agent.workflow_name || 'No workflow',
    style: { fontSize: 8, fontFamily: LABEL_FONT, fill: '#94a3b8' },
  });
  t2.anchor.set(0.5, 0);
  t2.position.set(0, -80);
  tooltipContainer.addChild(t2);

  const t3 = new Text({
    text: agent.node_type,
    style: { fontSize: 9, fontFamily: LABEL_FONT, fontWeight: '500', fill: '#818cf8' },
  });
  t3.anchor.set(0.5, 0);
  t3.position.set(0, -68);
  tooltipContainer.addChild(t3);

  if (agent.description) {
    const t4 = new Text({
      text: agent.description.length > 40
        ? agent.description.substring(0, 38) + '...'
        : agent.description,
      style: {
        fontSize: 7,
        fontFamily: LABEL_FONT,
        fill: '#64748b',
        wordWrap: true,
        wordWrapWidth: tooltipW - 16,
      },
    });
    t4.anchor.set(0.5, 0);
    t4.position.set(0, -54);
    tooltipContainer.addChild(t4);
  }

  container.addChild(tooltipContainer);
}

export function hideTooltip(container: Container): void {
  const toRemove = container.children.filter((child) => child.label === 'tooltip');
  toRemove.forEach((item) => {
    container.removeChild(item);
    item.destroy({ children: true });
  });
}

export function destroyCharacter(character: ManagedCharacter): void {
  character.tweens.forEach((t) => t.kill());
  character.tweens.length = 0;
  if (character.bubble) {
    try { character.bubble.destroy({ children: true }); } catch { /* already gone */ }
    character.bubble = null;
  }
  try { character.container.destroy({ children: true }); } catch { /* already gone */ }
}
