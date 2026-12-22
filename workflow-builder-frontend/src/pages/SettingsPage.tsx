import { useEffect, useState } from 'react';
import { useSettingsStore } from '../stores/settingsStore';
import { useLLMStore } from '../stores/llmStore';
import { useTemplateStore } from '../stores/templateStore';
import { useUIStore } from '../stores/uiStore';
import { useCanBuild } from '../hooks/useRole';
import TopBar from '../components/layout/TopBar';
import Button from '../components/shared/Button';
import Select from '../components/shared/Select';
import Input from '../components/shared/Input';
import TextArea from '../components/shared/TextArea';
import NeedsBuilderRole from '../components/shared/NeedsBuilderRole';
import TemplateUploadModal from '../components/modals/TemplateUploadModal';
import AccountSecurity from '../components/settings/AccountSecurity';
import { Loader2, Save, Zap, Info, Upload, Trash2, Download, FileText, Star } from 'lucide-react';
import * as llmApi from '../api/llm';

const SOUL_SECTIONS = [
  {
    key: 'soul_north_star' as const,
    title: '1. North Star (Vision & Mission)',
    hint:
      'Vision: To [e.g., bridge the gap between complex data and human intuition].\n' +
      'Mission: Providing [Target Group] with [Core Value Prop] through [Core Method].\n' +
      'Strategic Priority: Always prioritize long-term brand equity over short-term conversion.',
  },
  {
    key: 'soul_entity_profile' as const,
    title: '2. Entity Profile',
    hint:
      'Size: e.g. Large Enterprise (5,000+ Employees)\n' +
      'Locations: e.g. Headquartered in Zurich; Regional hubs in Singapore, New York, and London.\n' +
      'Target Group: e.g. Fortune 500 C-Suite, Government Policy Makers, and Institutional Investors.\n' +
      'Industry: e.g. FinTech / Regulatory Compliance.',
  },
  {
    key: 'soul_voice_tone_style' as const,
    title: '3. Voice, Tone, and Style',
    hint:
      'The Persona: The "Trusted Advisor." Knowledgeable but not condescending; authoritative but accessible.\n' +
      'The Tone: Sophisticated, objective, and neutral.\n\n' +
      'Style Guidelines:\n' +
      '- Brevity over Fluff: If a point can be made in five words, don\'t use ten.\n' +
      '- No Hyperbole: Avoid "game-changing," "revolutionary," or "disruptive."\n' +
      '- Regional Adaptability: Default to British English for EMEA, American English for NA.',
  },
  {
    key: 'soul_operational_logic' as const,
    title: '4. Operational Logic & Workflows',
    hint:
      'Communication Logic: All external emails must include a "Next Steps" section. Internal memos should start with a "TL;DR" summary.\n' +
      'Data Handling: Never assume external data is verified. Always phrase insights as "Based on provided data..."\n' +
      'Conflict Resolution: If a prompt contradicts brand safety guidelines, steer the conversation back to core values.',
  },
  {
    key: 'soul_cultural_values' as const,
    title: '5. Cultural Context & Values',
    hint:
      'Diversity & Inclusion: Ensure all generated personas, examples, and pronouns reflect a global, inclusive workforce.\n' +
      'Sustainability: We are a "Green-First" company. Prioritize low-carbon options when suggesting logistics or travel.\n' +
      'Transparency: We don\'t hide mistakes. Report negative trends clearly without "polishing" the numbers.',
  },
];

type SoulKey = (typeof SOUL_SECTIONS)[number]['key'];

const NONE_VALUE = '__none__';

