export interface VersionSummary {
  sha: string;
  short_sha: string;
  message: string;
  author: string | null;
  timestamp: string;
}

export interface VersionDetail extends VersionSummary {
  snapshot: Record<string, unknown>;
}

export interface VersionListResponse {
  versions: VersionSummary[];
  total: number;
}

export interface DiffResponse {
  diff: string;
  from_sha: string;
  to_sha: string;
}
