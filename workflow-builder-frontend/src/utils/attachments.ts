import type { Attachment } from '../types/execution';

/** For `accept` where the server reads no text files. */
export const ACCEPTED_DOCUMENTS = [
  'image/jpeg', 'image/png', 'image/gif', 'image/webp',
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  'application/vnd.ms-excel',
  'application/vnd.openxmlformats-officedocument.presentationml.presentation',
  'application/vnd.ms-powerpoint',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  'application/msword',
].join(',');

/** For `accept` everywhere else. Text only by name, like the server: 'text/plain' would also offer a .log. */
export const ACCEPTED_FILES = [
  ACCEPTED_DOCUMENTS,
  '.jpg', '.jpeg', '.png', '.gif', '.webp', '.pdf', '.xlsx', '.xls', '.pptx', '.ppt', '.docx', '.doc',
  '.txt', '.md', '.csv', '.html', '.htm',
].join(',');

export function fileTypeLabel({ file_type, mime_type: mime }: Attachment): string {
  if (file_type === 'text') return 'Text';
  if (mime.startsWith('image/')) return 'Image';
  if (mime.includes('pdf')) return 'PDF';
  if (mime.includes('spreadsheet') || mime.includes('excel')) return 'Excel';
  if (mime.includes('presentation') || mime.includes('powerpoint')) return 'PowerPoint';
  if (mime.includes('wordprocessingml') || mime === 'application/msword') return 'Word';
  return 'File';
}
