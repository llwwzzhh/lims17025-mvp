import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from './api';
import { label, statusLabel } from './api';

describe('status labels', () => {
  it('translates known workflow states to Chinese', () => {
    expect(label('pending')).toBe('待评审');
    expect(label('in_progress')).toBe('进行中');
    expect(label('approved')).toBe('已批准');
  });
  it('keeps unknown states visible rather than hiding them', () => {
    expect(label('custom_state')).toBe('custom_state');
  });
  it('has labels for common workflow state groups', () => {
    expect(statusLabel.open).toBe('开放');
    expect(statusLabel.out_of_service).toBe('停用');
  });
});

afterEach(() => vi.unstubAllGlobals());

describe('API error messages', () => {
  it('translates authentication failures into Chinese', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: false, status: 401, json: async () => ({ detail: 'Incorrect username or password' }),
    });
    vi.stubGlobal('fetch', fetchMock);
    await expect(api('/api/auth/token', '')).rejects.toThrow('用户名或密码不正确');
    vi.unstubAllGlobals();
  });

  it('summarizes validation errors using Chinese field labels', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false, status: 422, json: async () => ({
        detail: [{ loc: ['body', 'customer_code'], msg: 'Field required', type: 'missing' }],
      }),
    }));
    await expect(api('/api/customers', 'token')).rejects.toThrow('客户编号');
    vi.unstubAllGlobals();
  });

  it('returns a useful Chinese message when the service cannot be reached', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
    await expect(api('/api/customers', 'token')).rejects.toThrow('无法连接 LIMS 服务');
    vi.unstubAllGlobals();
  });
});
