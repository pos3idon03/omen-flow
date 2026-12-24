import { useLayoutEffect, useRef, useState } from 'react';
import { useSettingsStore } from '../stores/settingsStore';
import type { SystemSettingsResponse } from '../types/settings';

/**
 * A form for some of the settings. `formOf` gives its values as they are saved.
 * What is saved anywhere is shown, but only where the person has typed nothing since.
 */
export function useSettingsForm<Form extends Record<string, string>>(formOf: (settings: SystemSettingsResponse | null) => Form) {
  const settings = useSettingsStore((s) => s.settings);
  const [form, setForm] = useState(() => formOf(settings));
  const formOfRef = useRef(formOf);
  const shown = useRef(settings);

  // Before the page is drawn: it would show the values from before for a moment.
  useLayoutEffect(() => {
    const [before, now] = [formOfRef.current(shown.current), formOfRef.current(settings)];
    shown.current = settings;
    setForm((typed) => replaceUntouched(typed, before, now));
  }, [settings]);

  const change = (to: Partial<Form>) => setForm((typed) => ({ ...typed, ...to }));
  /** `texts` in the place of what stood in the form, where that still stands in it. */
  const replace = (stood: Form, texts: Partial<Form>) => setForm((typed) => replaceUntouched(typed, stood, { ...stood, ...texts }));
  /** What differs from what is saved. Only that is sent: somebody else may have changed the rest since. */
  const savedForm = formOf(settings);
  const changed = Object.fromEntries(Object.entries(form).filter(([key, value]) => value !== savedForm[key])) as Partial<Form>;

  return { form, change, replace, changed };
}

function replaceUntouched<Form extends Record<string, string>>(typed: Form, before: Form, now: Form): Form {
  return Object.fromEntries(Object.entries(typed).map(([key, value]) => [key, value === before[key] ? now[key] : value])) as Form;
}
