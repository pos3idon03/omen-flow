import { useEffect, useState } from 'react';
import { useSettingsStore } from '../stores/settingsStore';
import { useLLMStore } from '../stores/llmStore';
import { useUIStore } from '../stores/uiStore';
import { useCanBuild } from '../hooks/useRole';
import { useSettingsForm } from '../hooks/useSettingsForm';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Select from '../components/shared/Select';
import Input from '../components/shared/Input';
import NeedsBuilderRole from '../components/shared/NeedsBuilderRole';
import ArtifactsSection from '../components/artifacts/ArtifactsSection';
import ThemeToggle from '../components/shared/ThemeToggle';
import AccountSecurity from '../components/settings/AccountSecurity';
import SoulSection from '../components/settings/SoulSection';
import { Loader2, Save, Zap } from 'lucide-react';
import * as llmApi from '../api/llm';
import { isChatType } from '../types/llm';
import type { SystemSettingsResponse } from '../types/settings';

const NONE_VALUE = '__none__';
const THRESHOLD = 'decision_confidence_threshold';
const MODEL_KEYS = [
  'primary_llm_config_id', 'secondary_llm_config_id', 'tertiary_llm_config_id',
  'primary_embedding_config_id', 'secondary_embedding_config_id',
  'primary_ocr_llm_config_id', 'secondary_ocr_llm_config_id',
  'primary_decision_config_id', 'secondary_decision_config_id',
] as const;
type ModelKey = (typeof MODEL_KEYS)[number];

const modelsOf = (settings: SystemSettingsResponse | null) => ({
  ...(Object.fromEntries(MODEL_KEYS.map((key) => [key, settings?.[key] || NONE_VALUE])) as Record<ModelKey, string>),
  [THRESHOLD]: String(settings?.[THRESHOLD] ?? 0.6),
});

