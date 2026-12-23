import { api } from './api.js';
import { hasRole } from './session.js';

const cache = new Map();
const memo = (key, loader) => {
  if (!cache.has(key)) cache.set(key, loader().catch((e) => { cache.delete(key); throw e; }));
  return cache.get(key);
};

export const invalidate = (...keys) => (keys.length ? keys.forEach((k) => cache.delete(k)) : cache.clear());

export const meta = () => memo('meta', () => api.get('/meta'));
export const costCenters = () => memo('cc', () => api.get('/cost-centers'));
export const departments = () => memo('dept', () => api.get('/departments'));
export const vendors = () => memo('vendors', () => api.get('/vendors'));

// Vendor users cannot list employees; callers get an empty map instead.
export const users = () => memo('users', () => (hasRole('vendor_user') ? Promise.resolve([]) : api.get('/users')));
export async function userNames() {
  const list = await users().catch(() => []);
  return new Map(list.map((u) => [u.id, u.displayName]));
}
