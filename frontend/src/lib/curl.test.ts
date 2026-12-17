import { describe, expect, it } from 'vitest';
import { buildCurl } from './curl';

describe('buildCurl', () => {
  it('builds a runnable command with a placeholder for the masked token', () => {
    const cmd = buildCurl({
      method: 'post',
      url: 'http://api.test/orders',
      headers: { 'Content-Type': 'application/json', Authorization: '***' },
      body: { note: "it's here" },
    });
    expect(cmd).toContain("curl -X POST 'http://api.test/orders'");
    expect(cmd).toContain("-H 'Authorization: Bearer $TOKEN'");
    // single quotes in the body are escaped for the shell
    expect(cmd).toContain(`--data '{"note":"it'\\''s here"}'`);
  });

  it('appends query parameters and skips an empty GET body', () => {
    const cmd = buildCurl({ method: 'GET', url: 'http://api.test/products', query_params: { limit: 0, q: 'a b' }, body: {} });
    expect(cmd).toBe("curl -X GET 'http://api.test/products?limit=0&q=a+b'");
  });

  it('drops a deliberately empty Authorization header (the no-credentials test)', () => {
    expect(buildCurl({ url: 'http://api.test/x', headers: { Authorization: '' } })).not.toContain('Authorization');
  });
});
