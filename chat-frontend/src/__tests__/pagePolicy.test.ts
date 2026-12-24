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
  it('lets pictures and videos come from no other server, and nobody put the page into theirs', () => {
    expect(allowed).toEqual({
      'img-src': "'self' data: blob:", 'media-src': "'self'", 'frame-ancestors': "'none'", 'object-src': "'none'", 'base-uri': "'self'",
    });
  });

  // In nginx one add_header in a location drops all those of the server.
  it.each(levels)('is not lost in %s', (name, block) => {
    if (name !== 'the server' && !block.includes('add_header')) return;
    expect(block).toContain('add_header Content-Security-Policy $page_policy always;');
    expect(block).toContain('add_header X-DNS-Prefetch-Control "off" always;');
  });
});

describe('the log of nginx', () => {
  const secret = new RegExp(/map "\$uri \$request_uri" \$logged \{\s+"~([^"]+)" 0;/.exec(nginx)?.[1] ?? 'nothing');

  it.each([
    ['/index.html /webhooks/telegram/secret', true], ['/api/storage/v1/object/sign/attachments/a.pdf', true], ['/storage/v1/object/sign/attachments/a.pdf', true],
    ['/api/webhooks/telegram/secret', true], ['/webhooks/slack/key/events', true],
    ['/api/templates', false], ['/index.html', false],
  ])('leaves out the addresses that are keys: %s', (address, left) => {
    expect(secret.test(address)).toBe(left);
    expect(nginx.match(/access_log .*/g)).toEqual(['access_log /var/log/nginx/access.log main if=$logged;']);
    expect(nginx).toMatch(/location ~ \^\/api\/\(storage\/v1\/object\/sign\|webhooks\)\/ \{\s+error_log \S+ crit;/);
  });
});

describe('the places that could load something a model named', () => {
  it('are the known ones: a new one has to decide what it loads', () => {
    // ModelImage decides; the others show the QR code of a second factor, the photo of the person, and in the builder a
    // stored artifact, which only usePicture loads, from the address that the server of the app gives.
    expect(filesWith(/<img\b.*(?:\n\s*)?src=/).filter((file) => !/settings\/|artifacts\/ArtifactPreview/.test(file))).toEqual(['components/shared/ModelImage.tsx']);
    expect(filesWith(/<ReactMarkdown/)).toEqual([expect.stringMatching(/^components\/shared\/(ChatMarkdown|MarkdownContent)\.tsx$/)]);
    // Only a stored video, from the address that the server of the app gives.
    expect(filesWith(/<video/)).toEqual(['components/shared/ModelVideo.tsx']);
    expect(filesWith(/dangerouslySetInnerHTML|innerHTML|srcDoc|<iframe|<object|<embed|<audio|new Image\(/)).toEqual([]);
  });
});
