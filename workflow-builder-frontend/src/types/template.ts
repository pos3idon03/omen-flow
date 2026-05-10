export type TemplateCategory = 'presentation' | 'newsletter' | 'spreadsheet' | 'report' | 'other';

export interface DocumentTemplate {
  id: string;
  name: string;
  category: TemplateCategory;
  file_type: string;
  file_size: number;
  storage_path: string;
  signed_url: string;
  description: string;
  tags: string[];
  is_default: boolean;
  created_at: string;
  updated_at: string;
}

export interface UpdateTemplateRequest {
  name?: string;
  category?: TemplateCategory;
  description?: string;
  tags?: string[];
  is_default?: boolean;
}
