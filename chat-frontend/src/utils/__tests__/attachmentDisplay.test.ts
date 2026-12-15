import { fileToDisplayAttachment } from '../attachmentDisplay';

describe('fileToDisplayAttachment', () => {
  it('classifies PDF by mime and extension', () => {
    const f = new File(['x'], 'doc.pdf', { type: 'application/pdf' });
    const a = fileToDisplayAttachment(f);
    expect(a.file_type).toBe('pdf');
    expect(a.original_name).toBe('doc.pdf');
    expect(a.mime_type).toBe('application/pdf');
    expect(a.file_url).toBe('');
  });

  it('classifies images', () => {
    const f = new File(['x'], 'pic.png', { type: 'image/png' });
    expect(fileToDisplayAttachment(f).file_type).toBe('image');
  });

  it('classifies audio as voice', () => {
    const f = new File(['x'], 'note.mp3', { type: 'audio/mpeg' });
    expect(fileToDisplayAttachment(f).file_type).toBe('voice');
  });

  it('classifies Excel by extension', () => {
    const f = new File(['x'], 'data.xlsx', { type: '' });
    expect(fileToDisplayAttachment(f).file_type).toBe('excel');
  });

  it('classifies PowerPoint by extension', () => {
    const f = new File(['x'], 'slides.pptx', { type: '' });
    expect(fileToDisplayAttachment(f).file_type).toBe('powerpoint');
  });

  it.each([['a.txt', 'text/plain'], ['a.md', ''], ['a.csv', 'application/vnd.ms-excel'], ['a.HTML', '']])('classifies %s as text', (name, type) => {
    expect(fileToDisplayAttachment(new File(['x'], name, { type })).file_type).toBe('text');
  });

  it('falls back to application/octet-stream for empty mime', () => {
    const f = new File(['x'], 'unknown.bin', { type: '' });
    expect(fileToDisplayAttachment(f).mime_type).toBe('application/octet-stream');
  });
});
