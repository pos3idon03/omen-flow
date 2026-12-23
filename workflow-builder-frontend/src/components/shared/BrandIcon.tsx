import { LineChart, type LucideIcon } from 'lucide-react';
import type { IconType } from 'react-icons';
import { SiGoogle, SiGooglemaps, SiOpenai, SiAnthropic, SiMistralai, SiOllama } from 'react-icons/si';
import { FaFilePdf, FaMicrosoft } from 'react-icons/fa6';

const TOOL_ICONS: Record<string, IconType | LucideIcon> = {
  google_maps_toolkit: SiGooglemaps,
  excel_toolkit: FaMicrosoft,
  word_toolkit: FaMicrosoft,
  powerpoint_toolkit: FaMicrosoft,
  pdf_toolkit: FaFilePdf,
  yahoo_finance_toolkit: LineChart,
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
