// @ts-ignore Node's built-in fs is available in Vitest's Node runtime; frontend app code does not use it.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const nginxConfig = readFileSync('nginx.conf', 'utf8');

describe('Nginx security ingress contract', () => {
  it('rate-limits the exact authentication token endpoint', () => {
    expect(nginxConfig).toContain('limit_req_zone $binary_remote_addr zone=lims_auth:10m rate=5r/m;');
    expect(nginxConfig).toContain('location = /api/auth/token');
    expect(nginxConfig).toContain('limit_req zone=lims_auth burst=5 nodelay;');
    expect(nginxConfig).toContain('limit_req_status 429;');
  });

  it('keeps the remaining API proxy and security headers configured', () => {
    expect(nginxConfig).toContain('location /api/');
    expect(nginxConfig).toContain('proxy_pass http://api:8000;');
    expect(nginxConfig).toContain('X-Content-Type-Options nosniff');
    expect(nginxConfig).toContain('X-Frame-Options DENY');
  });
});
