import { useMemo } from 'react';
import MultiSelectDropdown from './MultiSelectDropdown';
import type { UnifiedThreadRecord } from '../../api/history';

const TYPE_LABELS: Record<string, string> = {
  workflow: 'Workflow',
  agent: 'Agent',
  free_planning: 'Free Planning',
  deep_agent: 'Deep Agent',
};

const ALL_TYPES = Object.values(TYPE_LABELS);

export interface ThreadFilters {
  jobRoles: string[];
  types: string[];
  titles: string[];
  dateFrom: string;
  dateTo: string;
}

interface ThreadsFiltersProps {
  threads: UnifiedThreadRecord[];
  filters: ThreadFilters;
  onChange: (filters: ThreadFilters) => void;
}

export function getEmptyFilters(): ThreadFilters {
  return { jobRoles: [], types: [], titles: [], dateFrom: '', dateTo: '' };
}

export function applyFilters(threads: UnifiedThreadRecord[], filters: ThreadFilters): UnifiedThreadRecord[] {
  let result = threads;

  if (filters.jobRoles.length > 0) {
    result = result.filter((t) => {
      const role = t.job_role_name || '—';
      return filters.jobRoles.includes(role);
    });
  }

  if (filters.types.length > 0) {
    result = result.filter((t) => {
      const label = TYPE_LABELS[t.conversation_type] || t.conversation_type;
      return filters.types.includes(label);
    });
  }

  if (filters.titles.length > 0) {
    result = result.filter((t) => filters.titles.includes(t.entity_name || 'Not Defined'));
  }

  if (filters.dateFrom) {
    const from = new Date(filters.dateFrom);
    from.setHours(0, 0, 0, 0);
    result = result.filter((t) => new Date(t.created_at) >= from);
  }

  if (filters.dateTo) {
    const to = new Date(filters.dateTo);
    to.setHours(23, 59, 59, 999);
    result = result.filter((t) => new Date(t.created_at) <= to);
  }

  return result;
}

export default function ThreadsFilters({ threads, filters, onChange }: ThreadsFiltersProps) {
  const jobRoleOptions = useMemo(() => {
    const set = new Set<string>();
    threads.forEach((t) => set.add(t.job_role_name || '—'));
    return Array.from(set).sort();
  }, [threads]);

  const titleOptions = useMemo(() => {
    const set = new Set<string>();
    threads.forEach((t) => set.add(t.entity_name || 'Not Defined'));
    return Array.from(set).sort();
  }, [threads]);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <MultiSelectDropdown
        label="Job Role"
        options={jobRoleOptions}
        selected={filters.jobRoles}
        onChange={(jobRoles) => onChange({ ...filters, jobRoles })}
      />
      <MultiSelectDropdown
        label="Type"
        options={ALL_TYPES}
        selected={filters.types}
        onChange={(types) => onChange({ ...filters, types })}
      />
      <MultiSelectDropdown
        label="Title"
        options={titleOptions}
        selected={filters.titles}
        onChange={(titles) => onChange({ ...filters, titles })}
      />
      <div className="flex items-center gap-1.5 text-xs text-spotify-silver">
        <span>From</span>
        <input
          type="date"
          value={filters.dateFrom}
          onChange={(e) => onChange({ ...filters, dateFrom: e.target.value })}
          className="px-2 py-1.5 border border-spotify-gray rounded-lg bg-white text-xs text-spotify-silver
            focus:outline-none focus:ring-1 focus:ring-spotify-green"
        />
        <span>To</span>
        <input
          type="date"
          value={filters.dateTo}
          onChange={(e) => onChange({ ...filters, dateTo: e.target.value })}
          className="px-2 py-1.5 border border-spotify-gray rounded-lg bg-white text-xs text-spotify-silver
            focus:outline-none focus:ring-1 focus:ring-spotify-green"
        />
      </div>
    </div>
  );
}
