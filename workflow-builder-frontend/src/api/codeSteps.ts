import apiClient from './client';

export interface CodeStepResult {
  ok: boolean;
  output: unknown;
  stdout: string;
  error: string;
  /** Set only when the code worked on the sample: approving stores it. */
  code_hash: string | null;
}

export interface GeneratedCodeStep {
  code: string;
  sample_input: string;
  result: CodeStepResult;
}

export async function generateCodeStep(description: string, sampleInput: string): Promise<GeneratedCodeStep> {
  const { data } = await apiClient.post('/code-steps/generate', { description, sample_input: sampleInput });
  return data;
}

export async function testCodeStep(code: string, sampleInput: string): Promise<CodeStepResult> {
  const { data } = await apiClient.post('/code-steps/test', { code, sample_input: sampleInput });
  return data;
}
