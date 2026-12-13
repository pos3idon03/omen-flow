import type { IconType } from 'react-icons';
import { SiGoogle, SiPython, SiOpenai, SiAnthropic, SiMistralai, SiOllama } from 'react-icons/si';
import { FaFilePdf, FaMicrosoft } from 'react-icons/fa6';

const TOOL_ICONS: Record<string, IconType> = {
  google_search: SiGoogle,
  google_maps: SiGoogle,
  excel_toolkit: FaMicrosoft,
  word_toolkit: FaMicrosoft,
  powerpoint_toolkit: FaMicrosoft,
  pdf_toolkit: FaFilePdf,
  code_execution: SiPython,
};

const VENDOR_ICONS: Record<string, IconType> = {
  openai: SiOpenai,
  anthropic: SiAnthropic,
  google: SiGoogle,
  vertex_ai: SiGoogle,
  mistral: SiMistralai,
  ollama: SiOllama,
};

interface BrandIconProps {
  name?: string;
  vendor?: string;
  size?: number;
  className?: string;
}

export default function BrandIcon({ name, vendor, size = 16, className }: BrandIconProps) {
  const Icon =
    (name ? TOOL_ICONS[name.toLowerCase()] : undefined) ??
    (vendor ? VENDOR_ICONS[vendor.toLowerCase()] : undefined);

  if (!Icon) return null;

  return <Icon size={size} className={className} />;
}
