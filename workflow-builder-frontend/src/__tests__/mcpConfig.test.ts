import { describe, it, expect } from 'vitest';
import { findServers, readServer } from '../utils/mcpConfig';

const read = (config: unknown) => {
  const [[name, server]] = findServers(JSON.stringify(config));
  return { name, ...readServer(server) };
};

describe('a pasted MCP config', () => {
  it('is read from an mcpServers block, as the Alpaca docs show it', () => {
    expect(read({
      mcpServers: {
        alpaca: { command: 'uvx', args: ['alpaca-mcp-server'], env: { ALPACA_API_KEY: 'k', ALPACA_PAPER: true } },
      },
    })).toEqual({
      name: 'alpaca', transport: 'stdio', command: 'uvx', args: ['alpaca-mcp-server'],
      env: { ALPACA_API_KEY: 'k', ALPACA_PAPER: 'true' },
    });
  });

  it('is read from the servers block of VS Code', () => {
    expect(read({ servers: { docs: { type: 'http', url: ' https://x.test/mcp ' } } }))
      .toEqual({ name: 'docs', transport: 'http', url: 'https://x.test/mcp', headers: {} });
  });

  it('is read from one server without a name', () => {
    expect(read({ command: 'npx', args: ['-y', 'a b'] }))
      .toEqual({ name: '', transport: 'stdio', command: 'npx', args: ['-y', 'a b'], env: {} });
  });

  it.each([
    [{}, 'http'],
    [{ type: 'http' }, 'http'],
    [{ type: 'streamable-http' }, 'http'],
    [{ transport: 'streamable_http' }, 'http'],
    [{ transport: 'sse' }, 'sse'],
  ])('with %j and a url is %s', (type, transport) => {
    expect(read({ url: 'https://x.test', ...type }).transport).toBe(transport);
  });

  it('keeps an Authorization header as a header', () => {
    expect(read({ url: 'https://x.test', headers: { Authorization: 'Bearer x' } }))
      .toMatchObject({ headers: { Authorization: 'Bearer x' } });
  });

  it.each(['/usr/local/bin/uvx', 'C:\\tools\\uvx.exe'])('takes %s as uvx', (command) => {
    expect(read({ command, args: ['a'] })).toMatchObject({ command: 'uvx' });
  });

  it('leaves a secret blank that its editor would have asked for', () => {
    expect(read({ command: 'uvx', args: ['a'], env: { KEY: '${input:key}' } })).toMatchObject({ env: { KEY: '' } });
  });

  it('gives every server of a block, to choose from', () => {
    const found = findServers('{"mcpServers":{"a":{"command":"uvx"},"b":{"url":"https://x.test"}}}');
    expect(found.map(([name]) => name)).toEqual(['a', 'b']);
  });

  it.each([
    ['{"mcpServers":', /not valid JSON/],
    ['[]', /No server found/],
    ['{"mcpServers":{}}', /No server found/],
    ['{"theme":"dark"}', /No server found/],
  ])('%s is refused', (text, why) => {
    expect(() => findServers(text)).toThrow(why);
  });

  it.each([
    [{ command: 'docker', args: ['run'] }, /Only uvx and npx are supported, not docker/],
    [{ url: 'https://x.test', type: 'ws' }, /"ws" is not supported/],
    [{ type: 'http' }, /neither a "command" nor a "url"/],
    [{ command: 'uvx', args: 'a' }, /"args" must be a list/],
    [{ command: 'uvx', args: ['a\nb'] }, /Argument 1/],
    [{ command: 'uvx', args: ['a'], env: ['K=v'] }, /"env" must be/],
    [{ command: 'uvx', args: ['a'], env: { K: { a: 1 } } }, /"K" in "env"/],
    ['uvx', /neither/],
  ])('%j is refused', (server, why) => {
    expect(() => readServer(server)).toThrow(why);
  });
});
