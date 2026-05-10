import type { Attachment } from '../types/execution';

export function fileToDisplayAttachment(file: File): Attachment {
  const mime = file.type;
  const name = file.name.toLowerCase();
  let fileType: Attachment['file_type'] = 'pdf';
  if (mime.startsWith('image/')) fileType = 'image';
  else if (mime.startsWith('audio/')) fileType = 'voice';
  else if (name.endsWith('.xlsx') || name.endsWith('.xls')) fileType = 'excel';
  else if (name.endsWith('.pptx') || name.endsWith('.ppt')) fileType = 'powerpoint';
  else if (mime === 'application/pdf' || name.endsWith('.pdf')) fileType = 'pdf';

  return {
    file_url: '',
    mime_type: mime || 'application/octet-stream',
    original_name: file.name,
    file_type: fileType,
  };
}
