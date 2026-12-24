import { create } from 'zustand';
import type { Artifact, PaletteRequest, UpdateArtifactRequest } from '../types/template';
import * as templatesApi from '../api/templates';

interface TemplateStore {
  templates: Artifact[];
  loading: boolean;
  error: string | null;

  fetchTemplates: (category?: string) => Promise<void>;
  uploadTemplate: (
    file: File,
    name: string,
    category: string,
    description?: string,
    tags?: string[],
  ) => Promise<Artifact>;
  createPalette: (req: PaletteRequest) => Promise<Artifact>;
  updateTemplate: (id: string, req: UpdateArtifactRequest) => Promise<Artifact>;
  deleteTemplate: (id: string) => Promise<void>;
}

export const useTemplateStore = create<TemplateStore>((set, get) => ({
  templates: [],
  loading: false,
  error: null,

  fetchTemplates: async (category?: string) => {
    set({ loading: true, error: null });
    try {
      const templates = await templatesApi.listTemplates(category);
      set({ templates, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  uploadTemplate: async (file, name, category, description, tags) => {
    const result = await templatesApi.uploadTemplate(file, name, category, description, tags);
    set({ templates: [result, ...get().templates] });
    return result;
  },

  createPalette: async (req) => {
    const result = await templatesApi.createPalette(req);
    set({ templates: [result, ...get().templates] });
    return result;
  },

  updateTemplate: async (id, req) => {
    const result = await templatesApi.updateTemplate(id, req);
    set({
      templates: get().templates.map((t) => (t.id === id ? result : t)),
    });
    return result;
  },

  deleteTemplate: async (id) => {
    await templatesApi.deleteTemplate(id);
    set({ templates: get().templates.filter((t) => t.id !== id) });
  },
}));
