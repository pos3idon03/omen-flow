import type { SoulFields, SoulKey, SystemSettingsResponse } from '../types/settings';

export const SOUL_SECTIONS: { key: SoulKey; title: string; hint: string }[] = [
  {
    key: 'soul_north_star',
    title: '1. North Star (Vision & Mission)',
    hint:
      'Vision: To [e.g., bridge the gap between complex data and human intuition].\n' +
      'Mission: Providing [Target Group] with [Core Value Prop] through [Core Method].\n' +
      'Strategic Priority: Always prioritize long-term brand equity over short-term conversion.',
  },
  {
    key: 'soul_entity_profile',
    title: '2. Entity Profile',
    hint:
      'Size: e.g. Large Enterprise (5,000+ Employees)\n' +
      'Locations: e.g. Headquartered in Zurich; Regional hubs in Singapore, New York, and London.\n' +
      'Target Group: e.g. Fortune 500 C-Suite, Government Policy Makers, and Institutional Investors.\n' +
      'Industry: e.g. FinTech / Regulatory Compliance.',
  },
  {
    key: 'soul_voice_tone_style',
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
    key: 'soul_operational_logic',
    title: '4. Operational Logic & Workflows',
    hint:
      'Communication Logic: All external emails must include a "Next Steps" section. Internal memos should start with a "TL;DR" summary.\n' +
      'Data Handling: Never assume external data is verified. Always phrase insights as "Based on provided data..."\n' +
      'Conflict Resolution: If a prompt contradicts brand safety guidelines, steer the conversation back to core values.',
  },
  {
    key: 'soul_cultural_values',
    title: '5. Cultural Context & Values',
    hint:
      'Diversity & Inclusion: Ensure all generated personas, examples, and pronouns reflect a global, inclusive workforce.\n' +
      'Sustainability: We are a "Green-First" company. Prioritize low-carbon options when suggesting logistics or travel.\n' +
      'Transparency: We don\'t hide mistakes. Report negative trends clearly without "polishing" the numbers.',
  },
];

/** The same for each section. */
export const eachSection = <Value>(of: (key: SoulKey) => Value) =>
  Object.fromEntries(SOUL_SECTIONS.map(({ key }) => [key, of(key)])) as Record<SoulKey, Value>;

export const textsOf = (settings: SystemSettingsResponse | null): SoulFields => eachSection((key) => settings?.[key] || '');

/** "2. Entity Profile, 3. Voice, Tone, and Style" */
export const titlesOf = (keys: SoulKey[]) => SOUL_SECTIONS.filter(({ key }) => keys.includes(key)).map(({ title }) => title).join(', ');
