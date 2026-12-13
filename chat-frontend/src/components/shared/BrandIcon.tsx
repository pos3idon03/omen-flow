import type { IconType } from 'react-icons';
import { SiSlack, SiTelegram } from 'react-icons/si';

const ICONS: Record<string, IconType> = {
  slack: SiSlack,
  telegram: SiTelegram,
};

interface BrandIconProps {
  name?: string;
  size?: number;
  className?: string;
}

export default function BrandIcon({ name, size = 16, className }: BrandIconProps) {
  const Icon = name ? ICONS[name] : undefined;
  return Icon ? <Icon size={size} className={className} aria-hidden /> : null;
}
