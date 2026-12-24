import { useRef, useState } from 'react';
import { Info, Loader2, Save, Sparkles } from 'lucide-react';
import { useCanBuild } from '../../hooks/useRole';
import { useSettingsForm } from '../../hooks/useSettingsForm';
import { useSettingsStore } from '../../stores/settingsStore';
import { useUIStore } from '../../stores/uiStore';
import type { SoulFields } from '../../types/settings';
import { SOUL_SECTIONS, textsOf } from '../../utils/soulSections';
import Button from '../shared/Button';
import NeedsBuilderRole from '../shared/NeedsBuilderRole';
import TextArea from '../shared/TextArea';
import SoulAgentPanel from './SoulAgentPanel';

/** What the company is and how it speaks, for all agents. A Builder writes it, or lets the Soul Agent propose it. */
export default function SoulSection() {
  const updateSettings = useSettingsStore((s) => s.updateSettings);
  const addToast = useUIStore((s) => s.addToast);
  const canBuild = useCanBuild();
  const { form, change, replace, changed } = useSettingsForm(textsOf);
  const [saving, setSaving] = useState(false);
  const [isOpen, setOpen] = useState(false);
  /** From then on the conversation is kept, also while the panel is closed. */
  const [wasOpened, setWasOpened] = useState(false);
  const sectionRef = useRef<HTMLElement>(null);
  const agentButton = useRef<HTMLButtonElement>(null);

  const save = async () => {
    setSaving(true);
    try {
      await updateSettings(changed);
      addToast('SOUL description saved', 'success');
    } catch (err) {
      addToast((err as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  };
  const saveApproved = async (texts: Partial<SoulFields>) => {
    await updateSettings(texts);
    replace(form, texts);
  };
  const showAgent = (isShown: boolean) => {
    setOpen(isShown);
    setWasOpened(true);
    if (isShown) sectionRef.current?.scrollIntoView({ block: 'start' });
    else agentButton.current?.focus();
  };

  return (
    <section ref={sectionRef} className="bg-surface rounded-lg border border-line p-6">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-72">
          <h2 className="text-lg font-semibold text-ink mb-1">SOUL Description</h2>
          <p className="text-sm text-ink-muted">
            Define your enterprise's identity, voice, tone, and operational
            guidelines. This will be used by AI services to align generated
            content with your brand.
          </p>
        </div>
        {canBuild && (
          <button
            ref={agentButton}
            type="button"
            aria-expanded={isOpen}
            onClick={() => showAgent(!isOpen)}
            className="btn btn-secondary btn-sm"
          >
            <Sparkles size={14} aria-hidden /> Fill with AI
          </button>
        )}
      </div>

      <div className="flex gap-6">
        <div className="min-w-0 flex-1">
          <div className="space-y-6">
            {SOUL_SECTIONS.map((section) => (
              <div key={section.key}>
                <div className="flex items-center gap-2 mb-2">
                  <h3 className="text-sm font-semibold text-ink">
                    {section.title}
                  </h3>
                  <div className="relative group">
                    <Info
                      size={15}
                      className="text-ink-muted hover:text-accent-ink cursor-help transition-colors"
                    />
                    <div className="absolute left-1/2 -translate-x-1/2 bottom-full mb-2 hidden group-hover:block z-50 w-80 pointer-events-none">
                      <div className="tip px-4 py-3">
                        <p className="text-xs text-ink-muted whitespace-pre-line leading-relaxed">
                          {section.hint}
                        </p>
                      </div>
                    </div>
                  </div>
                </div>
                <TextArea
                  rows={15}
                  value={form[section.key]}
                  onChange={(e) => change({ [section.key]: e.target.value })}
                  readOnly={!canBuild}
                  aria-label={section.title}
                  className="font-mono text-sm"
                />
              </div>
            ))}
          </div>

          <div className="flex justify-end mt-6">
            {canBuild ? (
              <Button onClick={save} disabled={saving}>
                {saving ? (
                  <Loader2 size={16} className="animate-spin" />
                ) : (
                  <Save size={16} />
                )}
                {saving ? 'Saving...' : 'Save SOUL Description'}
              </Button>
            ) : (
              <NeedsBuilderRole />
            )}
          </div>
        </div>
        {canBuild && wasOpened && (
          <SoulAgentPanel form={form} isOpen={isOpen} onClose={() => showAgent(false)} onSave={saveApproved} />
        )}
      </div>
    </section>
  );
}
