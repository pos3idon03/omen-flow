import type { Attachment } from '../types/execution';

export function classifyFile(file: File): Attachment['file_type'] | 'unknown' {
  const mime = file.type;
  if (mime.startsWith('image/')) return 'image';
  if (mime.startsWith('audio/')) return 'voice';
  const name = file.name.toLowerCase();
  if (name.endsWith('.xlsx') || name.endsWith('.xls')) return 'excel';
  if (name.endsWith('.pptx') || name.endsWith('.ppt')) return 'powerpoint';
  if (mime === 'application/pdf' || name.endsWith('.pdf')) return 'pdf';
  // Only by name, like the server.
  if (/\.(txt|md|csv|html?)$/.test(name)) return 'text';
  return 'unknown';
}

export function fileToDisplayAttachment(file: File): Attachment {
  const kind = classifyFile(file);
  return {
    file_url: '',
    mime_type: file.type || 'application/octet-stream',
    original_name: file.name,
    file_type: kind === 'unknown' ? 'pdf' : kind,
  };
}
