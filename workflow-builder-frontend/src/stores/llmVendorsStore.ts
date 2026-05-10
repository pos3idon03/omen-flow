import { create } from 'zustand';
import * as llmVendorsApi from '../api/llmVendors';
import type { LLMVendorResponse } from '../types/llmVendors';

interface LLMVendorsStore {
  vendors: LLMVendorResponse[];
  loading: boolean;
  error: string | null;
  fetchVendors: () => Promise<void>;
  createVendor: (req: Parameters<typeof llmVendorsApi.createLLMVendor>[0]) => Promise<LLMVendorResponse>;
  updateVendor: (id: string, req: Parameters<typeof llmVendorsApi.updateLLMVendor>[1]) => Promise<LLMVendorResponse>;
  deleteVendor: (id: string) => Promise<void>;
}

export const useLLMVendorsStore = create<LLMVendorsStore>((set, get) => ({
  vendors: [],
  loading: false,
  error: null,

  fetchVendors: async () => {
    set({ loading: true, error: null });
    try {
      const vendors = await llmVendorsApi.listLLMVendors();
      set({ vendors, loading: false });
    } catch (err) {
      set({ error: (err as Error).message, loading: false });
    }
  },

  createVendor: async (req) => {
    const vendor = await llmVendorsApi.createLLMVendor(req);
    set({ vendors: [...get().vendors, vendor].sort(sortVendors) });
    return vendor;
  },

  updateVendor: async (id, req) => {
    const updatedVendor = await llmVendorsApi.updateLLMVendor(id, req);
    set({
      vendors: get().vendors.map((vendor) => (
        vendor.id === id ? updatedVendor : vendor
      )).sort(sortVendors),
    });
    return updatedVendor;
  },

  deleteVendor: async (id) => {
    await llmVendorsApi.deleteLLMVendor(id);
    set({ vendors: get().vendors.filter((vendor) => vendor.id !== id) });
  },
}));

function sortVendors(a: LLMVendorResponse, b: LLMVendorResponse): number {
  const vendorCompare = a.vendor_name.localeCompare(b.vendor_name);
  if (vendorCompare !== 0) {
    return vendorCompare;
  }
  return a.model_name.localeCompare(b.model_name);
}
