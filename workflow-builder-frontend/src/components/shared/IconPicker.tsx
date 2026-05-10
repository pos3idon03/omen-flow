import { useState, useMemo, useRef, useEffect } from 'react';
import type { LucideIcon } from 'lucide-react';
import {
  Briefcase,
  Code,
  PenTool,
  BarChart3,
  Headphones,
  Shield,
  Calculator,
  Megaphone,
  Users,
  Wrench,
  Heart,
  GraduationCap,
  Scale,
  Palette,
  Camera,
  Microscope,
  Truck,
  Building2,
  Monitor,
  Stethoscope,
  BookOpen,
  Hammer,
  Lightbulb,
  Landmark,
  Brain,
  Target,
  Rocket,
  Globe,
  Mail,
  Database,
  Network,
  Server,
  LineChart,
  Handshake,
  BadgeDollarSign,
  Gavel,
  FileText,
  Cog,
  FlaskConical,
  Newspaper,
  Search,
} from 'lucide-react';

export interface IconEntry {
  name: string;
  component: LucideIcon;
  label: string;
  category: string;
}

export const ICON_COLORS: { name: string; bg: string; label: string }[] = [
  { name: 'bg-slate-500', bg: 'bg-slate-500', label: 'Slate' },
  { name: 'bg-blue-500', bg: 'bg-blue-500', label: 'Blue' },
  { name: 'bg-indigo-500', bg: 'bg-indigo-500', label: 'Indigo' },
  { name: 'bg-violet-500', bg: 'bg-violet-500', label: 'Violet' },
  { name: 'bg-purple-500', bg: 'bg-purple-500', label: 'Purple' },
  { name: 'bg-pink-500', bg: 'bg-pink-500', label: 'Pink' },
  { name: 'bg-red-500', bg: 'bg-red-500', label: 'Red' },
  { name: 'bg-orange-500', bg: 'bg-orange-500', label: 'Orange' },
  { name: 'bg-amber-500', bg: 'bg-amber-500', label: 'Amber' },
  { name: 'bg-yellow-500', bg: 'bg-yellow-500', label: 'Yellow' },
  { name: 'bg-lime-500', bg: 'bg-lime-500', label: 'Lime' },
  { name: 'bg-emerald-500', bg: 'bg-emerald-500', label: 'Emerald' },
  { name: 'bg-teal-500', bg: 'bg-teal-500', label: 'Teal' },
  { name: 'bg-cyan-500', bg: 'bg-cyan-500', label: 'Cyan' },
  { name: 'bg-sky-500', bg: 'bg-sky-500', label: 'Sky' },
  { name: 'bg-gray-700', bg: 'bg-gray-700', label: 'Charcoal' },
];

export const JOB_ICONS: IconEntry[] = [
  { name: 'Briefcase', component: Briefcase, label: 'Briefcase', category: 'General' },
  { name: 'Users', component: Users, label: 'Team / HR', category: 'General' },
  { name: 'Building2', component: Building2, label: 'Office', category: 'General' },
  { name: 'Handshake', component: Handshake, label: 'Partnership', category: 'General' },
  { name: 'Target', component: Target, label: 'Strategy', category: 'General' },
  { name: 'Rocket', component: Rocket, label: 'Startup', category: 'General' },
  { name: 'Lightbulb', component: Lightbulb, label: 'Innovation', category: 'General' },

  { name: 'Code', component: Code, label: 'Developer', category: 'Technology' },
  { name: 'Monitor', component: Monitor, label: 'IT / Desktop', category: 'Technology' },
  { name: 'Database', component: Database, label: 'Data', category: 'Technology' },
  { name: 'Server', component: Server, label: 'Infrastructure', category: 'Technology' },
  { name: 'Network', component: Network, label: 'Networking', category: 'Technology' },
  { name: 'Brain', component: Brain, label: 'AI / ML', category: 'Technology' },
  { name: 'Cog', component: Cog, label: 'Engineering', category: 'Technology' },
  { name: 'Shield', component: Shield, label: 'Security', category: 'Technology' },

  { name: 'BarChart3', component: BarChart3, label: 'Analytics', category: 'Business' },
  { name: 'LineChart', component: LineChart, label: 'Finance', category: 'Business' },
  { name: 'Calculator', component: Calculator, label: 'Accounting', category: 'Business' },
  { name: 'BadgeDollarSign', component: BadgeDollarSign, label: 'Sales', category: 'Business' },
  { name: 'Megaphone', component: Megaphone, label: 'Marketing', category: 'Business' },
  { name: 'Globe', component: Globe, label: 'Global / Int\'l', category: 'Business' },
  { name: 'Mail', component: Mail, label: 'Communications', category: 'Business' },

  { name: 'PenTool', component: PenTool, label: 'Design', category: 'Creative' },
  { name: 'Palette', component: Palette, label: 'Art / Creative', category: 'Creative' },
  { name: 'Camera', component: Camera, label: 'Photography', category: 'Creative' },
  { name: 'Newspaper', component: Newspaper, label: 'Content', category: 'Creative' },

  { name: 'GraduationCap', component: GraduationCap, label: 'Education', category: 'Professional' },
  { name: 'Scale', component: Scale, label: 'Legal', category: 'Professional' },
  { name: 'Gavel', component: Gavel, label: 'Compliance', category: 'Professional' },
  { name: 'Stethoscope', component: Stethoscope, label: 'Healthcare', category: 'Professional' },
  { name: 'Microscope', component: Microscope, label: 'Research', category: 'Professional' },
  { name: 'FlaskConical', component: FlaskConical, label: 'Science', category: 'Professional' },
  { name: 'BookOpen', component: BookOpen, label: 'Documentation', category: 'Professional' },
  { name: 'FileText', component: FileText, label: 'Administration', category: 'Professional' },
  { name: 'Landmark', component: Landmark, label: 'Government', category: 'Professional' },

  { name: 'Wrench', component: Wrench, label: 'Maintenance', category: 'Operations' },
  { name: 'Hammer', component: Hammer, label: 'Construction', category: 'Operations' },
  { name: 'Truck', component: Truck, label: 'Logistics', category: 'Operations' },
  { name: 'Headphones', component: Headphones, label: 'Support', category: 'Operations' },
  { name: 'Heart', component: Heart, label: 'Wellbeing', category: 'Operations' },
];

