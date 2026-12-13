import { useCallback, useRef, useState } from 'react';
import {
  exportBundle,
  downloadBundleAsFile,
  importBundle,
  type ExportBundleRequest,
  type ExportBundleResponse,
  type ImportBundleResponse,
} from '../api/exchange';
import { useUIStore } from '../stores/uiStore';

export function useExchange() {
  const addToast = useUIStore((s) => s.addToast);

  const [exporting, setExporting] = useState(false);
  const [importing, setImporting] = useState(false);
  const [previewBundle, setPreviewBundle] = useState<ExportBundleResponse | null>(null);
  const [importError, setImportError] = useState('');
  const [importReport, setImportReport] = useState<ImportBundleResponse | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleExport = useCallback(
    async (req: ExportBundleRequest) => {
      if (!req.workflow_ids.length && !req.agent_ids.length) {
        addToast('Select at least one workflow or agent to export', 'error');
        return;
      }
      setExporting(true);
      try {
        const bundle = await exportBundle(req);
        downloadBundleAsFile(bundle);
        addToast('Export downloaded', 'success');
      } catch (err) {
        addToast((err as Error).message, 'error');
      } finally {
        setExporting(false);
      }
    },
    [addToast],
  );

  const openFilePicker = useCallback(() => {
    if (!fileInputRef.current) {
      const input = document.createElement('input');
      input.type = 'file';
      input.accept = '.json,application/json';
      input.style.display = 'none';
      document.body.appendChild(input);
      fileInputRef.current = input;
    }

    const input = fileInputRef.current;
    input.onchange = async () => {
      const file = input.files?.[0];
      input.value = '';
      if (!file) return;

      try {
        const text = await file.text();
        const parsed = JSON.parse(text) as ExportBundleResponse;
        if (!parsed.schema_version || (!parsed.workflows?.length && !parsed.agents?.length)) {
          addToast('Invalid bundle file: missing schema_version or empty content', 'error');
          return;
        }
        setImportError('');
        setPreviewBundle(parsed);
      } catch {
        addToast('Failed to parse JSON file', 'error');
      }
    };
    input.click();
  }, [addToast]);

  const confirmImport = useCallback(async () => {
    if (!previewBundle) return;

    setImporting(true);
    setImportError('');
    try {
      const jsonStr = JSON.stringify(previewBundle);
      const blob = new Blob([jsonStr], { type: 'application/json' });
      const file = new File([blob], 'import.json', { type: 'application/json' });
      const result = await importBundle(file);
      setImportReport(result);
      setPreviewBundle(null);
      addToast(
        `Imported ${result.workflows.length} workflows and ${result.agents.length} agents`,
        'success',
      );
    } catch (err) {
      setImportError((err as Error).message);
    } finally {
      setImporting(false);
    }
  }, [previewBundle, addToast]);

  const cancelPreview = useCallback(() => {
    setPreviewBundle(null);
  }, []);

  const closeReport = useCallback(() => {
    setImportReport(null);
  }, []);

  return {
    exporting,
    importing,
    previewBundle,
    importReport,
    importError,
    handleExport,
    openFilePicker,
    confirmImport,
    cancelPreview,
    closeReport,
  };
}
