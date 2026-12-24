import type { Artifact, ArtifactCategory, LogoPlacement, PaletteColor } from '../types/template';

/** In the order in which they are shown. */
export const CATEGORIES: { value: ArtifactCategory; label: string; plural: string }[] = [
  { value: 'image', label: 'Image', plural: 'Images' },
  { value: 'logo', label: 'Logo', plural: 'Logos' },
  { value: 'palette', label: 'Color palette', plural: 'Color palettes' },
  { value: 'presentation', label: 'Presentation', plural: 'Presentations' },
  { value: 'newsletter', label: 'Newsletter', plural: 'Newsletters' },
  { value: 'spreadsheet', label: 'Spreadsheet', plural: 'Spreadsheets' },
  { value: 'report', label: 'Report', plural: 'Reports' },
  { value: 'other', label: 'Other', plural: 'Others' },
];

export const isPicture = (category: ArtifactCategory) => category === 'image' || category === 'logo';
export const MAX_PICTURE = 10 * 1024 * 1024;
export const MAX_COLORS = 12;
export const NEW_COLOR: PaletteColor = { name: '', hex: '#000000' };
export const DEFAULT_PLACEMENT: LogoPlacement = { position: 'bottom_right', size: 'small' };

export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** What it is, in a few words: "PNG, 800 x 600, 2.0 KB". */
export function factsOf({ category, colors, file_type, file_size, width, height }: Artifact): string {
  if (category === 'palette') return `${colors.length} ${colors.length === 1 ? 'color' : 'colors'}`;
  return [file_type.toUpperCase(), width && height && `${width} x ${height}`, fileSize(file_size)].filter(Boolean).join(', ');
}

const HEX = /^#[0-9A-F]{6}$/;

/** A code as the server wants it, also from "dc1c2e" or "#abc". What is no code stays as it is. */
export function normalHex(typed: string): string {
  const digits = typed.trim().replace(/^#/, '').toUpperCase();
  const hex = `#${digits.length === 3 ? digits.replace(/./g, '$&$&') : digits}`;
  return HEX.test(hex) ? hex : typed.trim();
}

/** What to correct in each color. Empty when it is right. */
export function paletteProblems(colors: PaletteColor[]): string[] {
  return colors.map(({ name, hex }) => {
    if (!name.trim()) return 'Give this color a name.';
    return HEX.test(normalHex(hex)) ? '' : 'Write a code like #DC1C2E.';
  });
}

export function fitsSearch({ name, description, tags }: Artifact, search: string): boolean {
  return [name, description, ...tags].some((text) => text.toLowerCase().includes(search.trim().toLowerCase()));
}