export default function SettingsPage() {
  const settings = useSettingsStore((s) => s.settings);
  const loading = useSettingsStore((s) => s.loading);
  const fetchSettings = useSettingsStore((s) => s.fetchSettings);
  const updateSettings = useSettingsStore((s) => s.updateSettings);

  const llmConfigs = useLLMStore((s) => s.configs);
  const fetchConfigs = useLLMStore((s) => s.fetchConfigs);

  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();

  const [primaryId, setPrimaryId] = useState<string>(NONE_VALUE);
  const [secondaryId, setSecondaryId] = useState<string>(NONE_VALUE);
  const [tertiaryId, setTertiaryId] = useState<string>(NONE_VALUE);
  const [primaryEmbeddingId, setPrimaryEmbeddingId] = useState<string>(NONE_VALUE);
  const [secondaryEmbeddingId, setSecondaryEmbeddingId] = useState<string>(NONE_VALUE);
  const [primaryOcrId, setPrimaryOcrId] = useState<string>(NONE_VALUE);
  const [secondaryOcrId, setSecondaryOcrId] = useState<string>(NONE_VALUE);
  const [primaryDecisionId, setPrimaryDecisionId] = useState<string>(NONE_VALUE);
  const [secondaryDecisionId, setSecondaryDecisionId] = useState<string>(NONE_VALUE);
  const [decisionThreshold, setDecisionThreshold] = useState<string>('0.6');

  const [soulFields, setSoulFields] = useState<Record<SoulKey, string>>({
    soul_north_star: '',
    soul_entity_profile: '',
    soul_voice_tone_style: '',
    soul_operational_logic: '',
    soul_cultural_values: '',
  });

  const templates = useTemplateStore((s) => s.templates);
  const templatesLoading = useTemplateStore((s) => s.loading);
  const fetchTemplates = useTemplateStore((s) => s.fetchTemplates);
  const uploadTemplate = useTemplateStore((s) => s.uploadTemplate);
  const deleteTemplate = useTemplateStore((s) => s.deleteTemplate);

  const [savingLlm, setSavingLlm] = useState(false);
  const [savingSoul, setSavingSoul] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);

  const [templateFilter, setTemplateFilter] = useState<string>('all');
  const [uploadModalOpen, setUploadModalOpen] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  useEffect(() => {
    fetchSettings();
    fetchConfigs();
    fetchTemplates();
  }, [fetchSettings, fetchConfigs, fetchTemplates]);

  useEffect(() => {
    if (settings) {
      setPrimaryId(settings.primary_llm_config_id || NONE_VALUE);
      setSecondaryId(settings.secondary_llm_config_id || NONE_VALUE);
      setTertiaryId(settings.tertiary_llm_config_id || NONE_VALUE);
      setPrimaryEmbeddingId(settings.primary_embedding_config_id || NONE_VALUE);
      setSecondaryEmbeddingId(settings.secondary_embedding_config_id || NONE_VALUE);
      setPrimaryOcrId(settings.primary_ocr_llm_config_id || NONE_VALUE);
      setSecondaryOcrId(settings.secondary_ocr_llm_config_id || NONE_VALUE);
      setPrimaryDecisionId(settings.primary_decision_config_id || NONE_VALUE);
      setSecondaryDecisionId(settings.secondary_decision_config_id || NONE_VALUE);
      setDecisionThreshold(String(settings.decision_confidence_threshold ?? 0.6));
      setSoulFields({
        soul_north_star: settings.soul_north_star || '',
        soul_entity_profile: settings.soul_entity_profile || '',
        soul_voice_tone_style: settings.soul_voice_tone_style || '',
        soul_operational_logic: settings.soul_operational_logic || '',
        soul_cultural_values: settings.soul_cultural_values || '',
      });
    }
  }, [settings]);

  const NON_CHAT_TYPES = new Set(['embedding', 'image_generation', 'ocr', 'audio', 'decision']);

  const llmOptions = [
    { value: NONE_VALUE, label: '— Not configured —' },
    ...llmConfigs
      .filter((c) => !NON_CHAT_TYPES.has(c.type))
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
      .filter((c) => c.type === 'decision' || !NON_CHAT_TYPES.has(c.type))
      .map((c) => ({ value: c.id, label: `${c.vendor_name}/${c.name} (${c.type})` })),
  ];

  const handleSoulFieldChange = (key: SoulKey, value: string) => {
    setSoulFields((prev) => ({ ...prev, [key]: value }));
  };

  const handleSaveLlm = async () => {
    setSavingLlm(true);
    try {
      await updateSettings({
        primary_llm_config_id: primaryId === NONE_VALUE ? null : primaryId,
        secondary_llm_config_id: secondaryId === NONE_VALUE ? null : secondaryId,
        tertiary_llm_config_id: tertiaryId === NONE_VALUE ? null : tertiaryId,
        primary_embedding_config_id: primaryEmbeddingId === NONE_VALUE ? null : primaryEmbeddingId,
        secondary_embedding_config_id: secondaryEmbeddingId === NONE_VALUE ? null : secondaryEmbeddingId,
        primary_ocr_llm_config_id: primaryOcrId === NONE_VALUE ? null : primaryOcrId,
        secondary_ocr_llm_config_id: secondaryOcrId === NONE_VALUE ? null : secondaryOcrId,
        primary_decision_config_id: primaryDecisionId === NONE_VALUE ? null : primaryDecisionId,
        secondary_decision_config_id: secondaryDecisionId === NONE_VALUE ? null : secondaryDecisionId,
        decision_confidence_threshold: decisionThreshold.trim() === '' ? undefined : Number(decisionThreshold),
      });
      addToast('LLM preferences saved', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSavingLlm(false);
    }
  };

  const handleSaveSoul = async () => {
    setSavingSoul(true);
    try {
      await updateSettings({
        soul_north_star: soulFields.soul_north_star || null,
        soul_entity_profile: soulFields.soul_entity_profile || null,
        soul_voice_tone_style: soulFields.soul_voice_tone_style || null,
        soul_operational_logic: soulFields.soul_operational_logic || null,
        soul_cultural_values: soulFields.soul_cultural_values || null,
      });
      addToast('SOUL description saved', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSavingSoul(false);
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

  const handleUploadTemplate = async (
    file: File,
    name: string,
    category: string,
    description: string,
    tags: string[],
  ) => {
    await uploadTemplate(file, name, category, description, tags);
    addToast('Template uploaded successfully', 'success');
  };

  const handleDeleteTemplate = async (id: string) => {
    setDeletingId(id);
    try {
      await deleteTemplate(id);
      addToast('Template deleted', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setDeletingId(null);
    }
  };

  const formatFileSize = (bytes: number) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  const filteredTemplates = templateFilter === 'all'
    ? templates
    : templates.filter((t) => t.category === templateFilter);

  const categoryColors: Record<string, string> = {
    presentation: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
    newsletter: 'bg-purple-500/15 text-purple-400 border-purple-500/30',
    spreadsheet: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
    report: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    other: 'bg-gray-500/15 text-spotify-lightgray border-gray-500/30',
  };

  const renderModelRow = (
    label: string,
    value: string,
    onChange: (v: string) => void,
    options: { value: string; label: string }[],
  ) => (
    <div className="flex items-end gap-3">
      <div className="flex-1">
        <Select
          label={label}
          value={value}
          onChange={(e) => onChange(e.target.value)}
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

  if (loading && !settings) {
    return (
      <>
        <TopBar title="Settings" />
        <div className="flex items-center justify-center h-64">
          <Loader2 className="animate-spin text-spotify-green" size={32} />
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

        {/* ── Section 1: System LLM Configuration ── */}
        <section className="bg-spotify-darkgray rounded-xl border border-spotify-gray p-6">
          <h2 className="text-lg font-semibold text-spotify-white mb-1">
            System LLM Configuration
          </h2>
          <p className="text-sm text-spotify-silver mb-6">
            Select the LLM models used by system services (Workflow Planner,
            Routing Orchestrator, etc.). The system will try Primary first, then
            Secondary, then Tertiary as fallbacks.
          </p>

          <div className="space-y-5 max-w-xl">
            {renderModelRow('Primary LLM', primaryId, setPrimaryId, llmOptions)}
            {renderModelRow('Secondary LLM', secondaryId, setSecondaryId, llmOptions)}
            {renderModelRow('Tertiary LLM', tertiaryId, setTertiaryId, llmOptions)}
          </div>

          <div className="mt-8 mb-2">
            <h3 className="text-base font-semibold text-spotify-white mb-1">
              System Embedding Configuration
            </h3>
            <p className="text-sm text-spotify-silver mb-4">
              Select the embedding models used as fallback when a RAG store does
              not specify its own embedding model. Primary is tried first, then
              Secondary.
            </p>
            <div className="space-y-5 max-w-xl">
              {renderModelRow('Primary Embedding Model', primaryEmbeddingId, setPrimaryEmbeddingId, embeddingOptions)}
              {renderModelRow('Secondary Embedding Model', secondaryEmbeddingId, setSecondaryEmbeddingId, embeddingOptions)}
            </div>
          </div>

          <div className="mt-8 mb-2">
            <h3 className="text-base font-semibold text-spotify-white mb-1">
              System OCR LLM Configuration
            </h3>
            <p className="text-sm text-spotify-silver mb-4">
              Select the OCR models used for document text extraction (PDF, images).
              When an agent&apos;s own LLM is not configured for OCR, the system
              falls back to Primary, then Secondary.
            </p>
            <div className="space-y-5 max-w-xl">
              {renderModelRow('Primary OCR LLM', primaryOcrId, setPrimaryOcrId, ocrOptions)}
              {renderModelRow('Secondary OCR LLM', secondaryOcrId, setSecondaryOcrId, ocrOptions)}
            </div>
          </div>

          <div className="mt-8 mb-2">
            <h3 className="text-base font-semibold text-spotify-white mb-1">
              Decision Models
            </h3>
            <p className="text-sm text-spotify-silver mb-4">
              Select the models that answer typed decisions, such as which step a Decision by decision model takes. Use a config
              of vendor typesafe for Jev (at TypeSafe, or any host of its API through the base URL), or any chat model,
              for example one at OpenRouter or Azure, which answers in its place. Primary is tried first, then Secondary.
            </p>
            <div className="space-y-5 max-w-xl">
              {renderModelRow('Primary Decision Model', primaryDecisionId, setPrimaryDecisionId, decisionOptions)}
              {renderModelRow('Secondary Decision Model', secondaryDecisionId, setSecondaryDecisionId, decisionOptions)}
              <Input
                label="Confidence threshold"
                type="number"
                min={0}
                max={1}
                step={0.05}
                value={decisionThreshold}
                onChange={(e) => setDecisionThreshold(e.target.value)}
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

        {/* ── Section 2: SOUL Description ── */}
        <section className="bg-spotify-darkgray rounded-xl border border-spotify-gray p-6">
          <h2 className="text-lg font-semibold text-spotify-white mb-1">
            SOUL Description
          </h2>
          <p className="text-sm text-spotify-silver mb-6">
            Define your enterprise's identity, voice, tone, and operational
            guidelines. This will be used by AI services to align generated
            content with your brand.
          </p>

          <div className="space-y-6">
            {SOUL_SECTIONS.map((section) => (
              <div key={section.key}>
                <div className="flex items-center gap-2 mb-2">
                  <h3 className="text-sm font-semibold text-spotify-white">
                    {section.title}
                  </h3>
                  <div className="relative group">
                    <Info
                      size={15}
                      className="text-spotify-silver hover:text-spotify-green cursor-help transition-colors"
                    />
                    <div className="absolute left-1/2 -translate-x-1/2 bottom-full mb-2 hidden group-hover:block z-50 w-80 pointer-events-none">
                      <div className="bg-spotify-black border border-spotify-gray rounded-lg px-4 py-3 shadow-xl">
                        <p className="text-xs text-spotify-silver whitespace-pre-line leading-relaxed">
                          {section.hint}
                        </p>
                      </div>
                      <div className="w-2 h-2 bg-spotify-black border-r border-b border-spotify-gray rotate-45 mx-auto -mt-1" />
                    </div>
                  </div>
                </div>
                <TextArea
                  rows={15}
                  value={soulFields[section.key]}
                  onChange={(e) =>
                    handleSoulFieldChange(section.key, e.target.value)
                  }
                  readOnly={!canBuild}
                  aria-label={section.title}
                  className="font-mono text-sm"
                />
              </div>
            ))}
          </div>

          <div className="flex justify-end mt-6">
            {canBuild ? (
              <Button onClick={handleSaveSoul} disabled={savingSoul}>
                {savingSoul ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : (
                  <Save size={16} />
                )}
                {savingSoul ? 'Saving...' : 'Save SOUL Description'}
              </Button>
            ) : (
              <NeedsBuilderRole />
            )}
          </div>
        </section>

        {/* ── Section 3: Document Templates ── */}
        <section className="bg-spotify-darkgray rounded-xl border border-spotify-gray p-6">
          <div className="flex items-center justify-between mb-1">
            <h2 className="text-lg font-semibold text-spotify-white">
              Document Templates
            </h2>
            {canBuild && (
              <Button size="sm" onClick={() => setUploadModalOpen(true)}>
                <Upload size={14} />
                Upload Template
              </Button>
            )}
          </div>
          <p className="text-sm text-spotify-silver mb-6">
            Upload and manage reusable document templates (presentations, newsletters,
            spreadsheets, reports). Agents can reference these templates when generating
            documents in workflows.
          </p>

          <TemplateUploadModal
            open={uploadModalOpen}
            onClose={() => setUploadModalOpen(false)}
            onUpload={handleUploadTemplate}
          />

          <div className="flex flex-wrap gap-2 mb-4">
            {['all', 'presentation', 'newsletter', 'spreadsheet', 'report', 'other'].map((cat) => (
              <button
                key={cat}
                onClick={() => setTemplateFilter(cat)}
                className={`px-3 py-1 rounded-full text-xs font-medium transition-colors ${
                  templateFilter === cat
                    ? 'bg-spotify-green text-white'
                    : 'bg-spotify-gray text-spotify-silver hover:text-spotify-white'
                }`}
              >
                {cat === 'all' ? 'All' : cat.charAt(0).toUpperCase() + cat.slice(1)}
              </button>
            ))}
          </div>

          {templatesLoading && templates.length === 0 ? (
            <div className="flex items-center justify-center h-24">
              <Loader2 className="animate-spin text-spotify-green" size={24} />
            </div>
          ) : filteredTemplates.length === 0 ? (
            <p className="text-sm text-spotify-lightgray text-center py-8">
              {templates.length === 0
                ? `No templates uploaded yet.${canBuild ? ' Click "Upload Template" to get started.' : ''}`
                : 'No templates match the selected category.'}
            </p>
          ) : (
            <div className="space-y-2">
              {filteredTemplates.map((tmpl) => (
                <div
                  key={tmpl.id}
                  className="flex items-center gap-3 p-3 rounded-lg border border-spotify-gray/40 hover:border-spotify-gray transition-colors"
                >
                  <FileText size={20} className="text-spotify-silver shrink-0" />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <p className="text-sm text-spotify-white font-medium truncate">
                        {tmpl.name}
                      </p>
                      <span
                        className={`px-1.5 py-0.5 rounded text-[9px] font-medium border ${
                          categoryColors[tmpl.category] || categoryColors.other
                        }`}
                      >
                        {tmpl.category}
                      </span>
                      <span className="text-[10px] text-spotify-lightgray uppercase">
                        .{tmpl.file_type}
                      </span>
                      <span className="text-[10px] text-spotify-lightgray">
                        {formatFileSize(tmpl.file_size)}
                      </span>
                      {tmpl.is_default && (
                        <Star size={11} className="text-amber-400 fill-amber-400" />
                      )}
                    </div>
                    {tmpl.description && (
                      <p className="text-[10px] text-spotify-lightgray truncate mt-0.5">
                        {tmpl.description}
                      </p>
                    )}
                    {tmpl.tags.length > 0 && (
                      <div className="flex gap-1 mt-1">
                        {tmpl.tags.map((tag) => (
                          <span
                            key={tag}
                            className="px-1.5 py-0.5 rounded text-[9px] bg-spotify-gray/50 text-spotify-silver"
                          >
                            {tag}
                          </span>
                        ))}
                      </div>
                    )}
                  </div>
                  <div className="flex items-center gap-1 shrink-0">
                    {tmpl.signed_url && (
                      <a
                        href={tmpl.signed_url}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="p-1.5 rounded text-spotify-silver hover:text-spotify-white transition-colors"
                        title="Download"
                      >
                        <Download size={14} />
                      </a>
                    )}
                    {canBuild && (
                      <button
                        onClick={() => handleDeleteTemplate(tmpl.id)}
                        disabled={deletingId === tmpl.id}
                        className="p-1.5 rounded text-spotify-silver hover:text-red-400 transition-colors disabled:opacity-50"
                        title={`Delete ${tmpl.name}`}
                      >
                        {deletingId === tmpl.id ? (
                          <Loader2 size={14} className="animate-spin" />
                        ) : (
                          <Trash2 size={14} />
                        )}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </>
  );
}