export default function SettingsPage() {
  const settings = useSettingsStore((s) => s.settings);
  const loadError = useSettingsStore((s) => s.error);
  const fetchSettings = useSettingsStore((s) => s.fetchSettings);
  const updateSettings = useSettingsStore((s) => s.updateSettings);

  const llmConfigs = useLLMStore((s) => s.configs);
  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);

  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const { form, change, changed } = useSettingsForm(modelsOf);
  const [savingLlm, setSavingLlm] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);

  useEffect(() => {
    fetchSettings();
    fetchConfigs();
  }, [fetchSettings, fetchConfigs]);

  const llmOptions = [
    { value: NONE_VALUE, label: '— Not configured —' },
    ...llmConfigs
      .filter((c) => isChatType(c.type))
      .map((c) => ({
        value: c.id,
        label: (() => {
          const base = `${c.vendor_name}/${c.name} (${c.type})`;
          const n = c.notes?.trim();
          if (!n) return base;
          const snip = n.length > 40 ? `${n.slice(0, 40)}…` : n;
          return `${base} — ${snip}`;
        })(),
      })),
  ];

  const embeddingOptions = [
    { value: NONE_VALUE, label: '— Not configured —' },
    ...llmConfigs
      .filter((c) => c.type === 'embedding')
      .map((c) => ({
        value: c.id,
        label: (() => {
          const base = `${c.vendor_name}/${c.name}`;
          const n = c.notes?.trim();
          if (!n) return base;
          const snip = n.length > 40 ? `${n.slice(0, 40)}…` : n;
          return `${base} — ${snip}`;
        })(),
      })),
  ];

  const ocrOptions = [
    { value: NONE_VALUE, label: '— Not configured —' },
    ...llmConfigs
      .filter((c) => c.type === 'ocr')
      .map((c) => ({
        value: c.id,
        label: (() => {
          const base = `${c.vendor_name}/${c.name}`;
          const n = c.notes?.trim();
          if (!n) return base;
          const snip = n.length > 40 ? `${n.slice(0, 40)}…` : n;
          return `${base} — ${snip}`;
        })(),
      })),
  ];

  // Jev and other System One models, or any chat model that answers in their place.
  const decisionOptions = [
    { value: NONE_VALUE, label: '— Not configured —' },
    ...llmConfigs
      .filter((c) => c.type === 'decision' || isChatType(c.type))
      .map((c) => ({ value: c.id, label: `${c.vendor_name}/${c.name} (${c.type})` })),
  ];

  const handleSaveLlm = async () => {
    setSavingLlm(true);
    try {
      const { [THRESHOLD]: threshold, ...models } = changed;
      const saved = await updateSettings({
        ...Object.fromEntries(Object.entries(models).map(([key, id]) => [key, id === NONE_VALUE ? null : id])),
        ...(threshold?.trim() && { [THRESHOLD]: Number(threshold) }),
      });
      if (threshold?.trim() === '') change({ [THRESHOLD]: modelsOf(saved)[THRESHOLD] });
      addToast('LLM preferences saved', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSavingLlm(false);
    }
  };

  const handleTest = async (configId: string) => {
    if (configId === NONE_VALUE) return;
    setTestingId(configId);
    try {
      const result = await llmApi.testLLMConnection(configId);
      addToast(
        `${result.status}: ${result.message} (${result.latency_ms}ms)`,
        result.status === 'ok' ? 'success' : 'error',
      );
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setTestingId(null);
    }
  };

  const renderModelRow = (
    label: string,
    key: ModelKey,
    options: { value: string; label: string }[],
  ) => {
    const value = form[key];
    return (
      <div className="flex items-end gap-3">
        <div className="flex-1">
          <Select
            label={label}
            value={value}
            onChange={(e) => change({ [key]: e.target.value })}
            options={options}
            disabled={!canBuild}
          />
        </div>
        {canBuild && (
          <Button
            size="sm"
            variant="ghost"
            disabled={value === NONE_VALUE || testingId === value}
            onClick={() => handleTest(value)}
          >
            {testingId === value ? (
              <Loader2 size={14} className="animate-spin" />
            ) : (
              <Zap size={14} />
            )}
            Test
          </Button>
        )}
      </div>
    );
  };

  if (!settings && !loadError) {
    return (
      <>
        <TopBar title="Settings" />
        <div className="flex items-center justify-center h-64">
          <Loader2 className="animate-spin text-accent-ink" size={32} />
        </div>
      </>
    );
  }

  return (
    <>
      <TopBar title="Settings" />

      <div className="flex-1 overflow-y-auto p-4 md:p-6 space-y-8">
        {/* ── Section 0: Account Security ── */}
        <AccountSecurity />

        <section className="bg-surface rounded-lg border border-line p-6">
          <h2 className="text-lg font-semibold text-ink mb-1">Appearance</h2>
          <p className="text-sm text-ink-muted mb-4">
            Choose a light or a dark page. System follows the setting of your device.
          </p>
          <ThemeToggle />
        </section>

        {/* Empty fields would look like the saved ones. */}
        {!settings && (
          <section className="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface p-6">
            <p role="alert" className="min-w-0 break-words text-sm text-danger">The settings could not be loaded: {loadError}</p>
            <Button size="sm" variant="secondary" onClick={() => void fetchSettings()}>Try again</Button>
          </section>
        )}

        {/* ── Section 1: System LLM Configuration ── */}
        {settings && (
          <section className="bg-surface rounded-lg border border-line p-6">
            <h2 className="text-lg font-semibold text-ink mb-1">
              System LLM Configuration
            </h2>
            <p className="text-sm text-ink-muted mb-6">
              Select the LLM models used by system services (Workflow Planner,
              Routing Orchestrator, etc.). The system will try Primary first, then
              Secondary, then Tertiary as fallbacks.
            </p>

            <div className="space-y-5 max-w-xl">
              {renderModelRow('Primary LLM', 'primary_llm_config_id', llmOptions)}
              {renderModelRow('Secondary LLM', 'secondary_llm_config_id', llmOptions)}
              {renderModelRow('Tertiary LLM', 'tertiary_llm_config_id', llmOptions)}
            </div>

            <div className="mt-8 mb-2">
              <h3 className="text-base font-semibold text-ink mb-1">
                System Embedding Configuration
              </h3>
              <p className="text-sm text-ink-muted mb-4">
                Select the embedding models used as fallback when a RAG store does
                not specify its own embedding model. Primary is tried first, then
                Secondary.
              </p>
              <div className="space-y-5 max-w-xl">
                {renderModelRow('Primary Embedding Model', 'primary_embedding_config_id', embeddingOptions)}
                {renderModelRow('Secondary Embedding Model', 'secondary_embedding_config_id', embeddingOptions)}
              </div>
            </div>

            <div className="mt-8 mb-2">
              <h3 className="text-base font-semibold text-ink mb-1">
                System OCR LLM Configuration
              </h3>
              <p className="text-sm text-ink-muted mb-4">
                Select the OCR models used for document text extraction (PDF, images).
                When an agent&apos;s own LLM is not configured for OCR, the system
                falls back to Primary, then Secondary.
              </p>
              <div className="space-y-5 max-w-xl">
                {renderModelRow('Primary OCR LLM', 'primary_ocr_llm_config_id', ocrOptions)}
                {renderModelRow('Secondary OCR LLM', 'secondary_ocr_llm_config_id', ocrOptions)}
              </div>
            </div>

            <div className="mt-8 mb-2">
              <h3 className="text-base font-semibold text-ink mb-1">
                Decision Models
              </h3>
              <p className="text-sm text-ink-muted mb-4">
                Select the models that answer typed decisions, such as which step a Decision by decision model takes. Use a config
                of vendor typesafe for Jev (at TypeSafe, or any host of its API through the base URL), or any chat model,
                for example one at OpenRouter or Azure, which answers in its place. Primary is tried first, then Secondary.
              </p>
              <div className="space-y-5 max-w-xl">
                {renderModelRow('Primary Decision Model', 'primary_decision_config_id', decisionOptions)}
                {renderModelRow('Secondary Decision Model', 'secondary_decision_config_id', decisionOptions)}
                <Input
                  label="Confidence threshold"
                  type="number"
                  min={0}
                  max={1}
                  step={0.05}
                  value={form[THRESHOLD]}
                  onChange={(e) => change({ [THRESHOLD]: e.target.value })}
                  disabled={!canBuild}
                  tooltip="How sure a decision must be, from 0 to 1, before a Decision step acts on it. The step can ask for more."
                />
              </div>
            </div>

            <div className="flex justify-end mt-6">
              {canBuild ? (
                <Button onClick={handleSaveLlm} disabled={savingLlm}>
                  {savingLlm ? (
                    <Loader2 size={16} className="animate-spin" />
                  ) : (
                    <Save size={16} />
                  )}
                  {savingLlm ? 'Saving...' : 'Save LLM Preferences'}
                </Button>
              ) : (
                <NeedsBuilderRole />
              )}
            </div>
          </section>

        )}

        {settings && <SoulSection />}

        <ArtifactsSection />
      </div>
    </>
  );
}
