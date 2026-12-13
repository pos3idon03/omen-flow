import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const nginx = readFileSync('nginx.conf', 'utf8');
/** The server block without its locations, and each location. */
const levels = [
  ['the server', nginx.replace(/\n +location [^{]+\{[^}]*\}/g, '')],
  ...[...nginx.matchAll(/\n +location ([^{]+) \{([^}]*)\}/g)].map(([, name, block]) => [name, block]),
];
const policy = /set \$page_policy "([^"]+)";/.exec(nginx)?.[1] ?? '';
const allowed = Object.fromEntries(policy.split('; ').map((part) => [part.split(' ')[0], part.split(' ').slice(1).join(' ')]));

const sources = readdirSync('src', { recursive: true, encoding: 'utf8' })
  .filter((file) => /\.tsx?$/.test(file) && !/__tests__|\.test\./.test(file))
  .map((file) => [file.replaceAll('\\', '/'), readFileSync(join('src', file), 'utf8')]);
const filesWith = (what: RegExp) => sources.filter(([, text]) => what.test(text)).map(([file]) => file).sort();

describe('the policy that nginx sends with the page', () => {
  it('lets pictures come from no other server, and nobody put the page into theirs', () => {
    expect(allowed).toEqual({
      'img-src': "'self' data: blob:", 'frame-ancestors': "'none'", 'object-src': "'none'", 'base-uri': "'self'",
    });
  });

  // In nginx one add_header in a location drops all those of the server.
  it.each(levels)('is not lost in %s', (name, block) => {
    if (name !== 'the server' && !block.includes('add_header')) return;
    expect(block).toContain('add_header Content-Security-Policy $page_policy always;');
    expect(block).toContain('add_header X-DNS-Prefetch-Control "off" always;');
  });
});

describe('the places that could load something a model named', () => {
  it('are the known ones: a new one has to decide what it loads', () => {
    // ModelImage decides; the two others show the QR code of a second factor and the photo of the person.
    expect(filesWith(/<img\b.*(?:\n\s*)?src=/).filter((file) => !/settings\//.test(file))).toEqual(['components/shared/ModelImage.tsx']);
    expect(filesWith(/<ReactMarkdown/)).toEqual([expect.stringMatching(/^components\/shared\/(ChatMarkdown|MarkdownContent)\.tsx$/)]);
    expect(filesWith(/dangerouslySetInnerHTML|innerHTML|srcDoc|<iframe|<object|<embed|<video|<audio|new Image\(/)).toEqual([]);
  });
});
