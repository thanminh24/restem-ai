import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, test } from 'vitest';

const readRepoFile = (path: string) => readFileSync(
  fileURLToPath(new URL(`../../${path}`, import.meta.url)),
  'utf8',
);

describe('guest rate-limit identity across the Docker proxy', () => {
  test('uvicorn trusts the internal nginx forwarding headers', () => {
    const dockerfile = readRepoFile('backend/Dockerfile');
    expect(dockerfile).toContain('"--proxy-headers"');
    expect(dockerfile).toContain('"--forwarded-allow-ips", "*"');
  });

  test('container nginx preserves the host-proxy forwarding chain', () => {
    const nginx = readRepoFile('frontend/nginx-site.conf');
    expect(nginx).toContain('proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;');
  });

  test('production frontend is reachable only through the host ingress', () => {
    const compose = readRepoFile('docker-compose.prod.yml');
    expect(compose).toContain('127.0.0.1:5175:80');
    expect(compose).not.toMatch(/^\s*-\s*["']?5175:80/m);
  });
});
