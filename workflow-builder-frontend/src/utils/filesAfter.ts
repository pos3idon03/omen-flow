interface ReadFile {
  /** The place of the file in the message. None from an older server. */
  index?: number;
  filename?: string;
}

/** The files that are being read after an event about `file`. Any event but those of files means that none is. */
export function filesAfter<T extends ReadFile>(open: T[], type: string, file: T): T[] {
  const isSame = (other: T) => (other.index ?? other.filename) === (file.index ?? file.filename);
  if (type === 'doc_done') return open.filter((other) => !isSame(other));
  if (type !== 'doc_progress' || !file.filename) return [];
  return open.some(isSame) ? open.map((other) => (isSame(other) ? file : other)) : [...open, file];
}