const ICON_MAP = new Map(JOB_ICONS.map((entry) => [entry.name, entry]));
const CATEGORIES = [...new Set(JOB_ICONS.map((e) => e.category))];

export function getJobIcon(name: string): LucideIcon {
  return ICON_MAP.get(name)?.component ?? Briefcase;
}

interface IconPickerProps {
  value: string;
  color: string;
  onChange: (iconName: string, iconColor: string) => void;
  label?: string;
}

export default function IconPicker({ value, color, onChange, label }: IconPickerProps) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState('');
  const ref = useRef<HTMLDivElement>(null);

  const SelectedIcon = getJobIcon(value);

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (ref.current && !ref.current.contains(e.target as Node)) {
        setOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  const filtered = useMemo(() => {
    const q = search.toLowerCase().trim();
    if (!q) return JOB_ICONS;
    return JOB_ICONS.filter(
      (e) =>
        e.label.toLowerCase().includes(q) ||
        e.name.toLowerCase().includes(q) ||
        e.category.toLowerCase().includes(q),
    );
  }, [search]);

  const grouped = useMemo(() => {
    const map = new Map<string, IconEntry[]>();
    for (const cat of CATEGORIES) {
      const items = filtered.filter((e) => e.category === cat);
      if (items.length > 0) map.set(cat, items);
    }
    return map;
  }, [filtered]);

  return (
    <div ref={ref} className="relative">
      {label && (
        <label className="block text-sm font-medium text-spotify-silver mb-1.5">
          {label}
        </label>
      )}
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        className="flex items-center gap-3 w-full px-3 py-2 rounded-md bg-spotify-darkgray
          border border-spotify-gray text-spotify-white text-sm
          hover:border-spotify-green/50 transition-colors"
      >
        <div className={`w-9 h-9 rounded-full ${color} flex items-center justify-center shrink-0`}>
          <SelectedIcon size={18} className="text-white" />
        </div>
        <span className="flex-1 text-left">
          {ICON_MAP.get(value)?.label ?? value}
        </span>
        <Search size={14} className="text-spotify-lightgray" />
      </button>

      {open && (
        <div className="absolute z-50 mt-1 w-full max-h-[28rem] overflow-y-auto rounded-lg
          bg-spotify-darkgray border border-spotify-gray shadow-xl">
          {/* Search */}
          <div className="sticky top-0 bg-spotify-darkgray p-2 border-b border-spotify-gray z-10">
            <input
              type="text"
              placeholder="Search icons..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              className="w-full px-3 py-1.5 rounded-md bg-spotify-black border border-spotify-gray
                text-spotify-white text-sm placeholder:text-spotify-lightgray
                focus:outline-none focus:border-spotify-green/50"
              autoFocus
            />
          </div>

          {/* Color palette */}
          <div className="px-3 pt-3 pb-2 border-b border-spotify-gray">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-spotify-lightgray mb-2">
              Color
            </p>
            <div className="flex flex-wrap gap-1.5">
              {ICON_COLORS.map((c) => (
                <button
                  key={c.name}
                  type="button"
                  title={c.label}
                  onClick={() => onChange(value, c.name)}
                  className={`w-7 h-7 rounded-full ${c.bg} transition-all duration-150 ${
                    color === c.name
                      ? 'ring-2 ring-offset-1 ring-offset-spotify-darkgray ring-white scale-110'
                      : 'hover:scale-110 opacity-80 hover:opacity-100'
                  }`}
                />
              ))}
            </div>
          </div>

          {/* Icon grid */}
          <div className="p-2">
            {[...grouped.entries()].map(([category, icons]) => (
              <div key={category} className="mb-3 last:mb-0">
                <p className="text-[10px] font-semibold uppercase tracking-wider text-spotify-lightgray px-1 mb-1.5">
                  {category}
                </p>
                <div className="grid grid-cols-5 gap-1">
                  {icons.map((entry) => {
                    const Icon = entry.component;
                    const isSelected = value === entry.name;
                    return (
                      <button
                        key={entry.name}
                        type="button"
                        title={entry.label}
                        onClick={() => {
                          onChange(entry.name, color);
                          setOpen(false);
                          setSearch('');
                        }}
                        className={`flex flex-col items-center gap-1 p-2 rounded-lg transition-all duration-150 ${
                          isSelected
                            ? 'ring-2 ring-spotify-green bg-spotify-lavender scale-105'
                            : 'hover:bg-spotify-gray/50 border border-transparent hover:scale-105'
                        }`}
                      >
                        <div
                          className={`w-8 h-8 rounded-full ${color} flex items-center justify-center`}
                        >
                          <Icon size={16} className="text-white" />
                        </div>
                        <span className={`text-[9px] leading-tight truncate w-full text-center ${
                          isSelected ? 'text-spotify-green font-medium' : 'text-spotify-silver'
                        }`}>
                          {entry.label}
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}

            {filtered.length === 0 && (
              <p className="text-sm text-spotify-lightgray text-center py-4">
                No icons match your search
              </p>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
