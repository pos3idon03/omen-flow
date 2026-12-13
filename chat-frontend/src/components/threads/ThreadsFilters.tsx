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
      <div className="flex w-full md:w-auto min-w-0 items-center gap-1.5 text-xs text-spotify-silver">
        <span aria-hidden>From</span>
        <input
          type="date"
          aria-label="From"
          value={filters.dateFrom}
          onChange={(e) => onChange({ ...filters, dateFrom: e.target.value })}
          className="min-w-0 flex-1 md:flex-none px-2 py-1.5 border border-spotify-gray rounded-lg bg-white text-xs text-spotify-silver
            focus:outline-none focus:ring-1 focus:ring-spotify-green"
        />
        <span aria-hidden>To</span>
        <input
          type="date"
          aria-label="To"
          value={filters.dateTo}
          onChange={(e) => onChange({ ...filters, dateTo: e.target.value })}
          className="min-w-0 flex-1 md:flex-none px-2 py-1.5 border border-spotify-gray rounded-lg bg-white text-xs text-spotify-silver
            focus:outline-none focus:ring-1 focus:ring-spotify-green"
        />
      </div>
    </div>
  );
}
