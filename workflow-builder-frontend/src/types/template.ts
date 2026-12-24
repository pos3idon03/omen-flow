export type ArtifactCategory = 'image' | 'logo' | 'palette' | 'presentation' | 'newsletter' | 'spreadsheet' | 'report' | 'other';

export interface PaletteColor {
  name: string;
  /** Like #DC1C2E. */
  hex: string;
}

/** What is stored once and used by agents and workflows. The server calls all of them templates. */
export interface Artifact {
  id: string;
  name: string;
  category: ArtifactCategory;
  /** Empty for a palette, which has no file. */
  file_type: string;
  file_size: number;
  storage_path: string;
  signed_url: string;
  description: string;
  tags: string[];
  is_default: boolean;
  created_at: string;
  updated_at: string;
  /** Only a palette has them. */
  colors: PaletteColor[];
  /** Of an image or a logo. */
  width: number | null;
  height: number | null;
}

export interface PaletteRequest {
  name: string;
  description: string;
  tags: string[];
  colors: PaletteColor[];
}

export type UpdateArtifactRequest = Partial<PaletteRequest>;

/** The names of what uses it. */
export interface ArtifactUses {
  agents: string[];
  workflows: string[];
}

/** Where the app puts the logo onto an image that an agent has made. */
export interface LogoPlacement {
  position: 'top_left' | 'top_right' | 'bottom_left' | 'bottom_right';
  size: 'small' | 'medium' | 'large';
}
