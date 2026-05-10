import { ChevronUp, ChevronDown, ChevronsUpDown } from 'lucide-react';
import type { SortDirection } from '../../hooks/useTableSort';

interface SortableHeaderProps {
  label: string;
  sortKey: string;
  activeSortKey: string;
  direction: SortDirection;
  onSort: (key: string) => void;
}

export default function SortableHeader({
  label,
  sortKey,
  activeSortKey,
  direction,
  onSort,
}: SortableHeaderProps) {
  const isActive = sortKey === activeSortKey;

  return (
    <th
      className="py-3 px-4 cursor-pointer select-none group hover:text-spotify-white transition-colors"
      onClick={() => onSort(sortKey)}
    >
      <span className="inline-flex items-center gap-1">
        {label}
        {isActive ? (
          direction === 'asc' ? (
            <ChevronUp size={14} className="text-spotify-green" />
          ) : (
            <ChevronDown size={14} className="text-spotify-green" />
          )
        ) : (
          <ChevronsUpDown
            size={14}
            className="opacity-0 group-hover:opacity-50 transition-opacity"
          />
        )}
      </span>
    </th>
  );
}
