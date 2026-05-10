/**
 * Preloads Humaaans-style SVG character parts via PixiJS v8 Assets API.
 * Each agent gets a deterministic mix-and-match combination of head,
 * torso, and sitting-bottom based on a hash of their name.
 */
import { Assets, Texture } from 'pixi.js';

export const HEADS = ['afro', 'short', 'long', 'ponytail', 'curly', 'buzz', 'hijab', 'bun'] as const;
export const TORSOS = ['hoodie', 'blazer', 'tshirt', 'sweater', 'longsleeve', 'vest'] as const;
export const SITTING_BOTTOMS = ['jeans', 'slacks', 'skirt', 'shorts'] as const;

export type HeadVariant = (typeof HEADS)[number];
export type TorsoVariant = (typeof TORSOS)[number];
export type SittingVariant = (typeof SITTING_BOTTOMS)[number];

let _loaded = false;

function buildManifest(): Record<string, string> {
  const m: Record<string, string> = {};
  for (const h of HEADS) m[`head_${h}`] = `/assets/humaaans/heads/${h}.svg`;
  for (const t of TORSOS) m[`torso_${t}`] = `/assets/humaaans/torsos/${t}.svg`;
  for (const s of SITTING_BOTTOMS) m[`sit_${s}`] = `/assets/humaaans/bottoms/sitting/${s}.svg`;
  return m;
}

export async function loadCharacterAssets(): Promise<void> {
  if (_loaded) return;
  const manifest = buildManifest();

  const entries = Object.entries(manifest);
  for (const [alias, src] of entries) {
    Assets.add({ alias, src });
  }

  await Assets.load(entries.map(([alias]) => alias));
  _loaded = true;
}

export function areAssetsLoaded(): boolean {
  return _loaded;
}

export function hashString(str: string): number {
  let hash = 0;
  for (let i = 0; i < str.length; i++) {
    hash = ((hash << 5) - hash + str.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
}

export interface CharacterParts {
  head: Texture;
  torso: Texture;
  bottom: Texture;
  headVariant: HeadVariant;
  torsoVariant: TorsoVariant;
  bottomVariant: SittingVariant;
}

export function getCharacterParts(agentName: string): CharacterParts {
  const h = hashString(agentName);
  const headVariant = HEADS[h % HEADS.length];
  const torsoVariant = TORSOS[(h >> 4) % TORSOS.length];
  const bottomVariant = SITTING_BOTTOMS[(h >> 8) % SITTING_BOTTOMS.length];

  return {
    head: Assets.get<Texture>(`head_${headVariant}`) ?? Texture.EMPTY,
    torso: Assets.get<Texture>(`torso_${torsoVariant}`) ?? Texture.EMPTY,
    bottom: Assets.get<Texture>(`sit_${bottomVariant}`) ?? Texture.EMPTY,
    headVariant,
    torsoVariant,
    bottomVariant,
  };
}
