import { useState, useRef, useEffect } from 'react';
import Modal from '../shared/Modal';
import Input from '../shared/Input';
import Select from '../shared/Select';
import Button from '../shared/Button';
import SaveError from '../shared/SaveError';
import { Loader2, Upload } from 'lucide-react';
import type { TemplateCategory } from '../../types/template';

interface TemplateUploadModalProps {
  open: boolean;
  onClose: () => void;
  onUpload: (
    file: File,
    name: string,
    category: string,
    description: string,
    tags: string[],
  ) => Promise<void>;
}

function formatFileSize(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export default function TemplateUploadModal({ open, onClose, onUpload }: TemplateUploadModalProps) {
  const [name, setName] = useState('');
  const [category, setCategory] = useState<TemplateCategory>('presentation');
  const [description, setDescription] = useState('');
  const [tags, setTags] = useState('');
  const [file, setFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [saveError, setSaveError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) {
      setName('');
      setCategory('presentation');
      setDescription('');
      setTags('');
      setFile(null);
      setUploading(false);
      setSaveError('');
    }
  }, [open]);

  const handleSubmit = async () => {
    if (!file || !name.trim()) return;
    setUploading(true);
    setSaveError('');
    try {
      const tagList = tags.split(',').map((t) => t.trim()).filter(Boolean);
      await onUpload(file, name.trim(), category, description.trim(), tagList);
      onClose();
    } catch (err) {
      setSaveError((err as Error).message);
    } finally {
      setUploading(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Upload Template">
      <div className="space-y-4">
        <Input
          label="Template Name"
          placeholder="e.g. Q4 Investor Deck"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Select
          label="Category"
          value={category}
          onChange={(e) => setCategory(e.target.value as TemplateCategory)}
          options={[
            { value: 'presentation', label: 'Presentation (pptx, ppt)' },
            { value: 'newsletter', label: 'Newsletter (pdf, docx, doc)' },
            { value: 'spreadsheet', label: 'Spreadsheet (xlsx, xls, csv)' },
            { value: 'report', label: 'Report (pdf, docx, doc)' },
            { value: 'other', label: 'Other (all types)' },
          ]}
        />
        <Input
          label="Description (optional)"
          placeholder="Brief description of the template"
          value={description}
          onChange={(e) => setDescription(e.target.value)}
        />
        <Input
          label="Tags (optional, comma-separated)"
          placeholder="quarterly, investor, internal"
          value={tags}
          onChange={(e) => setTags(e.target.value)}
        />
        <div>
          <label className="block text-xs font-medium text-spotify-silver mb-1">File</label>
          <input
            ref={fileInputRef}
            type="file"
            accept=".pptx,.ppt,.pdf,.docx,.doc,.xlsx,.xls,.csv"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="block w-full text-sm text-spotify-silver file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:text-xs file:font-medium file:bg-spotify-green/15 file:text-spotify-green hover:file:bg-spotify-green/25 file:cursor-pointer"
          />
          {file && (
            <p className="text-[10px] text-spotify-lightgray mt-1">
              {file.name} ({formatFileSize(file.size)})
            </p>
          )}
        </div>
        <SaveError text={saveError} />
      </div>

      <div className="flex justify-end gap-3 pt-4 border-t border-spotify-gray mt-4">
        <Button variant="secondary" onClick={onClose}>Cancel</Button>
        <Button
          onClick={handleSubmit}
          disabled={uploading || !file || !name.trim()}
        >
          {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
          {uploading ? 'Uploading...' : 'Upload'}
        </Button>
      </div>
    </Modal>
  );
}
