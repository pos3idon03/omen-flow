const LABEL_MAP: Record<string, string> = {
  call_retriever_node: 'Scanning knowledge base...',
  retriever: 'Scanning knowledge base...',
  rag_retriever: 'Retrieving documents...',
  supervisor: 'Coordinating agents...',
  router: 'Choosing the next step...',
  transformer: 'Running the code step...',
  human: 'Waiting for approval...',
};

const PATTERN_LABELS: [RegExp, string][] = [
  [/^rag[_-]/i, 'Retrieving documents...'],
  [/retriev/i, 'Scanning knowledge base...'],
  [/search/i, 'Searching...'],
  [/generat/i, 'Generating response...'],
  [/analyz/i, 'Analyzing...'],
  [/classif/i, 'Classifying...'],
  [/extract/i, 'Extracting information...'],
  [/summariz/i, 'Summarizing...'],
  [/translat/i, 'Translating...'],
  [/validat/i, 'Validating...'],
];

function capitalizeWords(name: string): string {
  return name
    .replace(/[_-]/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

export function getNodeLabel(nodeName: string): string {
  const exact = LABEL_MAP[nodeName.toLowerCase()];
  if (exact) return exact;

  for (const [pattern, label] of PATTERN_LABELS) {
    if (pattern.test(nodeName)) return label;
  }

  return `Processing with ${capitalizeWords(nodeName)}...`;
}

export function getToolLabel(toolName: string): string {
  return capitalizeWords(toolName);
}

export function getConfidenceLabel(score: number): {
  label: string;
  level: 'high' | 'medium' | 'low';
} {
  if (score >= 0.9) return { label: 'High Confidence', level: 'high' };
  if (score >= 0.6) return { label: 'Medium Confidence', level: 'medium' };
  return { label: 'Low Confidence', level: 'low' };
}
