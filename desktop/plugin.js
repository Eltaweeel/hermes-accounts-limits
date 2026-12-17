import * as SDK from '@hermes/plugin-sdk';
import {
  host, atom, useValue, useQuery, useMutation, useQueryClient,
  ROUTES_AREA, SIDEBAR_NAV_AREA, STATUSBAR_AREAS, PALETTE_AREA,
  COMPOSER_AREAS, SESSION_ROW_AREAS,
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger
} from '@hermes/plugin-sdk';
import { useEffect, useState } from 'react';
import { jsx, jsxs } from 'react/jsx-runtime';

const PATH = '/accounts-limits';
const MODES = ['a_first', 'b_first', 'pool_ab', 'pool_ba'];
export const POOL_RATIO_PRESETS = [[50, 50], [60, 40], [70, 30], [80, 20], [90, 10]];
export const ANALYTICS_WINDOWS = ['24h', '7d', '30d', '90d', 'ytd', 'custom'];
const EFFECT = 'New credential selections only; existing requests are not rebound.';
const sectionStyle = { border: '1px solid var(--ui-stroke-secondary)', borderRadius: 8, padding: 16 };
const muted = { color: 'var(--ui-text-secondary)' };
const buttonStyle = { border: '1px solid var(--ui-stroke-secondary)', borderRadius: 6,
  padding: '6px 12px', color: 'var(--ui-text-secondary)', background: 'var(--ui-bg-secondary)', cursor: 'pointer' };

export function normalizePoolRatio(ratio) {
  if (Array.isArray(ratio) && ratio.length === 2) {
    const p = Math.round(Number(ratio[0]));
    const s = Math.round(Number(ratio[1]));
    if (Number.isFinite(p) && Number.isFinite(s) && p >= 5 && p <= 95 && s >= 5 && s <= 95 && p + s === 100) return [p, s];
  }
  if (typeof ratio === 'string') {
    const m = ratio.trim().match(/^(\d{1,2})\s*[/:-]\s*(\d{1,2})$/);
    if (m) return normalizePoolRatio([Number(m[1]), Number(m[2])]);
  }
  return [70, 30];
}
export function formatRatio(ratio) {
  const [p, s] = normalizePoolRatio(ratio);
  return `${p}/${s}`;
}
export function formatUsd(usd) {
  const n = Number(usd);
  if (!Number.isFinite(n) || n < 0) return '$0.00';
  if (n === 0) return '$0.00';
  if (n < 0.01) return `$${n.toFixed(4)}`;
  if (n < 1000) return `$${n.toFixed(2)}`;
  return `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}
export function formatCompactTokens(value) {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return '0';
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
  return String(Math.round(n));
}
export function formatCacheHitRate(rate) {
  if (rate === null || rate === undefined || rate === '') return '—';
  const n = Number(rate);
  if (!Number.isFinite(n) || n < 0) return '—';
  return `${n.toFixed(1)}%`;
}
function detectLocalTimeZone() {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
    return typeof tz === 'string' && tz ? tz : 'UTC';
  } catch {
    return 'UTC';
  }
}
export function modeLabel(mode, poolRatio = null) {
  const ratioText = formatRatio(poolRatio);
  const known = {
    a_first: 'A first', b_first: 'B first', pool_ab: `Pool A→B (${ratioText})`,
    pool_ba: `Pool B→A (${ratioText})`, single: 'Single account', none: 'No accounts linked'
  };
  if (known[mode]) return known[mode];
  if (typeof mode === 'string') {
    const firstMatch = mode.match(/^([a-z])_first$/i);
    if (firstMatch) return `${firstMatch[1].toUpperCase()} first`;
    const poolMatch = mode.match(/^pool_([a-z])$/i);
    if (poolMatch) return `Pool ${poolMatch[1].toUpperCase()} primary (${ratioText})`;
  }
  return 'Other / unrecognized configuration';
}
export function inferProviderFromModel(model, providers, explicitProvider = '') {
  if (!Array.isArray(providers) || !providers.length) return null;
  const has = id => providers.some(p => p.provider === id);
  const exp = String(explicitProvider ?? '').trim();
  if (exp) {
    if (has(exp)) return exp;
    const ci = providers.find(p => String(p.provider || '').toLowerCase() === exp.toLowerCase());
    if (ci) return ci.provider;
  }
  const m = String(model ?? '').trim().toLowerCase();
  if (m) {
    if (m.includes('claude') && has('claude-subscription-directsdk-experimental')) return 'claude-subscription-directsdk-experimental';
    if (/(gemini|antigravity)/i.test(m) && has('antigravity-subscription-directsdk')) return 'antigravity-subscription-directsdk';
    if (/(gpt|codex|^o[134](?:[-.]|$))/i.test(m) && has('openai-codex')) return 'openai-codex';
    const prefix = providers.find(p => m.startsWith(`${String(p.provider || '').toLowerCase()}/`));
    if (prefix) return prefix.provider;
  }
  return providers.length === 1 ? providers[0].provider : null;
}
export function shortProviderTag(provider) {
  if (provider === 'openai-codex') return 'Codex';
  if (provider === 'antigravity-subscription-directsdk') return 'AGY';
  if (provider === 'claude-subscription-directsdk-experimental') return 'Claude';
  return String(provider || '').split(/[-_]/)[0] || 'Acct';
}
export function shortAccountBadge(provider, accountKey, runtimeInfo) {
  const tag = shortProviderTag(provider);
  if (runtimeInfo?.failed_over && runtimeInfo.active) {
    return `⚡ ${tag} ${runtimeInfo.pinned ?? accountKey}→${runtimeInfo.active}`;
  }
  return `${tag} ${accountKey}`;
}
export function percent(value) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= 100 ? value : null;
}
export function isStale(timestamp, maxAge, now = Date.now()) {
  const time = typeof timestamp === 'string' ? Date.parse(timestamp) : NaN;
  return !Number.isFinite(time) || time > now + 5000 || now - time > maxAge;
}
function scopeKey(scope) { return JSON.stringify([scope.connectionId, scope.profile, scope.targetProfile ?? null, scope.epoch]); }
function queryKey(scope, kind) { return ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, kind]; }
function findRoute(scope, inventory) {
  if (!Array.isArray(inventory) || typeof scope.profile !== 'string' || !scope.profile || typeof scope.connectionId !== 'string' || !scope.connectionId) return null;
  const routes = inventory.filter(r => r.profile === scope.profile && r.connectionId === scope.connectionId);
  if (routes.length !== 1) return null;
  const target = routes[0]?.targetProfile;
  return typeof target === 'string' && target ? routes[0] : null;
}
function allowed(scope) {
  return typeof scope.profile === 'string' && Boolean(scope.profile)
    && typeof scope.connectionId === 'string' && Boolean(scope.connectionId)
    && typeof scope.targetProfile === 'string' && Boolean(scope.targetProfile)
    && scope.routeVerified === true;
}
function current(runtime, scope) {
  return runtime.alive && scopeKey(runtime.scope.get()) === scopeKey(scope) && allowed(scope) && allowed(runtime.scope.get());
}
async function verifyCurrent(runtime, scope) {
  assertCurrent(runtime, scope);
  const routes = await host.profileRoutes();
  assertCurrent(runtime, scope);
  const route = findRoute(scope, routes);
  if (!route || route.targetProfile !== scope.targetProfile) {
    runtime.scope.set({ ...runtime.scope.get(), routeVerified: false, targetProfile: null });
    throw new Error('Account route changed or is no longer verified.');
  }
}
function assertCurrent(runtime, scope) {
  if (!current(runtime, scope)) throw new Error('Account scope/route changed; reopen this page.');
}
function validateStatus(data, expectedProfile) {
  if (expectedProfile && data?.profile !== expectedProfile) throw new Error('Backend profile mismatch.');
  if (typeof data?.profile !== 'string' || !data.profile || typeof data.revision !== 'string' || !data.revision || !Array.isArray(data.accounts) || !Array.isArray(data.warnings)) {
    throw new Error('Invalid account metadata response.');
  }
  return data;
}
function blocked(scope, query) {
  const data = query.data;
  if (!allowed(scope)) return 'Select a connected Hermes profile/gateway to manage accounts.';
  if (query.isError) return 'Metadata request failed. Cached data may be stale; retry before changing mode.';
  if (!data) return 'Loading account metadata…';
  if (data.profile !== scope.targetProfile || typeof data.revision !== 'string' || !data.revision) return 'Unverified backend profile or revision.';
  if (!Array.isArray(data.accounts) || !Array.isArray(data.warnings)) return 'Invalid account metadata.';
  if (data.warnings.length || data.accounts.some(a => a.unexpected)) return 'Warnings or unexpected credentials block mode changes. Resolve on the backend first.';
  if (isStale(data.fetched_at, 45000)) return 'Metadata is stale. Wait for a successful refresh before changing mode.';
  return '';
}
const USAGE_KEYS = ['A', 'B', 'claude', 'antigravity-A', 'antigravity-B'];
const AGY_KEYS = ['A', 'B'];
const AGY_EFFECT = 'Applies to new Antigravity workers. Running workers keep the previous login until they exit.';
export function localTime(value) {
  const time = typeof value === 'string' ? Date.parse(value) : NaN;
  if (!Number.isFinite(time)) return 'Unknown';
  try {
    return new Intl.DateTimeFormat(undefined, { weekday: 'short', day: '2-digit', month: 'short',
      hour: '2-digit', minute: '2-digit', hour12: false, timeZoneName: 'short' }).format(new Date(time));
  } catch { return value; }
}
function isAgy(key) { return typeof key === 'string' && key.startsWith('antigravity'); }
function validateAgy(data, expectedProfile) {
  if ((expectedProfile && data?.profile !== expectedProfile) || typeof data?.profile !== 'string' || !data.profile || typeof data.revision !== 'string' || !data.revision || !Array.isArray(data.accounts)) {
    throw new Error('Invalid Antigravity account response.');
  }
  return data;
}
function mergeUsage(previous, incoming) {
  const rows = new Map((previous?.accounts ?? []).map(row => [row.key, row]));
  for (const row of incoming.accounts) {
    const old = rows.get(row.key);
    if (!old || (Date.parse(row.fetched_at ?? incoming.fetched_at) || 0) >= (Date.parse(old.fetched_at) || 0)) rows.set(row.key, row);
  }
  return { ...previous, ...incoming, accounts: [...rows.values()] };
}
function isBackendNotFound(runtime, scope, query) {
  const missingKey = runtime.backendMissing?.get?.();
  if (missingKey && missingKey === scopeKey(scope)) return true;
  return Boolean(query?.isError && errorStatus(query.error) === 404);
}
function useScopedQuery(ctx, runtime, scope, kind, { enabled = true } = {}) {
  const interval = kind === 'usage' ? 30000 : 15000;
  const client = useQueryClient();
  const key = queryKey(scope, kind);
  const missingScope = useValue(runtime.backendMissing ?? runtime.emptyAtom);
  const backendMissing = Boolean(missingScope && missingScope === scopeKey(scope));
  const queryEnabled = allowed(scope) && Boolean(enabled) && !backendMissing;
  return useQuery({
    queryKey: queryKey(scope, kind), enabled: queryEnabled, staleTime: interval,
    refetchInterval: backendMissing ? false : interval, refetchIntervalInBackground: false,
    refetchOnWindowFocus: false, retry: false,
    // React Query settles the returned promise after queryFn completes; merge at
    // that final cache-write boundary too, not only inside queryFn.
    ...(kind === 'usage' ? { structuralSharing: mergeUsage } : {}),
    queryFn: async () => {
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      const path = kind === 'agy' ? '/antigravity/accounts' : `/${kind}`;
      let data;
      try {
        data = await ctx.rest(path, { method: 'GET', timeoutMs: kind === 'usage' ? 90000 : 30000 });
      } catch (error) {
        if ((kind === 'status' || kind === 'accounts') && errorStatus(error) === 404 && current(runtime, scope)) {
          runtime.backendMissing?.set?.(scopeKey(scope));
        }
        throw error;
      }
      assertCurrent(runtime, scope);
      if ((kind === 'status' || kind === 'accounts') && runtime.backendMissing?.get?.() === scopeKey(scope)) {
        runtime.backendMissing.set(null);
      }
      if (kind === 'status') return validateStatus(data, scope.targetProfile);
      if (kind === 'agy') return validateAgy(data, scope.targetProfile);
      if (kind === 'accounts') {
        if (!data || !Array.isArray(data.providers)) throw new Error('Invalid accounts catalog response.');
        return data;
      }
      if (!data || !Array.isArray(data.accounts)) throw new Error('Invalid usage response.');
      assertCurrent(runtime, scope);
      client.setQueryData(key, previous => mergeUsage(previous, data));
      assertCurrent(runtime, scope);
      return client.getQueryData(key);
    }
  });
}
export function errorStatus(error) {
  const direct = error?.status ?? error?.statusCode ?? error?.response?.status;
  if (typeof direct === 'number' && Number.isFinite(direct)) return direct;
  const msg = typeof error?.message === 'string' ? error.message : String(error ?? '');
  const match = msg.match(/(?:^|[^\d])(?:HTTP\s+|status\s+)?(401|403|404|409|422|500|502|503)(?:\s*:|\b)/i);
  return match ? Number(match[1]) : undefined;
}
function mutationError(error) {
  const code = errorStatus(error);
  if (code === 409) return 'Conflict: revision changed or unexpected credentials exist. Metadata refreshed; review and retry explicitly.';
  if (code === 403) return 'Mode change refused: check the backend profile and connection authorization.';
  if (code === 422) return 'Backend rejected the mode request. Refresh metadata and retry.';
  return 'Mode change failed or could not be confirmed. Refresh metadata before retrying.';
}
function isValidModeSpec(mode, strategy, primary) {
  if (strategy) return (strategy === 'fill_first' || strategy === 'round_robin') && typeof primary === 'string' && primary.length > 0;
  return typeof mode === 'string' && (MODES.includes(mode) || /^[a-z]_first$/i.test(mode) || /^pool_[a-z]$/i.test(mode));
}
function useModeMutation(ctx, runtime, scope) {
  const client = useQueryClient();
  const key = queryKey(scope, 'status');
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'mode'], retry: false,
    mutationFn: async ({ mode, strategy, primary, revision }) => {
      assertCurrent(runtime, scope);
      if (!isValidModeSpec(mode, strategy, primary)) throw new Error('Invalid mode');
      if (runtime.pending.get()) throw new Error('A mode change is already pending');
      const latest = client.getQueryData(key);
      if (blocked(scope, { data: latest }) || latest.revision !== revision) throw new Error('Metadata revision changed');
      if (latest.can_switch_mode === false || (latest.accounts?.length ?? 0) < 2) throw new Error('At least two Codex accounts are required');
      runtime.pending.set(true);
      try {
        // No await between route check and ctx.rest: the SDK captures the ambient connection at invocation.
        await verifyCurrent(runtime, scope);
        assertCurrent(runtime, scope);
        const body = strategy ? { strategy, primary, revision } : { mode, revision };
        return validateStatus(await ctx.rest('/mode', { method: 'POST', body, timeoutMs: 30000 }), scope.targetProfile);
      } finally { runtime.pending.set(false); }
    },
    onSuccess: async () => {
      if (!current(runtime, scope)) return;
      message(`Mode saved for new credential selections. ${EFFECT}`);
      // Never overwrite a newer polling response with an older mutation envelope.
      await client.invalidateQueries({ queryKey: key, exact: true });
    },
    onError: async error => {
      if (!current(runtime, scope)) return;
      message(mutationError(error));
      await client.invalidateQueries({ queryKey: key, exact: true });
    }
  });
}
function useRecoverMutation(ctx, runtime, scope) {
  const client = useQueryClient();
  const key = queryKey(scope, 'status');
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'recover'], retry: false,
    mutationFn: async () => {
      assertCurrent(runtime, scope);
      if (runtime.pending.get()) throw new Error('A change is already pending');
      runtime.pending.set(true);
      try {
        await verifyCurrent(runtime, scope);
        assertCurrent(runtime, scope);
        return validateStatus(await ctx.rest('/recover', { method: 'POST', timeoutMs: 30000 }), scope.targetProfile);
      } finally { runtime.pending.set(false); }
    },
    onSuccess: async () => {
      if (!current(runtime, scope)) return;
      message('Recovered previous routing priorities and cleared the pending recovery marker.');
      await client.invalidateQueries({ queryKey: key, exact: true });
    },
    onError: async error => {
      if (!current(runtime, scope)) return;
      const code = errorStatus(error);
      message(code === 404 ? 'No pending recovery marker found.' : 'Recovery failed; inspect accounts-limits.pending.json on the gateway host.');
      await client.invalidateQueries({ queryKey: key, exact: true });
    }
  });
}
function agyError(error) {
  const code = errorStatus(error);
  if (code === 409) return 'Switch refused: workers are running, the login check failed, or accounts changed. Nothing was changed; review and retry.';
  if (code === 403) return 'Switch refused: check the backend profile and connection authorization.';
  if (code === 404) return 'This gateway backend does not support Antigravity account switching yet (backend upgrade needed).';
  return 'Antigravity switch failed or could not be confirmed. Refresh before retrying.';
}
function useAgyMutation(ctx, runtime, scope) {
  const client = useQueryClient();
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'agy-select'], retry: false,
    mutationFn: async ({ account, revision, stopWorkers }) => {
      assertCurrent(runtime, scope);
      if (!AGY_KEYS.includes(account)) throw new Error('Invalid Antigravity account');
      if (runtime.pending.get()) throw new Error('A change is already pending');
      runtime.pending.set(true);
      try {
        await verifyCurrent(runtime, scope);
        assertCurrent(runtime, scope);
        return validateAgy(await ctx.rest('/antigravity/select', { method: 'POST', body: { account, revision, stop_workers: Boolean(stopWorkers) }, timeoutMs: 90000 }), scope.targetProfile);
      } finally { runtime.pending.set(false); }
    },
    onSuccess: async result => {
      if (!current(runtime, scope)) return;
      message(`Antigravity ${result.active} is now the live account${result.stopped_workers ? ` (${result.stopped_workers} worker(s) stopped)` : ''}. ${AGY_EFFECT}`);
      await client.invalidateQueries({ queryKey: queryKey(scope, 'agy'), exact: true });
      await client.invalidateQueries({ queryKey: queryKey(scope, 'usage'), exact: true });
    },
    onError: async error => {
      if (!current(runtime, scope)) return;
      message(agyError(error));
      await client.invalidateQueries({ queryKey: queryKey(scope, 'agy'), exact: true });
    }
  });
}
function useAgyModeMutation(ctx, runtime, scope) {
  const client = useQueryClient();
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'agy-mode'], retry: false,
    mutationFn: async ({ mode, revision, stopWorkers }) => {
      assertCurrent(runtime, scope);
      if (!MODES.includes(mode)) throw new Error('Invalid Antigravity mode');
      if (runtime.pending.get()) throw new Error('A change is already pending');
      runtime.pending.set(true);
      try {
        await verifyCurrent(runtime, scope);
        assertCurrent(runtime, scope);
        return validateAgy(await ctx.rest('/antigravity/mode', { method: 'POST', body: { mode, revision, stop_workers: Boolean(stopWorkers) }, timeoutMs: 90000 }), scope.targetProfile);
      } finally { runtime.pending.set(false); }
    },
    onSuccess: async result => {
      if (!current(runtime, scope)) return;
      message(`Antigravity mode set to ${modeLabel(result.mode)}. ${AGY_EFFECT}`);
      await client.invalidateQueries({ queryKey: queryKey(scope, 'agy'), exact: true });
      if (result.live_swapped) await client.invalidateQueries({ queryKey: queryKey(scope, 'usage'), exact: true });
    },
    onError: async error => {
      if (!current(runtime, scope)) return;
      message(agyError(error));
      await client.invalidateQueries({ queryKey: queryKey(scope, 'agy'), exact: true });
    }
  });
}
function useSessionBindingMutation(ctx, runtime, scope) {
  const client = useQueryClient();
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'session-binding'], retry: false,
    mutationFn: async ({ sessionId, storedSessionId, provider, account }) => {
      assertCurrent(runtime, scope);
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      return await ctx.rest('/session-binding', {
        method: 'POST',
        body: {
          session_id: sessionId || null,
          stored_session_id: storedSessionId || null,
          provider,
          account: account || null
        },
        timeoutMs: 15000
      });
    },
    onSuccess: async (_res, vars) => {
      if (!current(runtime, scope)) return;
      message(vars.account
        ? `Pinned this chat to ${shortProviderTag(vars.provider)} ${vars.account} (auto-failover enabled).`
        : `Reset this chat to Auto (${shortProviderTag(vars.provider)} pool).`);
      await client.invalidateQueries({ queryKey: queryKey(scope, 'accounts'), exact: true });
    },
    onError: async () => {
      if (!current(runtime, scope)) return;
      message('Could not update per-chat account pin. Refresh and try again.');
      await client.invalidateQueries({ queryKey: queryKey(scope, 'accounts'), exact: true });
    }
  });
}
function usePoolRatioMutation(ctx, runtime, scope) {
  const client = useQueryClient();
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'pool-ratio'], retry: false,
    mutationFn: async ({ provider, primaryPct }) => {
      assertCurrent(runtime, scope);
      const p = Math.round(Number(primaryPct));
      if (!Number.isFinite(p) || p < 5 || p > 95) throw new Error('Primary percentage must be between 5 and 95.');
      if (runtime.pending.get()) throw new Error('A change is already pending');
      runtime.pending.set(true);
      try {
        await verifyCurrent(runtime, scope);
        assertCurrent(runtime, scope);
        return await ctx.rest('/pool/ratio', {
          method: 'POST',
          body: { provider, primary_pct: p, secondary_pct: 100 - p },
          timeoutMs: 15000
        });
      } finally { runtime.pending.set(false); }
    },
    onSuccess: async result => {
      if (!current(runtime, scope)) return;
      const ratioStr = formatRatio(result?.pool_ratio);
      message(`Weighted pool ratio updated to ${ratioStr} (primary/secondary). ${EFFECT}`);
      await Promise.all([
        client.invalidateQueries({ queryKey: queryKey(scope, 'status'), exact: true }),
        client.invalidateQueries({ queryKey: queryKey(scope, 'agy'), exact: true }),
        client.invalidateQueries({ queryKey: queryKey(scope, 'accounts'), exact: true })
      ]);
    },
    onError: async error => {
      if (!current(runtime, scope)) return;
      message(error?.message || 'Could not update weighted pool ratio.');
    }
  });
}
export function formatIsoDateLocal(d) {
  const dt = d instanceof Date ? d : new Date();
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, '0');
  const day = String(dt.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}
export function validIsoDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(String(value ?? ''))) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}
export function defaultCustomRange(now = new Date()) {
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const start = new Date(end.getTime());
  start.setDate(start.getDate() - 29);
  return { startDate: formatIsoDateLocal(start), endDate: formatIsoDateLocal(end) };
}
export function analyticsWindowLabel(w, startDate = '', endDate = '') {
  if (w === 'ytd') return 'YTD';
  if (w === 'custom') return startDate && endDate ? `${startDate} → ${endDate}` : 'Custom';
  return String(w || '30d');
}
export function buildAnalyticsQueryString({ window = '30d', startDate = '', endDate = '', source = '', provider = '', account = '', tz = 'UTC', refresh = false, format = '' } = {}) {
  const parts = [`window=${encodeURIComponent(window)}`, `tz=${encodeURIComponent(tz)}`];
  if (window === 'custom' && startDate && endDate) {
    parts.push(`start_date=${encodeURIComponent(startDate)}`);
    parts.push(`end_date=${encodeURIComponent(endDate)}`);
  }
  if (account && provider) {
    parts.push(`account=${encodeURIComponent(account)}`);
    parts.push(`provider=${encodeURIComponent(provider)}`);
    parts.push('source=hermes');
  } else {
    if (source) parts.push(`source=${encodeURIComponent(source)}`);
    if (provider) parts.push(`provider=${encodeURIComponent(provider)}`);
  }
  if (refresh) parts.push('refresh=true');
  if (format) parts.push(`format=${encodeURIComponent(format)}`);
  return parts.join('&');
}
export function decodeBase64Utf8(b64) {
  const clean = String(b64 ?? '').replace(/[^A-Za-z0-9+/=]/g, '');
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/';
  const bytes = [];
  for (let i = 0; i < clean.length; i += 4) {
    const c1 = alphabet.indexOf(clean[i]);
    const c2 = alphabet.indexOf(clean[i + 1]);
    const c3 = clean[i + 2] === '=' ? -1 : alphabet.indexOf(clean[i + 2]);
    const c4 = clean[i + 3] === '=' ? -1 : alphabet.indexOf(clean[i + 3]);
    if (c1 < 0 || c2 < 0) break;
    bytes.push((c1 << 2) | (c2 >> 4));
    if (c3 >= 0) bytes.push(((c2 & 15) << 4) | (c3 >> 2));
    if (c4 >= 0) bytes.push(((c3 & 3) << 6) | c4);
  }
  let out = '';
  for (let i = 0; i < bytes.length; ) {
    const b = bytes[i++];
    if (b < 0x80) out += String.fromCharCode(b);
    else if ((b & 0xe0) === 0xc0 && i < bytes.length) out += String.fromCharCode(((b & 0x1f) << 6) | (bytes[i++] & 0x3f));
    else if ((b & 0xf0) === 0xe0 && i + 1 < bytes.length) out += String.fromCharCode(((b & 0x0f) << 12) | ((bytes[i++] & 0x3f) << 6) | (bytes[i++] & 0x3f));
    else if ((b & 0xf8) === 0xf0 && i + 2 < bytes.length) {
      const cp = ((b & 0x07) << 18) | ((bytes[i++] & 0x3f) << 12) | ((bytes[i++] & 0x3f) << 6) | (bytes[i++] & 0x3f);
      const u = cp - 0x10000;
      out += String.fromCharCode(0xd800 + (u >> 10), 0xdc00 + (u & 0x3ff));
    } else out += '\ufffd';
  }
  return out;
}
function formatDeltaText(currentVal, prevVal, fmt) {
  const cur = Number(currentVal ?? 0), prev = Number(prevVal ?? 0);
  if (!Number.isFinite(cur) || !Number.isFinite(prev)) return '—';
  const diff = cur - prev;
  const sign = diff > 0 ? '+' : diff < 0 ? '-' : '';
  const absFormatted = fmt(Math.abs(diff));
  if (prev > 0) {
    const pct = ((diff / prev) * 100).toFixed(1);
    return `${sign}${absFormatted} (${diff > 0 ? '+' : ''}${pct}%)`;
  }
  return diff === 0 ? `${fmt(0)} (0.0%)` : `${sign}${absFormatted}`;
}
function useAnalyticsSummaryQuery(ctx, runtime, scope, { window = '30d', startDate = '', endDate = '', source = '', provider = '', account = '', revision = 0, enabled = false } = {}) {
  const missingScope = useValue(runtime.backendMissing ?? runtime.emptyAtom);
  const backendMissing = Boolean(missingScope && missingScope === scopeKey(scope));
  const tz = detectLocalTimeZone();
  const isCustom = window === 'custom';
  const customValid = !isCustom || (validIsoDate(startDate) && validIsoDate(endDate) && startDate <= endDate);
  const queryEnabled = allowed(scope) && Boolean(enabled) && !backendMissing && customValid;
  const effAccount = account && provider ? account : '';
  const effSource = effAccount ? 'hermes' : source;
  return useQuery({
    queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-summary', revision, window, isCustom ? startDate : '', isCustom ? endDate : '', effSource || 'all', provider || 'all', effAccount || 'all', tz],
    enabled: queryEnabled,
    staleTime: 0, gcTime: 0, refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    retry: false,
    queryFn: async () => {
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      const qs = buildAnalyticsQueryString({ window, startDate, endDate, source: effSource, provider, account: effAccount, tz });
      const data = await ctx.rest(`/analytics/summary?${qs}`, { method: 'GET', timeoutMs: 90000 });
      assertCurrent(runtime, scope);
      if (!data || (!data.totals && data.account_attribution !== 'unavailable')) throw new Error('Invalid analytics response.');
      return data;
    }
  });
}
function useAnalyticsAccountsQuery(ctx, runtime, scope, { enabled = false, expectedProfile = '' } = {}) {
  const missingScope = useValue(runtime.backendMissing ?? runtime.emptyAtom);
  const backendMissing = Boolean(missingScope && missingScope === scopeKey(scope));
  return useQuery({
    queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-accounts'],
    enabled: allowed(scope) && Boolean(enabled) && !backendMissing,
    staleTime: 0, gcTime: 0, refetchOnMount: 'always',
    refetchOnWindowFocus: false,
    retry: false,
    queryFn: async () => {
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      const data = await ctx.rest('/analytics/accounts', { method: 'GET', timeoutMs: 30000 });
      assertCurrent(runtime, scope);
      if (!data || !Array.isArray(data.accounts) || typeof data.active_profile !== 'string') {
        throw new Error('Invalid analytics accounts response.');
      }
      const target = expectedProfile || scope.targetProfile || scope.profile;
      if (target && data.active_profile !== target) throw new Error('Active profile mismatch.');
      return {
        active_profile: data.active_profile,
        accounts: data.accounts.filter(a => a && typeof a.id === 'string' && a.id && typeof a.provider === 'string' && a.provider)
      };
    }
  });
}
function useAnalyticsConfigQuery(ctx, runtime, scope, { enabled = false } = {}) {
  const missingScope = useValue(runtime.backendMissing ?? runtime.emptyAtom);
  const backendMissing = Boolean(missingScope && missingScope === scopeKey(scope));
  return useQuery({
    queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-config'],
    enabled: allowed(scope) && Boolean(enabled) && !backendMissing,
    staleTime: 0, gcTime: 0, refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    retry: false,
    queryFn: async () => {
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      return await ctx.rest('/analytics/config', { method: 'GET', timeoutMs: 30000 });
    }
  });
}
function useAnalyticsConfigMutation(ctx, runtime, scope, { onStart, onDone, onFail } = {}) {
  const client = useQueryClient();
  const message = text => { if (current(runtime, scope)) runtime.message.set({ key: scopeKey(scope), text }); };
  return useMutation({
    mutationKey: ['accounts-limits', scopeKey(scope), 'analytics-config-save'], retry: false,
    mutationFn: async patchDoc => {
      assertCurrent(runtime, scope);
      onStart?.();
      client.removeQueries?.({ queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-summary'] });
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      return await ctx.rest('/analytics/config', { method: 'POST', body: patchDoc, timeoutMs: 30000 });
    },
    onSuccess: async () => {
      if (!current(runtime, scope)) return;
      onDone?.();
      message('Analytics settings saved.');
      client.removeQueries?.({ queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-summary'] });
      await client.invalidateQueries({ queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-config'] });
      await client.invalidateQueries({ queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-accounts'] });
      await client.invalidateQueries({ queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-summary'] });
    },
    onError: async () => {
      if (!current(runtime, scope)) return;
      onFail?.('Settings were not saved. Retry or reload; previous totals are hidden.');
      message('Could not save analytics settings. Check inputs and retry.');
    }
  });
}
const CSS = `
/* === SHARED_AL_CSS_START === */
.al-page{padding:28px 32px 40px;max-width:1180px;margin:0 auto;color:var(--ui-text-primary,var(--foreground,inherit));font-size:13px;line-height:1.45;box-sizing:border-box}
.al-page *{box-sizing:border-box}
.al-top{display:flex;align-items:flex-start;justify-content:space-between;gap:16px;flex-wrap:wrap;margin-bottom:20px}
.al-h1{font-size:22px;font-weight:650;margin:0 0 4px;letter-spacing:-.01em}
.al-muted{color:var(--ui-text-secondary,var(--muted-foreground,#888))}
.al-faint{color:var(--ui-text-tertiary,var(--ui-text-secondary,var(--muted-foreground,#888)));font-size:12px}
.al-summary{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:10px;margin-bottom:24px}
.al-pill{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;padding:12px 14px;display:flex;align-items:center;gap:12px;background:var(--ui-bg-elevated,var(--card,transparent))}
.al-pill-k{font-size:11px;text-transform:uppercase;letter-spacing:.06em;color:var(--ui-text-secondary,var(--muted-foreground,#888))}
.al-pill-v{font-weight:600;font-size:14px}
.al-section{margin-top:28px}
.al-section-head{display:flex;align-items:flex-end;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.al-h2{font-size:15px;font-weight:650;margin:0}
.al-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px}
.al-card{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:14px;padding:16px;display:flex;flex-direction:column;gap:14px;background:var(--ui-bg-elevated,var(--card,transparent));transition:border-color .15s,box-shadow .15s}
.al-card.al-on{border-color:var(--ui-green,#16a34a);box-shadow:inset 0 0 0 1px var(--ui-green,#16a34a)}
.al-card-head{display:flex;align-items:center;gap:12px}
.al-avatar{width:36px;height:36px;border-radius:10px;display:grid;place-items:center;font-weight:700;font-size:15px;flex:none;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));color:var(--ui-text-secondary,var(--muted-foreground,#888))}
.al-on .al-avatar{color:var(--ui-green,#16a34a);border-color:var(--ui-green,#16a34a);background:color-mix(in srgb,var(--ui-green,#16a34a) 14%,transparent)}
.al-title{font-weight:600;font-size:14px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-grow{flex:1;min-width:0}
.al-badges{display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end}
.al-badge{font-size:11px;font-weight:600;padding:3px 8px;border-radius:999px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));color:var(--ui-text-secondary,var(--muted-foreground,#888));white-space:nowrap;display:inline-flex;align-items:center}
.al-badge.al-green{color:var(--ui-green,#16a34a);border-color:color-mix(in srgb,var(--ui-green,#16a34a) 45%,transparent);background:color-mix(in srgb,var(--ui-green,#16a34a) 12%,transparent)}
.al-badge.al-yellow{color:var(--ui-yellow,#d97706);border-color:color-mix(in srgb,var(--ui-yellow,#d97706) 45%,transparent);background:color-mix(in srgb,var(--ui-yellow,#d97706) 12%,transparent)}
.al-badge.al-red{color:var(--ui-red,#dc2626);border-color:color-mix(in srgb,var(--ui-red,#dc2626) 45%,transparent);background:color-mix(in srgb,var(--ui-red,#dc2626) 12%,transparent)}
.al-badge.al-accent{color:var(--ui-accent,var(--primary,#3b82f6));border-color:color-mix(in srgb,var(--ui-accent,var(--primary,#3b82f6)) 45%,transparent)}
.al-dot{width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:6px;background:var(--ui-green,#16a34a);box-shadow:0 0 0 3px color-mix(in srgb,var(--ui-green,#16a34a) 25%,transparent)}
.al-meters{display:flex;flex-direction:column;gap:12px}
.al-meter-head{display:flex;justify-content:space-between;gap:8px;margin-bottom:6px}
.al-meter-name{font-weight:500}
.al-meter-val{font-weight:650;font-variant-numeric:tabular-nums}
.al-track{height:8px;border-radius:999px;background:color-mix(in srgb,var(--ui-text-secondary,var(--muted-foreground,#888)) 18%,transparent);overflow:hidden}
.al-fill{height:100%;border-radius:999px;transition:width .4s ease}
.al-fill.al-green{background:var(--ui-green,#16a34a)}.al-fill.al-yellow{background:var(--ui-yellow,#d97706)}.al-fill.al-red{background:var(--ui-red,#dc2626)}
.al-meter-sub{margin-top:5px;font-size:11.5px;color:var(--ui-text-secondary,var(--muted-foreground,#888));font-variant-numeric:tabular-nums}
.al-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;border-top:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));padding-top:10px}
.al-actions{display:flex;gap:6px;flex-wrap:wrap}
.al-btn{font:inherit;font-size:12px;font-weight:550;padding:6px 12px;border-radius:8px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));background:transparent;color:var(--ui-text-primary,var(--foreground,inherit));cursor:pointer;transition:background .12s,border-color .12s}
.al-btn:hover:not(:disabled){background:var(--ui-control-hover-background,var(--accent,color-mix(in srgb,var(--ui-text-secondary,#888) 12%,transparent)))}
.al-btn:focus-visible,.al-tab:focus-visible,.al-input:focus-visible,.al-select:focus-visible,.al-dd-trigger:focus-visible,.al-dd-item:focus-visible{outline:2px solid var(--ui-accent,var(--primary,#3b82f6));outline-offset:1px}
.al-btn:disabled{opacity:.5;cursor:default}
.al-btn.al-primary{border-color:var(--ui-accent,var(--primary,#3b82f6));color:var(--ui-accent,var(--primary,#3b82f6));background:color-mix(in srgb,var(--ui-accent,var(--primary,#3b82f6)) 10%,transparent)}
.al-btn.al-primary:hover:not(:disabled){background:color-mix(in srgb,var(--ui-accent,var(--primary,#3b82f6)) 20%,transparent)}
.al-btn.al-selected{border-color:var(--ui-green,#16a34a);color:var(--ui-green,#16a34a);background:color-mix(in srgb,var(--ui-green,#16a34a) 12%,transparent)}
.al-btn.al-ghost{border-color:transparent;color:var(--ui-text-secondary,var(--muted-foreground,#888));padding:6px 8px}
.al-seg{display:inline-flex;flex-wrap:wrap;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:10px;padding:3px;gap:3px}
.al-seg .al-btn{border-color:transparent}
.al-panel{border:1px dashed var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;padding:12px 14px;display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-top:14px}
.al-banner{border-radius:10px;padding:10px 14px;margin:0 0 12px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)))}
.al-banner.al-info{border-color:color-mix(in srgb,var(--ui-accent,var(--primary,#3b82f6)) 45%,transparent);background:color-mix(in srgb,var(--ui-accent,var(--primary,#3b82f6)) 8%,transparent)}
.al-banner.al-warn{border-color:color-mix(in srgb,var(--ui-yellow,#d97706) 50%,transparent);background:color-mix(in srgb,var(--ui-yellow,#d97706) 8%,transparent)}
.al-banner.al-bad{border-color:color-mix(in srgb,var(--ui-red,#dc2626) 50%,transparent);background:color-mix(in srgb,var(--ui-red,#dc2626) 8%,transparent)}
.al-details{font-size:11.5px;color:var(--ui-text-secondary,var(--muted-foreground,#888));display:grid;gap:2px;word-break:break-all}
.al-check{display:flex;gap:8px;align-items:center;margin-top:8px;cursor:pointer}
.al-tabs{display:inline-flex;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:10px;padding:3px;gap:3px;margin-bottom:16px;background:var(--ui-bg-secondary,var(--card,transparent))}
.al-tab{font:inherit;font-size:12.5px;font-weight:550;padding:6px 14px;border-radius:7px;border:1px solid transparent;background:transparent;color:var(--ui-text-secondary,var(--muted-foreground,#888));cursor:pointer;transition:background .12s,color .12s,border-color .12s}
.al-tab:hover{color:var(--ui-text-primary,var(--foreground,inherit))}
.al-tab.al-active{background:var(--ui-bg-elevated,var(--ui-bg-primary,var(--background,transparent)));color:var(--ui-text-primary,var(--foreground,inherit));border-color:var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));font-weight:600}
.al-ratio-bar{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:10px;padding-top:10px;border-top:1px dashed var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));width:100%}
.al-ratio-custom{display:inline-flex;align-items:center;gap:6px}
.al-input{font:inherit;font-size:12px;padding:5px 8px;border-radius:7px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));background:var(--ui-bg-primary,var(--background,transparent));color:var(--ui-text-primary,var(--foreground,inherit));min-width:0}
.al-input-sm{width:62px;text-align:center;font-variant-numeric:tabular-nums}
.al-select{font:inherit;font-size:12px;padding:5px 8px;border-radius:7px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));background:var(--ui-bg-primary,var(--background,transparent));color:var(--ui-text-primary,var(--foreground,inherit))}
.al-toolbar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:14px}
.al-filter-bar{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:10px 14px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;background:var(--ui-bg-secondary,var(--card,transparent));margin-bottom:14px}
.al-dd{position:relative;display:inline-block;max-width:100%}
.al-dd-trigger{display:inline-flex;align-items:center;justify-content:space-between;gap:8px;font:inherit;font-size:12px;font-weight:550;padding:6px 10px;border-radius:8px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));background:var(--ui-bg-elevated,var(--card,Canvas));color:var(--ui-text-primary,var(--foreground,CanvasText));cursor:pointer;max-width:100%;min-width:0;transition:background .12s,border-color .12s}
.al-dd-trigger:hover:not(:disabled){background:var(--ui-control-hover-background,var(--accent,color-mix(in srgb,CanvasText 10%,Canvas)))}
.al-dd-trigger.al-selected{border-color:var(--ui-accent,var(--primary,#2563eb));color:var(--ui-accent,var(--primary,#2563eb));background:color-mix(in srgb,var(--ui-accent,var(--primary,#2563eb)) 10%,Canvas)}
.al-dd-trigger:disabled{opacity:.5;cursor:default}
.al-dd-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:240px}
.al-dd-chev{font-size:10px;color:var(--ui-text-secondary,var(--muted-foreground,color-mix(in srgb,CanvasText 68%,Canvas)));flex:none}
.al-dd-panel{position:absolute;top:calc(100% + 6px);left:0;z-index:40;min-width:250px;max-width:min(360px,90vw);max-height:340px;overflow-y:auto;padding:8px;border-radius:12px;border:1px solid var(--ui-stroke-secondary,var(--border,color-mix(in srgb,CanvasText 22%,Canvas)));background:var(--ui-bg-elevated,var(--card,var(--ui-bg-primary,Canvas)));color:var(--ui-text-primary,var(--foreground,CanvasText));box-shadow:0 10px 28px rgba(0,0,0,.22);display:flex;flex-direction:column;gap:4px}
.al-dd-panel .al-faint{color:var(--ui-text-secondary,var(--muted-foreground,color-mix(in srgb,CanvasText 68%,Canvas)))}
.al-dd-panel .al-btn{color:var(--ui-text-primary,var(--foreground,CanvasText))}
.al-dd-panel .al-btn.al-ghost{color:var(--ui-text-secondary,var(--muted-foreground,color-mix(in srgb,CanvasText 72%,Canvas)))}
.al-dd-panel .al-btn.al-primary{border-color:var(--ui-accent,var(--primary,#2563eb));color:var(--ui-accent,var(--primary,#2563eb));background:color-mix(in srgb,var(--ui-accent,var(--primary,#2563eb)) 12%,transparent)}
.al-dd-group{padding:6px 6px 2px;font-size:10.5px;font-weight:650;text-transform:uppercase;letter-spacing:.05em;color:var(--ui-text-secondary,var(--muted-foreground,color-mix(in srgb,CanvasText 68%,Canvas)))}
.al-dd-sep{height:1px;background:var(--ui-stroke-secondary,var(--border,color-mix(in srgb,CanvasText 20%,Canvas)));margin:4px 0}
.al-dd-item{width:100%;text-align:left;font:inherit;font-size:12px;padding:6px 8px;border-radius:7px;border:1px solid transparent;background:transparent;color:var(--ui-text-primary,var(--foreground,CanvasText));cursor:pointer;display:flex;align-items:center;justify-content:space-between;gap:8px}
.al-dd-item:hover:not(:disabled){background:var(--ui-control-hover-background,var(--accent,color-mix(in srgb,CanvasText 10%,Canvas)))}
.al-dd-item.al-selected{border-color:color-mix(in srgb,var(--ui-accent,var(--primary,#2563eb)) 45%,transparent);background:color-mix(in srgb,var(--ui-accent,var(--primary,#2563eb)) 12%,transparent);color:var(--ui-text-primary,var(--foreground,CanvasText));font-weight:600}
.al-dd-item:disabled{opacity:.5;cursor:default}
.al-dd-check{display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:7px;font-size:12px;color:var(--ui-text-primary,var(--foreground,CanvasText));cursor:pointer}
.al-dd-check:hover{background:var(--ui-control-hover-background,var(--accent,color-mix(in srgb,CanvasText 10%,Canvas)))}
.al-dd-actions{display:flex;align-items:center;justify-content:flex-end;gap:6px;padding-top:6px;margin-top:4px;border-top:1px solid var(--ui-stroke-secondary,var(--border,color-mix(in srgb,CanvasText 20%,Canvas)));color:var(--ui-text-primary,var(--foreground,CanvasText))}
.al-kpi-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-bottom:16px}
.al-kpi{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;padding:12px 14px;background:var(--ui-bg-elevated,var(--card,transparent))}
.al-kpi-k{font-size:11px;text-transform:uppercase;letter-spacing:.05em;color:var(--ui-text-secondary,var(--muted-foreground,#888));margin-bottom:4px}
.al-kpi-v{font-size:20px;font-weight:700;font-variant-numeric:tabular-nums;line-height:1.2}
.al-kpi-sub{font-size:11.5px;color:var(--ui-text-secondary,var(--muted-foreground,#888));margin-top:4px;font-variant-numeric:tabular-nums}
.al-chart-card{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:14px;padding:16px;background:var(--ui-bg-elevated,var(--card,transparent));margin-bottom:16px}
.al-chart{display:flex;align-items:flex-end;gap:3px;height:150px;padding:8px 0 4px;border-bottom:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)))}
.al-chart-col{flex:1;min-width:2px;height:100%;display:flex;align-items:flex-end}
.al-chart-bar{width:100%;min-height:2px;border-radius:3px 3px 0 0;background:var(--ui-accent,var(--primary,#3b82f6));opacity:.85;transition:opacity .12s,height .25s ease}
.al-chart-col:hover .al-chart-bar{opacity:1}
.al-chart-axis{display:flex;justify-content:space-between;margin-top:6px;font-size:11px;color:var(--ui-text-secondary,var(--muted-foreground,#888));font-variant-numeric:tabular-nums}
.al-source-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(175px,1fr));gap:10px;margin-bottom:16px}
.al-source-card{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:10px;padding:10px 12px;background:var(--ui-bg-elevated,var(--card,transparent));cursor:pointer;text-align:left;font:inherit;color:inherit;transition:border-color .12s}
.al-source-card.al-active{border-color:var(--ui-accent,var(--primary,#3b82f6));background:color-mix(in srgb,var(--ui-accent,var(--primary,#3b82f6)) 8%,transparent)}
.al-table-wrap{overflow-x:auto;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;background:var(--ui-bg-elevated,var(--card,transparent));margin-bottom:16px}
.al-table{width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums}
.al-table th{text-align:left;padding:9px 12px;font-size:11px;text-transform:uppercase;letter-spacing:.04em;color:var(--ui-text-secondary,var(--muted-foreground,#888));border-bottom:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));white-space:nowrap}
.al-table td{padding:8px 12px;border-bottom:1px solid color-mix(in srgb,var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25))) 55%,transparent);white-space:nowrap}
.al-table tr:last-child td{border-bottom:none}
.al-num{text-align:right}
.al-settings-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;margin-top:12px}
.al-settings-box{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;padding:14px;background:var(--ui-bg-elevated,var(--card,transparent));display:flex;flex-direction:column;gap:10px}
.al-export-box{border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));border-radius:12px;padding:14px;background:var(--ui-bg-elevated,var(--card,transparent));display:flex;flex-direction:column;gap:8px;margin-bottom:16px}
.al-textarea{width:100%;min-height:92px;font-family:monospace;font-size:11.5px;padding:8px;border-radius:8px;border:1px solid var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25)));background:var(--ui-bg-primary,var(--background,transparent));color:var(--ui-text-primary,var(--foreground,inherit));resize:vertical}
.al-acct-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 0;border-top:1px solid color-mix(in srgb,var(--ui-stroke-secondary,var(--border,rgba(128,128,128,.25))) 60%,transparent)}
.al-acct-row:first-of-type{border-top:none}
.al-sched{display:flex;flex-wrap:wrap;align-items:center;gap:4px;margin-top:8px}
.al-sched-dot{width:14px;height:14px;border-radius:4px;font-size:9.5px;display:inline-flex;align-items:center;justify-content:center;font-weight:700}
.al-sched-dot.p0{background:var(--ui-accent,var(--primary,#3b82f6));color:#fff}
.al-sched-dot.p1{background:color-mix(in srgb,var(--ui-text-secondary,var(--muted-foreground,#888)) 28%,transparent);color:var(--ui-text-primary,var(--foreground,inherit))}
.al-row{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.al-footer{margin-top:32px;font-size:11.5px;color:var(--ui-text-secondary,var(--muted-foreground,#888))}
@media (max-width:640px){.al-page{padding:16px 14px 32px}.al-grid{grid-template-columns:1fr}.al-kpi-grid{grid-template-columns:repeat(auto-fit,minmax(145px,1fr))}.al-dd-label{max-width:170px}.al-dd-panel{left:0;right:auto;max-width:calc(100vw - 28px)}}
/* === SHARED_AL_CSS_END === */
`;
function durationLabel(ms) {
  const minutes = Math.max(0, Math.round(ms / 60000));
  const d = Math.floor(minutes / 1440), h = Math.floor((minutes % 1440) / 60), m = minutes % 60;
  if (d) return `${d}d ${h}h`;
  if (h) return `${h}h ${m}m`;
  return `${m}m`;
}
export function resetLabel(value, now = Date.now()) {
  const time = typeof value === 'string' ? Date.parse(value) : NaN;
  if (!Number.isFinite(time)) return 'reset time Unknown';
  return time <= now ? `reset due (${localTime(value)})` : `resets in ${durationLabel(time - now)} · ${localTime(value)}`;
}
export function estimatedLimitLabel(estimatedAt, resetsAt, now = Date.now()) {
  const est = typeof estimatedAt === 'string' ? Date.parse(estimatedAt) : NaN;
  if (!Number.isFinite(est)) return '';
  const reset = typeof resetsAt === 'string' ? Date.parse(resetsAt) : NaN;
  if (Number.isFinite(reset) && est >= reset) return '';
  return est <= now
    ? `Linear pace est.: limit imminent (${localTime(estimatedAt)})`
    : `Linear pace est.: limit in ${durationLabel(est - now)} · ${localTime(estimatedAt)}`;
}
function agoLabel(value, now = Date.now()) {
  const time = typeof value === 'string' ? Date.parse(value) : NaN;
  if (!Number.isFinite(time)) return 'Unknown';
  const seconds = Math.max(0, Math.round((now - time) / 1000));
  return seconds < 60 ? `${seconds}s ago` : `${durationLabel(seconds * 1000)} ago`;
}
function tone(left) { return left > 40 ? 'al-green' : left > 15 ? 'al-yellow' : 'al-red'; }
function windowName(window, agy) {
  const label = String(window?.label ?? 'Limit');
  if (agy) return `${/^Gemini/.test(label) ? 'Gemini' : 'Claude & GPT'} · ${/Five Hour/.test(label) ? '5-hour' : 'Weekly'}`;
  return label === 'Session' ? '5-hour session' : label;
}
function Meter({ window, agy, owner }) {
  const used = percent(window.used_percent);
  const reportedLeft = agy ? percent(window.remaining_percent) : null;
  const left = used === null ? null : Math.round(reportedLeft ?? (100 - used));
  const name = windowName(window, agy);
  const pace = estimatedLimitLabel(window.estimated_limit_at, window.resets_at);
  return jsxs('div', { children: [
    jsxs('div', { className: 'al-meter-head', children: [
      jsx('span', { className: 'al-meter-name', children: name }),
      jsx('span', { className: 'al-meter-val', children: left === null ? 'Unknown' : `${left}% left` })
    ] }),
    left === null ? null : jsx('div', { className: 'al-track', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100,
      'aria-valuenow': left, 'aria-label': `${owner} ${name} remaining`,
      children: jsx('div', { className: `al-fill ${tone(left)}`, style: { width: `${left}%` } }) }),
    jsx('div', { className: 'al-meter-sub', children: `${used === null ? 'Usage Unknown' : `${Math.round(used)}% used`} · ${resetLabel(window.resets_at)}` }),
    pace ? jsx('div', { className: 'al-meter-sub', 'data-estimated-limit-at': window.estimated_limit_at, children: pace }) : null
  ] });
}
function UsageBlock({ usageKey, account, controls, agy }) {
  const detail = controls.details?.[usageKey];
  const expanded = Boolean(controls.expanded?.[usageKey]);
  const stale = isStale(account?.fetched_at, 120000);
  const owner = account?.label ?? usageKey;
  return jsxs('div', { className: 'al-meters', children: [
    !account ? jsx('div', { className: 'al-muted', role: 'status', children: 'Loading usage…' })
      : account.available ? ((account.windows ?? []).length ? (account.windows ?? []).map((window, index) => jsx(Meter, { window, agy, owner }, `${window.label}-${index}`))
        : jsx('div', { className: 'al-muted', children: 'No limit windows reported.' }))
      : jsx('div', { className: 'al-banner al-warn', children: `Unavailable: ${account.unavailable_reason ?? 'No provider usage available'}` }),
    detail?.loading ? jsx('div', { role: 'status', className: 'al-faint', children: 'Refreshing usage…' }) : null,
    detail?.error ? jsx('div', { role: 'alert', className: 'al-banner al-bad', children: 'Refresh failed; showing last known usage.' }) : null,
    jsxs('div', { className: 'al-foot', children: [
      jsx('span', { className: 'al-faint', children: `Updated ${agoLabel(account?.fetched_at)}${stale ? ' · stale' : ''}${account?.cache_age_seconds != null ? ` · cache age ${Math.round(account.cache_age_seconds)}s` : ''}${account?.refresh_coalesced ? ' · refresh coalesced' : ''}` }),
      jsxs('div', { className: 'al-actions', children: [
        jsx('button', { type: 'button', className: 'al-btn al-ghost', 'data-refresh': usageKey, title: `Refresh ${usageKey} usage`,
          disabled: Boolean(detail?.loading), onClick: () => controls.refresh(usageKey), children: detail?.loading ? 'Refreshing…' : '↻ Refresh' }),
        jsx('button', { type: 'button', className: 'al-btn al-ghost', 'data-more': usageKey,
          onClick: () => { controls.toggle(usageKey); return controls.refresh(usageKey); }, children: expanded ? 'Hide details' : 'Details' })
      ] })
    ] }),
    expanded ? jsxs('div', { className: 'al-details', children: [
      jsx('span', { children: `Last updated: ${account?.fetched_at ?? 'Unknown'} · Cache age: ${account?.cache_age_seconds ?? 'Unknown'} seconds${account?.refresh_coalesced ? ' · refresh coalesced' : ''}` }),
      jsx('span', { children: agy ? 'Google account subscription quota; not AI Studio/API billing.' : `Plan: ${account?.plan ?? 'Unknown'}` }),
      ...((account?.details ?? []).map((line, index) => jsx('span', { children: String(line) }, `det-${index}`))),
      ...((account?.windows ?? []).map((window, index) => jsx('span', { children: `${window.label}: resets ${window.resets_at ?? 'Unknown'} (scope ${window.scope ?? 'Unknown'})` }, `d-${index}`)))
    ] }) : null
  ] });
}
function Badge({ tone: kind, children, dot }) {
  return jsxs('span', { className: `al-badge ${kind ? `al-${kind}` : ''}`, children: [dot ? jsx('span', { className: 'al-dot' }) : null, children] });
}
function AccountCard({ letter, title, subtitle, on, badges, usage, action }) {
  return jsxs('article', { className: `al-card${on ? ' al-on' : ''}`, children: [
    jsxs('div', { className: 'al-card-head', children: [
      jsx('div', { className: 'al-avatar', children: letter }),
      jsxs('div', { className: 'al-grow', children: [
        jsx('div', { className: 'al-title', children: title }),
        subtitle ? jsx('div', { className: 'al-faint', children: subtitle }) : null
      ] }),
      jsx('div', { className: 'al-badges', children: badges })
    ] }),
    action ?? null,
    usage
  ] });
}
export function exhausted(usage) {
  return Boolean(usage?.available && (usage.windows ?? []).some(w => percent(w.used_percent) !== null && w.used_percent >= 100));
}
export function codexRoles(data, now = Date.now(), spent = new Set()) {
  const roles = {};
  const accounts = Array.isArray(data?.accounts) ? data.accounts : [];
  const blockedAccount = a => spent.has(a.key) || (a.status && !['ok', 'unknown'].includes(a.status)) || (Date.parse(a.cooldown_until) || 0) > now;
  if (data?.strategy === 'round_robin') {
    for (const a of accounts) roles[a.key] = blockedAccount(a) ? 'cooldown' : 'rotation';
    return roles;
  }
  let chosen = false;
  for (const a of accounts) {
    if (blockedAccount(a)) roles[a.key] = 'cooldown';
    else if (!chosen) { roles[a.key] = 'in_use'; chosen = true; }
    else roles[a.key] = 'backup';
  }
  return roles;
}
function roleBadge(role) {
  if (role === 'in_use') return jsx(Badge, { tone: 'green', dot: true, children: 'In use' }, 'role');
  if (role === 'rotation') return jsx(Badge, { tone: 'green', dot: true, children: 'In rotation' }, 'role');
  if (role === 'cooldown') return jsx(Badge, { tone: 'yellow', children: 'Unavailable now' }, 'role');
  if (role === 'backup') return jsx(Badge, { children: 'Backup' }, 'role');
  return null;
}
function spentKeys(usageRows) { return new Set(usageRows.filter(exhausted).map(r => r.key)); }
function PoolRatioControl({ provider, ratio, disabled, ratioMutation }) {
  const [primary, secondary] = normalizePoolRatio(ratio);
  const [draft, setDraft] = useState(String(primary));
  const [lastSynced, setLastSynced] = useState(primary);
  if (primary !== lastSynced) {
    setLastSynced(primary);
    setDraft(String(primary));
  }
  const parsed = Math.round(Number(draft));
  const customValid = Number.isFinite(parsed) && parsed >= 5 && parsed <= 95;
  const isDirty = customValid && parsed !== primary;
  const busy = Boolean(disabled || ratioMutation?.isPending);
  const apply = pct => {
    if (busy || !ratioMutation) return;
    return ratioMutation.mutate({ provider, primaryPct: pct });
  };
  return jsxs('div', { className: 'al-ratio-bar', 'data-pool-ratio-provider': provider, children: [
    jsx('span', { className: 'al-faint', style: { fontWeight: 600 }, children: 'Split ratio (primary/secondary):' }),
    jsx('div', { className: 'al-seg', children: POOL_RATIO_PRESETS.map(([p, s]) => {
      const label = `${p}/${s}`;
      const active = p === primary && s === secondary;
      return jsx('button', {
        type: 'button', className: `al-btn ${active ? 'al-selected' : ''}`,
        'data-pool-ratio-preset': label, 'data-provider': provider,
        disabled: busy, 'aria-pressed': active,
        onClick: () => apply(p), children: label
      }, label);
    }) }),
    jsxs('div', { className: 'al-ratio-custom', children: [
      jsx('label', { className: 'al-faint', children: 'Custom:' }),
      jsx('input', {
        type: 'number', min: 5, max: 95, step: 1, className: 'al-input al-input-sm',
        'aria-label': `${shortProviderTag(provider)} primary split percentage`,
        'data-pool-ratio-input': provider,
        value: draft, disabled: busy,
        onChange: event => setDraft(event?.target?.value ?? '')
      }),
      jsx('span', { className: 'al-faint', children: customValid ? `/ ${100 - parsed}%` : '(5–95%)' }),
      jsx('button', {
        type: 'button', className: 'al-btn al-primary', 'data-pool-ratio-apply': provider,
        disabled: busy || !isDirty,
        onClick: () => { if (customValid) apply(parsed); },
        children: 'Apply'
      })
    ] })
  ] });
}
function CodexSection({ data, reason, busy, mutation, recoverMutation, ratioMutation, runtime, scope, usageRows, controls, filterAccount = null }) {
  const roles = codexRoles(data, Date.now(), spentKeys(usageRows));
  const mode = data?.mode;
  const poolRatio = normalizePoolRatio(data?.pool_ratio);
  const ratioText = formatRatio(poolRatio);
  const statusRows = data?.accounts ?? [];
  const codexKeys = data ? statusRows.map(a => a.key).filter(Boolean).sort() : [];
  const visibleCodexKeys = filterAccount
    ? codexKeys.filter(k => {
      const acc = statusRows.find(a => a.key === k);
      return k === filterAccount || (acc?.id && acc.id === filterAccount);
    })
    : codexKeys;
  const canSwitch = data ? Boolean(data.can_switch_mode ?? (codexKeys.length >= 2)) : false;
  const isTwoAB = codexKeys.length === 2 && codexKeys[0] === 'A' && codexKeys[1] === 'B';
  const click = payload => {
    if (!current(runtime, scope) || reason || !canSwitch || runtime.pending.get()) return;
    return mutation.mutate({ ...payload, revision: data.revision });
  };
  const disabled = Boolean(reason || busy || !canSwitch);
  const poolSpecs = isTwoAB
    ? [{ mode: 'pool_ab', label: modeLabel('pool_ab', poolRatio), payload: { mode: 'pool_ab' } },
       { mode: 'pool_ba', label: modeLabel('pool_ba', poolRatio), payload: { mode: 'pool_ba' } }]
    : codexKeys.map(k => {
      const m = k === 'A' ? 'pool_ab' : k === 'B' ? 'pool_ba' : `pool_${k.toLowerCase()}`;
      return { mode: m, label: modeLabel(m, poolRatio), payload: { strategy: 'round_robin', primary: k } };
    });
  return jsxs('section', { className: 'al-section', 'aria-label': 'Credential selection mode', children: [
    jsxs('div', { className: 'al-section-head', children: [
      jsxs('div', { children: [
        jsx('h2', { className: 'al-h2', children: 'OpenAI Codex' }),
        jsx('div', { className: 'al-faint', children: data ? `Mode: ${modeLabel(mode, poolRatio)} · Strategy: ${data.strategy}` : 'Metadata unavailable' })
      ] })
    ] }),
    data?.has_pending_recovery && recoverMutation ? jsxs('div', { role: 'alert', className: 'al-banner al-warn', style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }, children: [
      jsx('span', { children: 'A previous routing update did not finish cleanly. Recover previous priorities to clear the lock marker.' }),
      jsx('button', { type: 'button', className: 'al-btn al-primary', 'data-recover-pending': 'true', disabled: Boolean(busy || recoverMutation.isPending),
        onClick: () => recoverMutation.mutate(), children: recoverMutation.isPending ? 'Recovering…' : 'Recover previous routing' })
    ] }) : null,
    ...(data?.warnings ?? []).map((warning, index) => jsx('p', { role: 'alert', className: 'al-banner al-warn', children: warning }, `warning-${index}`)),
    !data
      ? jsx('div', { className: 'al-faint', children: 'Waiting for Codex account metadata…' })
      : !codexKeys.length
        ? jsx('div', { className: 'al-banner al-info', children: 'No OpenAI Codex accounts linked in this profile yet. Sign in with Hermes to add one.' })
        : !visibleCodexKeys.length
          ? jsx('div', { className: 'al-faint', children: 'No Codex account matches the active display filter.' })
          : jsx('div', { className: 'al-grid', children: visibleCodexKeys.map(key => {
          const account = statusRows.find(a => a.key === key);
          const usage = usageRows.find(r => r.key === key);
          const role = roles[key];
          const targetMode = `${key.toLowerCase()}_first`;
          const preferred = mode === targetMode;
          const cliSlot = data?.cli_slots?.[key];
          const otherHint = isTwoAB ? `auto-failover to ${key === 'A' ? 'B' : 'A'}` : 'auto-failover enabled';
          const payload = isTwoAB ? { mode: targetMode } : { strategy: 'fill_first', primary: key };
          return jsx(AccountCard, { letter: key, on: role === 'in_use' || role === 'rotation',
            title: usage?.label ?? account?.label ?? `Account ${key}`,
            subtitle: [account?.id ? `ID ${account.id}` : null, usage?.plan ? `${usage.plan} plan` : null,
              cliSlot ? (cliSlot.saved ? 'Codex CLI slot ready' : 'Codex CLI slot missing') : null,
              account && account.status !== 'ok' ? `status: ${account.status}` : null,
              account?.cooldown_until ? `until ${localTime(account.cooldown_until)}` : null].filter(Boolean).join(' · '),
            badges: [exhausted(usage) ? jsx(Badge, { tone: 'red', children: 'Limit reached' }, 'spent') : roleBadge(role), preferred ? jsx(Badge, { tone: 'accent', children: 'Preferred' }, 'pref') : null],
            action: canSwitch ? jsx('button', { type: 'button', className: `al-btn ${preferred ? 'al-selected' : 'al-primary'}`, 'data-mode': targetMode,
              disabled, 'aria-pressed': preferred, onClick: () => click(payload),
              children: preferred ? `✓ Using ${key} first (${otherHint})` : `Use account ${key} (${otherHint})` }) : null,
            usage: jsx(UsageBlock, { usageKey: key, account: usage, controls }) }, key);
        }) }),
    canSwitch ? jsxs('div', { className: 'al-panel', children: [
      jsxs('div', { children: [
        jsx('div', { style: { fontWeight: 600 }, children: `Weighted pool (${ratioText} + clock-priming)` }),
        jsx('div', { className: 'al-faint', children: `Starts 5-hour reset windows together, splits requests ${ratioText} (primary/secondary), and auto-fails over 100% if an account hits its limit. Pick "Use account" above to drain one account first.` })
      ] }),
      jsx('div', { className: 'al-seg', children: poolSpecs.map(spec => jsx('button', {
        type: 'button', className: `al-btn ${mode === spec.mode ? 'al-selected' : ''}`, 'data-mode': spec.mode, disabled,
        'aria-pressed': mode === spec.mode, onClick: () => click(spec.payload), children: spec.label }, spec.mode)) }),
      jsx(PoolRatioControl, { provider: 'openai-codex', ratio: poolRatio, disabled, ratioMutation })
    ] }) : (data && codexKeys.length === 1 ? jsx('div', { className: 'al-faint', style: { marginTop: 10 }, children: 'Single Codex account linked. Link a second account in Hermes to enable priority switching and weighted pooling.' }) : null),
    (data?.ignored_duplicates?.length ? jsx('div', { className: 'al-faint', style: { marginTop: 6 }, children: `Deduplicated ${data.ignored_duplicates.length} duplicate-principal Codex row(s) in code (auth.json left untouched).` }) : null),
    jsx('div', { className: 'al-faint', style: { marginTop: 8 }, children: `Metadata fetched: ${agoLabel(data?.fetched_at)} · ${EFFECT}` })
  ] });
}
function AgySection({ ctx, runtime, scope, safe, pending, usageRows, controls, ratioMutation, filterAccount = null }) {
  const query = useScopedQuery(ctx, runtime, scope, 'agy');
  const mutation = useAgyMutation(ctx, runtime, scope);
  const modeMutation = useAgyModeMutation(ctx, runtime, scope);
  const stop = useValue(runtime.agyStopWorkers);
  const data = safe && query.data?.profile === scope.targetProfile ? query.data : null;
  const poolRatio = normalizePoolRatio(data?.pool_ratio);
  const ratioText = formatRatio(poolRatio);
  const workers = data?.workers_running ?? 0;
  const workersDetectable = data?.workers_detectable !== false;
  const busy = Boolean(pending || mutation.isPending || modeMutation.isPending);
  const mode = data?.mode ?? (data?.active === 'B' ? 'b_first' : 'a_first');
  const inPool = mode === 'pool_ab' || mode === 'pool_ba';
  const bothSaved = Boolean(data?.accounts?.find(a => a.key === 'A')?.saved && data?.accounts?.find(a => a.key === 'B')?.saved);
  const visibleAgyKeys = filterAccount
    ? AGY_KEYS.filter(k => {
      const acc = data?.accounts?.find(a => a.key === k);
      return k === filterAccount || `antigravity-${k}` === filterAccount || (acc?.id && acc.id === filterAccount);
    })
    : AGY_KEYS;
  const reason = !safe ? 'Connect to a verified Hermes profile/gateway to switch accounts.'
    : query.isError ? 'Antigravity account status unavailable (the gateway backend may need the upgrade). Switching is disabled.'
    : !data ? 'Loading Antigravity accounts…'
    : isStale(data.fetched_at, 45000) ? 'Antigravity account status is stale; wait for a refresh before switching.' : '';
  return jsxs('section', { className: 'al-section', 'aria-label': 'Antigravity account', children: [
    jsxs('div', { className: 'al-section-head', children: [
      jsxs('div', { children: [
        jsx('h2', { className: 'al-h2', children: 'Antigravity' }),
        jsx('div', { className: 'al-faint', children: data ? `Mode: ${modeLabel(mode, poolRatio)} · Live account: ${data.active ? `Antigravity ${data.active}${data.active === 'A' ? ' (main)' : ' (secondary)'}` : 'not recorded'}` : 'Live account: Unknown' })
      ] }),
      jsx('div', { className: 'al-faint', children: 'Google subscription quota, not AI Studio/API billing. Pool mode rotates new Hermes chats.' })
    ] }),
    reason ? jsx('p', { role: query.isError ? 'alert' : 'status', className: `al-banner ${query.isError ? 'al-bad' : 'al-info'}`, children: reason }) : null,
    workers ? jsxs('div', { role: 'alert', className: 'al-banner al-warn', children: [
      `${workers} Antigravity worker(s) running. Switching requires stopping them; in-flight Antigravity replies will be cut off.`,
      jsxs('label', { className: 'al-check', children: [
        jsx('input', { type: 'checkbox', 'data-agy-stop': 'workers', checked: Boolean(stop), onChange: event => runtime.agyStopWorkers.set(Boolean(event?.target?.checked)) }),
        'Stop running Antigravity workers when switching'
      ] })
    ] }) : null,
    ...(data?.warnings ?? []).map((warning, index) => jsx('p', { role: 'alert', className: 'al-banner al-warn', children: warning }, `agy-warning-${index}`)),
    jsx('div', { className: 'al-grid', children: visibleAgyKeys.map(key => {
      const account = data?.accounts?.find(a => a.key === key);
      const live = data?.active === key;
      const pinned = !inPool && live;
      const disabled = Boolean(reason || busy || !account?.saved || pinned || (!live && (!workersDetectable || (workers && !stop))));
      const rotating = inPool && Boolean(account?.saved);
      return jsx(AccountCard, { letter: key, on: live || rotating,
        title: `Antigravity ${key}`, subtitle: key === 'A' ? 'Main account' : 'Secondary account',
        badges: [exhausted(usageRows.find(r => r.key === `antigravity-${key}`)) ? jsx(Badge, { tone: 'red', children: 'Limit reached' }, 'spent') : null, rotating ? jsx(Badge, { tone: 'green', dot: true, children: 'In rotation' }, 'rot') : live ? jsx(Badge, { tone: 'green', dot: true, children: 'Live · in use' }, 'live') : account && !account.saved ? jsx(Badge, { tone: 'red', children: 'Not signed in' }, 'ns') : jsx(Badge, { children: 'Standby' }, 'sb')],
        action: jsx('button', { type: 'button', className: `al-btn ${pinned ? 'al-selected' : 'al-primary'}`, 'data-agy-select': key, disabled, 'aria-pressed': pinned,
          onClick: () => {
            if (disabled || !current(runtime, scope) || runtime.pending.get()) return;
            return mutation.mutate({ account: key, revision: data.revision, stopWorkers: Boolean(workers && stop) });
          },
          children: pinned ? `✓ Antigravity ${key} is live (auto-failover to ${key === 'A' ? 'B' : 'A'})` : account && !account.saved ? 'Sign in required (no login saved)' : `Use Antigravity ${key}${key === 'A' ? ' (main)' : ''} (auto-failover to ${key === 'A' ? 'B' : 'A'})` }),
        usage: jsx(UsageBlock, { usageKey: `antigravity-${key}`, account: usageRows.find(r => r.key === `antigravity-${key}`), controls, agy: true }) }, key);
    }) }),
    jsxs('div', { className: 'al-panel', children: [
      jsxs('div', { children: [
        jsx('div', { style: { fontWeight: 600 }, children: `Weighted pool (${ratioText} + clock-priming)` }),
        jsx('div', { className: 'al-faint', children: `Starts both 5-hour windows together, routes ${ratioText} between primary and secondary for new chats, and auto-fails over 100% on quota limit.` })
      ] }),
      jsx('div', { className: 'al-seg', children: ['pool_ab', 'pool_ba'].map(target => {
        const poolDisabled = Boolean(reason || busy || !bothSaved);
        return jsx('button', {
          type: 'button', className: `al-btn ${mode === target ? 'al-selected' : ''}`, 'data-agy-mode': target, disabled: poolDisabled,
          'aria-pressed': mode === target, onClick: () => {
            if (poolDisabled || !current(runtime, scope) || runtime.pending.get()) return;
            return modeMutation.mutate({ mode: target, revision: data.revision, stopWorkers: false });
          }, children: modeLabel(target, poolRatio) }, target);
      }) }),
      jsx(PoolRatioControl, { provider: 'antigravity-subscription-directsdk', ratio: poolRatio, disabled: Boolean(reason || busy || !bothSaved), ratioMutation })
    ] }),
    jsx('div', { className: 'al-faint', style: { marginTop: 8 }, children: `Checked: ${agoLabel(data?.fetched_at)}${query.isFetching ? ' · refreshing' : ''} · ${AGY_EFFECT}` })
  ] });
}
function lookupSessionEntry(map, sessionId, storedSessionId) {
  if (!map || typeof map !== 'object') return null;
  for (const id of [storedSessionId, sessionId]) {
    if (typeof id === 'string' && id && map[id]) return { key: id, value: map[id] };
  }
  return null;
}
const COMPOSER_TRIGGER_CSS = `
.al-composer-acct{display:inline-flex;align-items:center;gap:5px}
.al-acct-trigger{display:inline-flex;align-items:center;gap:6px;font:inherit;font-size:11.5px;line-height:1.25;padding:4px 8px;border-radius:7px;border:1px solid var(--ui-stroke-primary,var(--ui-stroke-secondary));background:var(--ui-bg-secondary,transparent);color:var(--ui-text-primary);max-width:210px;cursor:pointer;transition:background .12s,border-color .12s;appearance:none;-webkit-appearance:none}
.al-acct-trigger:hover:not(:disabled){background:var(--ui-control-hover-background,var(--ui-bg-secondary));border-color:var(--ui-stroke-primary,var(--ui-stroke-secondary))}
.al-acct-trigger:focus-visible{outline:1.5px solid var(--ui-accent);outline-offset:1px}
.al-acct-trigger:disabled{opacity:.55;cursor:default}
.al-acct-trigger.al-acct-pinned{border-color:var(--ui-accent);font-weight:500}
.al-acct-trigger-label{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-acct-chevron{font-size:9px;flex-shrink:0;color:var(--ui-text-secondary)}
.al-acct-group{padding:6px 8px 3px;font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:var(--ui-text-secondary);user-select:none}
.al-acct-item-row{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;min-width:0}
.al-acct-item-main{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.al-acct-item-meta{font-size:11px;color:var(--ui-text-secondary);flex-shrink:0}
.al-acct-check{font-size:12px;font-weight:700;color:var(--ui-accent);flex-shrink:0;margin-left:4px}
`;
function lookupSessionByAlias(map, sessionId) {
  if (!map || typeof map !== 'object' || !sessionId) return null;
  if (map[sessionId]) return { key: sessionId, value: map[sessionId] };
  for (const [k, entry] of Object.entries(map)) {
    if (Array.isArray(entry?.aliases) && entry.aliases.includes(sessionId)) return { key: k, value: entry };
  }
  return null;
}
function ComposerAccountControl({ ctx, runtime }) {
  const scope = useValue(runtime.scope);
  const sessionId = useValue(host.state.focusedSessionId ?? runtime.emptyAtom);
  const storedSessionId = useValue(host.state.focusedStoredSessionId ?? runtime.emptyAtom);
  const model = useValue(host.state.model ?? runtime.emptyAtom) ?? '';
  const explicitProvider = useValue(host.state.provider ?? runtime.emptyAtom) ?? '';
  const accountsQuery = useScopedQuery(ctx, runtime, scope, 'accounts');
  const bindMutation = useSessionBindingMutation(ctx, runtime, scope);
  const [open, setOpen] = useState(false);
  if (!allowed(scope) || isBackendNotFound(runtime, scope, accountsQuery)) return null;
  const catalog = accountsQuery.data;
  const providers = Array.isArray(catalog?.providers) ? catalog.providers : [];
  if (!providers.length) return null;
  const activeProviderId = inferProviderFromModel(model, providers, explicitProvider);
  const activeProvider = activeProviderId ? providers.find(p => p.provider === activeProviderId) : null;
  const bindingEntry = lookupSessionEntry(catalog?.bindings, sessionId, storedSessionId) || lookupSessionByAlias(catalog?.bindings, sessionId);
  const runtimeEntry = lookupSessionEntry(catalog?.runtime, sessionId, storedSessionId) || (bindingEntry?.key && catalog?.runtime?.[bindingEntry.key] ? { key: bindingEntry.key, value: catalog.runtime[bindingEntry.key] } : null);
  const pinnedProviders = bindingEntry?.value?.providers ?? {};
  const runtimeProviders = runtimeEntry?.value ?? {};
  const currentProvider = activeProviderId ?? Object.keys(pinnedProviders)[0] ?? null;
  const pinnedAcct = currentProvider ? (pinnedProviders[currentProvider] ?? '') : '';
  const rtInfo = currentProvider ? (runtimeProviders[currentProvider] ?? null) : null;
  const currentVal = currentProvider && pinnedAcct ? `${currentProvider}::${pinnedAcct}` : '';
  const hasSession = Boolean(storedSessionId || sessionId);
  const activeRatio = formatRatio(activeProvider?.pool_ratio ?? catalog?.pool_ratio);
  const autoText = activeProvider
    ? `Acct: Auto (${activeProvider.mode === 'pool_ba' ? `${activeRatio} B→A` : activeProvider.mode === 'pool_ab' ? `${activeRatio} A→B` : shortProviderTag(activeProvider.provider)})`
    : 'Acct: Auto (pool)';
  const selectValue = rawValue => {
    const raw = String(rawValue ?? '');
    setOpen(false);
    if (!hasSession || !current(runtime, scope)) return;
    if (!raw) {
      const targetProv = currentProvider || activeProviderId || providers[0]?.provider;
      if (!targetProv) return;
      return bindMutation.mutate({ sessionId, storedSessionId, provider: targetProv, account: null });
    }
    const sep = raw.indexOf('::');
    if (sep <= 0) return;
    const prov = raw.slice(0, sep);
    const acct = raw.slice(sep + 2);
    return bindMutation.mutate({ sessionId, storedSessionId, provider: prov, account: acct });
  };
  const otherProviders = activeProvider ? providers.filter(p => p.provider !== activeProvider.provider) : providers;
  const currentProviderObj = currentProvider ? providers.find(p => p.provider === currentProvider) : null;
  const pinnedAccountObj = currentProviderObj?.accounts?.find(a => a.key === pinnedAcct);
  const triggerText = pinnedAcct && currentProvider
    ? `${shortProviderTag(currentProvider)} ${pinnedAcct}${pinnedAccountObj?.label ? ` · ${pinnedAccountObj.label}` : ''}`
    : autoText;
  const disabled = !hasSession || bindMutation.isPending;
  const renderOption = (provObj, acct) => {
    const provId = provObj.provider;
    const canPin = provObj.capabilities?.pin !== false;
    const val = `${provId}::${acct.key}`;
    const selected = currentVal === val;
    const statusNote = !canPin ? 'read-only' : (acct.status && acct.status !== 'ok' && acct.status !== 'unknown' ? acct.status : '');
    return jsx(DropdownMenuItem, {
      'data-chat-account-option': val,
      'data-selected': selected ? 'true' : 'false',
      disabled: !canPin,
      onSelect: () => (canPin ? selectValue(val) : undefined),
      children: jsxs('span', { className: 'al-acct-item-row', children: [
        jsx('span', { className: 'al-acct-item-main', style: selected ? { fontWeight: 600 } : undefined, children: `${shortProviderTag(provId)} ${acct.key} · ${acct.label}` }),
        jsxs('span', { style: { display: 'inline-flex', alignItems: 'center', gap: 4, flexShrink: 0 }, children: [
          statusNote ? jsx('span', { className: 'al-acct-item-meta', children: statusNote }) : null,
          selected ? jsx('span', { className: 'al-acct-check', 'aria-hidden': 'true', children: '✓' }) : null
        ] })
      ] })
    }, val);
  };
  return jsxs('span', { className: 'al-composer-acct', children: [
    jsx('style', { children: COMPOSER_TRIGGER_CSS }),
    jsxs(DropdownMenu, {
      open: open && !disabled,
      onOpenChange: next => { if (!disabled) setOpen(Boolean(next)); },
      children: [
        jsx(DropdownMenuTrigger, {
          asChild: true,
          children: jsxs('button', {
            type: 'button',
            'data-chat-account-select': 'true',
            'data-chat-account-value': currentVal,
            'aria-label': 'Account for this chat',
            title: hasSession ? 'Pin a specific account for this chat (auto-failover stays enabled on quota limits)' : 'Start or open a chat to pin an account',
            className: `al-acct-trigger${pinnedAcct ? ' al-acct-pinned' : ''}`,
            disabled,
            children: [
              jsx('span', { className: 'al-acct-trigger-label', children: triggerText }),
              jsx('span', { className: 'al-acct-chevron', 'aria-hidden': 'true', children: open ? '▲' : '▼' })
            ]
          })
        }),
        jsxs(DropdownMenuContent, {
          align: 'end',
          side: 'top',
          sideOffset: 8,
          collisionPadding: 8,
          'data-chat-account-menu': 'true',
          style: { minWidth: 240, maxWidth: 340, maxHeight: 'var(--radix-dropdown-menu-content-available-height, 360px)', overflowY: 'auto' },
          children: [
            jsx(DropdownMenuItem, {
              'data-chat-account-option': '',
              'data-selected': !currentVal ? 'true' : 'false',
              onSelect: () => selectValue(''),
              children: jsxs('span', { className: 'al-acct-item-row', children: [
                jsx('span', { className: 'al-acct-item-main', style: !currentVal ? { fontWeight: 600 } : undefined, children: autoText }),
                !currentVal ? jsx('span', { className: 'al-acct-check', 'aria-hidden': 'true', children: '✓' }) : null
              ] })
            }, 'auto'),
            ...(activeProvider && activeProvider.accounts.length ? [
              jsx(DropdownMenuSeparator, {}, 'sep-active'),
              jsx('div', { className: 'al-acct-group', role: 'presentation', children: activeProvider.label || activeProvider.provider }, `hdr-${activeProvider.provider}`),
              ...activeProvider.accounts.map(a => renderOption(activeProvider, a))
            ] : []),
            ...otherProviders.flatMap(p => (p.accounts && p.accounts.length ? [
              jsx(DropdownMenuSeparator, {}, `sep-${p.provider}`),
              jsx('div', { className: 'al-acct-group', role: 'presentation', children: p.label || p.provider }, `hdr-${p.provider}`),
              ...p.accounts.map(a => renderOption(p, a))
            ] : []))
          ]
        })
      ]
    }),
    rtInfo?.failed_over ? jsx('span', {
      'data-chat-failover-badge': 'true',
      title: rtInfo.reason || `Pinned ${rtInfo.pinned} hit limit; auto-failed over to ${rtInfo.active}.`,
      style: {
        fontSize: 10.5, fontWeight: 600, padding: '2px 6px', borderRadius: 999,
        color: 'var(--ui-yellow)', border: '1px solid color-mix(in srgb,var(--ui-yellow) 50%,transparent)',
        background: 'color-mix(in srgb,var(--ui-yellow) 12%,transparent)', whiteSpace: 'nowrap'
      },
      children: `⚡ Failover → ${rtInfo.active}`
    }) : null
  ] });
}
function SessionAccountBadge({ ctx, runtime, sessionId }) {
  const scope = useValue(runtime.scope);
  const accountsQuery = useScopedQuery(ctx, runtime, scope, 'accounts');
  if (!allowed(scope) || !sessionId || isBackendNotFound(runtime, scope, accountsQuery)) return null;
  const catalog = accountsQuery.data;
  const bindingEntry = lookupSessionByAlias(catalog?.bindings, sessionId);
  const pinned = bindingEntry?.value?.providers;
  const rtMap = catalog?.runtime?.[sessionId] || (bindingEntry?.key ? catalog?.runtime?.[bindingEntry.key] : null);
  const entries = pinned ? Object.entries(pinned) : [];
  if (!entries.length) return null;
  const [provider, acctKey] = entries[0];
  const rtInfo = rtMap?.[provider];
  const failedOver = Boolean(rtInfo?.failed_over);
  const label = shortAccountBadge(provider, acctKey, rtInfo);
  const extraCount = entries.length > 1 ? ` +${entries.length - 1}` : '';
  return jsx('span', {
    'data-session-account-badge': sessionId,
    title: failedOver
      ? (rtInfo?.reason || `Pinned ${acctKey} hit limit; auto-failed over to ${rtInfo?.active}.`)
      : `Pinned to ${shortProviderTag(provider)} ${acctKey} (auto-failover enabled)`,
    style: {
      fontSize: 10, fontWeight: 600, padding: '1px 5px', borderRadius: 999, whiteSpace: 'nowrap',
      color: failedOver ? 'var(--ui-yellow)' : 'var(--ui-accent)',
      border: `1px solid color-mix(in srgb,${failedOver ? 'var(--ui-yellow)' : 'var(--ui-accent)'} 45%,transparent)`,
      background: `color-mix(in srgb,${failedOver ? 'var(--ui-yellow)' : 'var(--ui-accent)'} 10%,transparent)`
    },
    children: `${label}${extraCount}`
  });
}
function AnalyticsSettingsPanel({ configData, saveMutation }) {
  const cfg = configData?.config ?? {};
  const sourcesMeta = configData?.sources ?? {};
  const retentionPresets = Array.isArray(configData?.retention_presets) ? configData.retention_presets : [30, 60, 90, 92, 180, 365, 'unlimited'];
  const [retention, setRetention] = useState(String(cfg.retention_days ?? 92));
  const [filterMode, setFilterMode] = useState(String(cfg.model_filter?.mode ?? 'all'));
  const [filterModels, setFilterModels] = useState(Array.isArray(cfg.model_filter?.models) ? cfg.model_filter.models.join(', ') : '');
  const [budgetDraft, setBudgetDraft] = useState(String(cfg.budget_usd ?? 0));
  const [aliasFrom, setAliasFrom] = useState('');
  const [aliasTo, setAliasTo] = useState('');
  const [priceModel, setPriceModel] = useState('');
  const [priceIn, setPriceIn] = useState('1.25');
  const [priceCacheRead, setPriceCacheRead] = useState('0.125');
  const [priceCacheWrite, setPriceCacheWrite] = useState('1.25');
  const [priceOut, setPriceOut] = useState('10.00');
  const enabledSources = cfg.enabled_sources ?? {};
  const includeOtherProfiles = cfg.include_other_profiles === true;
  const aliases = cfg.model_aliases ?? {};
  const customPricing = cfg.custom_pricing ?? {};
  const saving = Boolean(saveMutation?.isPending);
  const parsedBudget = Number(budgetDraft);
  const budgetValid = budgetDraft.trim() !== '' && Number.isFinite(parsedBudget) && parsedBudget >= 0;
  const toggleSource = id => {
    saveMutation.mutate({ enabled_sources: { ...enabledSources, [id]: enabledSources[id] === false } });
  };
  const toggleOtherProfiles = () => {
    saveMutation.mutate({ include_other_profiles: !includeOtherProfiles });
  };
  const saveRetentionAndFilter = () => {
    const models = filterModels.split(',').map(s => s.trim()).filter(Boolean);
    const retVal = retention === 'unlimited' ? 'unlimited' : Number(retention);
    saveMutation.mutate({
      retention_days: retVal,
      model_filter: { mode: filterMode, models }
    });
  };
  const saveBudget = value => {
    const n = Number(value);
    if (!Number.isFinite(n) || n < 0) return;
    saveMutation.mutate({ budget_usd: n });
  };
  const addAlias = () => {
    const f = aliasFrom.trim();
    const t = aliasTo.trim();
    if (!f || !t) return;
    saveMutation.mutate({ model_aliases: { ...aliases, [f]: t } });
    setAliasFrom('');
    setAliasTo('');
  };
  const removeAlias = key => {
    const next = { ...aliases };
    delete next[key];
    saveMutation.mutate({ model_aliases: next });
  };
  const addPricing = () => {
    const m = priceModel.trim();
    if (!m) return;
    const row = {
      input_per_m: Number(priceIn) || 0,
      cached_input_per_m: Number(priceCacheRead) || 0,
      cache_write_per_m: Number(priceCacheWrite) || 0,
      output_per_m: Number(priceOut) || 0
    };
    saveMutation.mutate({ custom_pricing: { ...customPricing, [m]: row } });
    setPriceModel('');
  };
  const removePricing = key => {
    const next = { ...customPricing };
    delete next[key];
    saveMutation.mutate({ custom_pricing: next });
  };
  return jsxs('div', { className: 'al-settings-grid', 'data-analytics-settings': 'true', children: [
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'Sources & Retention Cache' }),
      jsx('div', { className: 'al-faint', children: 'Enable or disable local usage log scanners and choose how many days of history to keep in the local cache.' }),
      jsx('div', { className: 'al-row', children: Object.entries(sourcesMeta).map(([id, meta]) => jsxs('label', {
        className: 'al-check', style: { marginTop: 0, marginRight: 10 }, children: [
          jsx('input', { type: 'checkbox', checked: enabledSources[id] !== false, disabled: saving, onChange: () => toggleSource(id) }),
          jsx('span', { children: meta?.label || id })
        ]
      }, id)) }),
      configData?.capabilities?.profile_selection ? null : jsxs('label', { className: 'al-check', style: { marginTop: 2 }, children: [
        jsx('input', { type: 'checkbox', 'data-include-other-profiles': 'true', checked: includeOtherProfiles, disabled: saving, onChange: toggleOtherProfiles }),
        jsx('span', { children: 'Include other Hermes profiles (off by default: active profile only)' })
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('label', { className: 'al-faint', children: 'Retention:' }),
        jsx('select', { className: 'al-select', 'data-retention-select': 'true', value: retention, disabled: saving,
          onChange: e => setRetention(e?.target?.value ?? '92'),
          children: retentionPresets.map(p => jsx('option', { value: String(p), children: p === 'unlimited' ? 'Unlimited' : `${p} days` }, String(p)))
        })
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('label', { className: 'al-faint', children: 'Model filter:' }),
        jsx('select', { className: 'al-select', value: filterMode, disabled: saving, onChange: e => setFilterMode(e?.target?.value ?? 'all'), children: [
          jsx('option', { value: 'all', children: 'All models' }, 'all'),
          jsx('option', { value: 'include', children: 'Include only' }, 'include'),
          jsx('option', { value: 'exclude', children: 'Exclude' }, 'exclude')
        ] }),
        filterMode !== 'all' ? jsx('input', { className: 'al-input', style: { flex: 1 }, placeholder: 'gpt-5.4, claude-opus-5', value: filterModels, disabled: saving, onChange: e => setFilterModels(e?.target?.value ?? '') }) : null
      ] }),
      jsx('div', { children: jsx('button', { type: 'button', className: 'al-btn al-primary', 'data-save-analytics-basic': 'true', disabled: saving, onClick: saveRetentionAndFilter, children: saving ? 'Saving…' : 'Save retention & filter' }) })
    ] }),
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'In-App Budget Threshold (USD)' }),
      jsx('div', { className: 'al-faint', children: 'Set an alert threshold for the currently displayed report window. Set 0 to disable in-app alerts.' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('label', { className: 'al-faint', children: 'USD:' }),
        jsx('input', {
          type: 'number', min: 0, step: 1, className: 'al-input', style: { width: 110 },
          'aria-label': 'Report budget threshold in USD (0 turns alerts off)',
          'data-budget-input': 'true', value: budgetDraft, disabled: saving,
          onChange: e => setBudgetDraft(e?.target?.value ?? '')
        }),
        jsx('button', {
          type: 'button', className: 'al-btn al-primary', 'data-save-budget': 'true',
          disabled: saving || !budgetValid,
          onClick: () => saveBudget(parsedBudget),
          children: 'Save budget'
        }),
        Number(cfg.budget_usd ?? 0) > 0 ? jsx('button', {
          type: 'button', className: 'al-btn al-ghost', 'data-disable-budget': 'true',
          disabled: saving,
          onClick: () => { setBudgetDraft('0'); saveBudget(0); },
          children: 'Turn off'
        }) : null
      ] }),
      jsx('div', { className: 'al-faint', children: Number(cfg.budget_usd ?? 0) > 0 ? `Current threshold: ${formatUsd(cfg.budget_usd)} (displayed report)` : 'Budget alerts are currently off (0).' })
    ] }),
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'Model Aliases (Map To)' }),
      jsx('div', { className: 'al-faint', children: 'Map custom, gateway, or internal model IDs to a canonical priced model.' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('input', { className: 'al-input', style: { flex: 1 }, placeholder: 'Observed model ID', value: aliasFrom, disabled: saving, onChange: e => setAliasFrom(e?.target?.value ?? '') }),
        jsx('span', { className: 'al-faint', children: '→' }),
        jsx('input', { className: 'al-input', style: { flex: 1 }, placeholder: 'Map to model', value: aliasTo, disabled: saving, onChange: e => setAliasTo(e?.target?.value ?? '') }),
        jsx('button', { type: 'button', className: 'al-btn al-primary', disabled: saving || !aliasFrom.trim() || !aliasTo.trim(), onClick: addAlias, children: 'Add' })
      ] }),
      Object.keys(aliases).length ? jsx('div', { className: 'al-details', children: Object.entries(aliases).map(([k, v]) => jsxs('div', { className: 'al-row', children: [
        jsx('span', { children: `${k} → ${v}` }),
        jsx('button', { type: 'button', className: 'al-btn al-ghost', disabled: saving, onClick: () => removeAlias(k), children: 'Remove' })
      ] }, k)) }) : jsx('div', { className: 'al-faint', children: 'No custom aliases configured.' })
    ] }),
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'Custom Model Pricing ($ / 1M tokens)' }),
      jsx('div', { className: 'al-faint', children: 'Override API-equivalent pricing for any model (input / cached read / cache write / output).' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('input', { className: 'al-input', style: { flex: 1 }, placeholder: 'Model ID', value: priceModel, disabled: saving, onChange: e => setPriceModel(e?.target?.value ?? '') })
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('input', { className: 'al-input al-input-sm', title: 'Input $/1M', placeholder: 'In', value: priceIn, disabled: saving, onChange: e => setPriceIn(e?.target?.value ?? '') }),
        jsx('input', { className: 'al-input al-input-sm', title: 'Cache read $/1M', placeholder: 'Read', value: priceCacheRead, disabled: saving, onChange: e => setPriceCacheRead(e?.target?.value ?? '') }),
        jsx('input', { className: 'al-input al-input-sm', title: 'Cache write $/1M', placeholder: 'Write', value: priceCacheWrite, disabled: saving, onChange: e => setPriceCacheWrite(e?.target?.value ?? '') }),
        jsx('input', { className: 'al-input al-input-sm', title: 'Output $/1M', placeholder: 'Out', value: priceOut, disabled: saving, onChange: e => setPriceOut(e?.target?.value ?? '') }),
        jsx('button', { type: 'button', className: 'al-btn al-primary', disabled: saving || !priceModel.trim(), onClick: addPricing, children: 'Save rate' })
      ] }),
      Object.keys(customPricing).length ? jsx('div', { className: 'al-details', children: Object.entries(customPricing).map(([k, p]) => jsxs('div', { className: 'al-row', children: [
        jsx('span', { children: `${k}: $${p.input_per_m ?? p.input ?? 0}/$${p.cached_input_per_m ?? p.cached_input ?? 0}/$${p.cache_write_per_m ?? p.cache_write ?? 0}/$${p.output_per_m ?? p.output ?? 0}` }),
        jsx('button', { type: 'button', className: 'al-btn al-ghost', disabled: saving, onClick: () => removePricing(k), children: 'Remove' })
      ] }, k)) }) : jsx('div', { className: 'al-faint', children: 'Using built-in API-equivalent pricing catalog.' })
    ] })
  ] });
}
function ProfileScopeDropdown({ ctx, runtime, scope, configData, save, busy, onBeforeScopeChange }) {
  const [open, setOpen] = useState(false);
  const cfg = configData.config ?? {};
  const cross = cfg.include_other_profiles === true;
  const saved = cross ? (cfg.selected_profiles ?? []) : [];
  const [draft, setDraft] = useState([]);
  const active = configData.active_profile;
  const options = useQuery({
    queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-profiles'],
    enabled: open && allowed(scope), retry: false, staleTime: 0, gcTime: 0,
    queryFn: async () => {
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      const result = await ctx.rest('/analytics/profiles', { method: 'GET', timeoutMs: 30000 });
      assertCurrent(runtime, scope);
      if (result?.active_profile !== active || !Array.isArray(result.profiles)) throw new Error('Profile changed');
      return result;
    }
  });
  const names = open && !options.isError && !options.isFetching ? (options.data?.profiles ?? []) : [];
  const selected = names.filter(name => draft.includes(name));
  const apply = (include, profiles) => {
    setOpen(false);
    onBeforeScopeChange?.(include, profiles);
    save.mutate({ include_other_profiles: include, selected_profiles: profiles });
  };
  const modeText = cfg.selection_unavailable
    ? 'Selection unavailable'
    : !cross
      ? `Active (${active})`
      : saved.length
        ? `Selected (${saved.join(', ')})`
        : 'All sharing';
  const onKeyDown = e => { if (e?.key === 'Escape') setOpen(false); };
  return jsxs('div', { className: 'al-row', style: { gap: 10 }, children: [
    jsxs('div', { className: 'al-dd', onKeyDown, children: [
      jsxs('button', {
        type: 'button',
        className: `al-dd-trigger${cross || cfg.selection_unavailable ? ' al-selected' : ''}`,
        disabled: busy,
        'data-profile-picker': 'true',
        'aria-haspopup': 'dialog',
        'aria-expanded': open,
        'aria-label': `Hermes profile scope: ${modeText}`,
        onClick: () => { setDraft(saved); setOpen(v => !v); },
        children: [
          jsx('span', { className: 'al-dd-label', children: `Profiles: ${modeText}` }),
          jsx('span', { className: 'al-dd-chev', 'aria-hidden': 'true', children: open ? '▴' : '▾' })
        ]
      }),
      open ? jsxs('div', { className: 'al-dd-panel', role: 'dialog', 'aria-label': 'Hermes profile scope', 'data-profile-menu': 'true', children: [
        jsx('div', { className: 'al-dd-group', children: 'Profile scope (Hermes analytics only)' }),
        jsxs('button', {
          type: 'button',
          className: `al-dd-item${!cross && !cfg.selection_unavailable ? ' al-selected' : ''}`,
          'data-profile-mode': 'active',
          disabled: busy,
          onClick: () => apply(false, []),
          children: [
            jsx('span', { children: `Active profile only (${active})` }),
            !cross && !cfg.selection_unavailable ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
          ]
        }),
        jsxs('button', {
          type: 'button',
          className: `al-dd-item${cross && !saved.length && !cfg.selection_unavailable ? ' al-selected' : ''}`,
          'data-profile-mode': 'all',
          disabled: busy,
          onClick: () => apply(true, []),
          children: [
            jsx('span', { children: 'All sharing profiles' }),
            cross && !saved.length && !cfg.selection_unavailable ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
          ]
        }),
        jsx('div', { className: 'al-dd-sep' }),
        jsx('div', { className: 'al-dd-group', children: 'Exact profile subset' }),
        options.isError ? jsx('div', { className: 'al-faint', style: { padding: '4px 6px' }, children: 'Unable to list profiles. Reopen to retry.' })
          : options.isFetching ? jsx('div', { className: 'al-faint', style: { padding: '4px 6px' }, children: 'Loading eligible profiles…' })
            : !names.length ? jsx('div', { className: 'al-faint', style: { padding: '4px 6px' }, children: 'No eligible profiles reported.' })
              : names.map(name => jsxs('label', { className: 'al-dd-check', children: [
                jsx('input', {
                  type: 'checkbox', 'data-choose-profile': name, checked: draft.includes(name), disabled: busy,
                  onChange: () => setDraft(prev => prev.includes(name) ? prev.filter(p => p !== name) : [...prev, name])
                }),
                jsx('span', { children: name === active ? `${name} (active)` : name })
              ] }, name)),
        jsxs('div', { className: 'al-dd-actions', children: [
          jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setOpen(false), children: 'Cancel' }),
          jsx('button', {
            type: 'button', className: 'al-btn al-primary', 'data-apply-profiles': 'true',
            disabled: busy || !selected.length || selected.some(p => !names.includes(p)),
            onClick: () => { if (selected.length) apply(true, selected); },
            children: `Apply (${selected.length})`
          })
        ] })
      ] }) : null
    ] }),
    jsxs('label', { className: 'al-check', style: { marginTop: 0, fontSize: 12 }, children: [
      jsx('input', {
        type: 'checkbox', 'data-share-usage': 'true', checked: cfg.share_usage !== false, disabled: busy,
        onChange: () => save.mutate({ share_usage: cfg.share_usage === false })
      }),
      jsx('span', { className: 'al-faint', children: `Share ${active} usage` })
    ] })
  ] });
}
function AnalyticsAccountDropdown({ accounts, providers, isActiveProfileOnly, accountFilter, providerFilter, onSelectAll, onSelectProvider, onSelectAccount, busy }) {
  const [open, setOpen] = useState(false);
  const providerMap = new Map();
  for (const p of providers) {
    if (p?.id) providerMap.set(p.id, p.label || p.id);
  }
  for (const a of accounts) {
    if (a?.provider && !providerMap.has(a.provider)) providerMap.set(a.provider, a.provider_label || a.provider);
  }
  const providerList = [...providerMap.entries()].map(([id, label]) => ({ id, label }));
  const triggerLabel = accountFilter
    ? `Account: ${accountFilter.label || accountFilter.id}`
    : providerFilter
      ? `Provider: ${providerMap.get(providerFilter) || providerFilter}`
      : 'Subscription: All';
  const hasFilter = Boolean(accountFilter || providerFilter);
  const onKeyDown = e => { if (e?.key === 'Escape') setOpen(false); };
  return jsxs('div', { className: 'al-dd', onKeyDown, children: [
    jsxs('button', {
      type: 'button',
      className: `al-dd-trigger${hasFilter ? ' al-selected' : ''}`,
      disabled: busy,
      'data-analytics-account-dropdown': 'true',
      'aria-haspopup': 'listbox',
      'aria-expanded': open,
      'aria-label': `Analytics subscription display filter: ${triggerLabel}`,
      onClick: () => setOpen(v => !v),
      children: [
        jsx('span', { className: 'al-dd-label', children: triggerLabel }),
        jsx('span', { className: 'al-dd-chev', 'aria-hidden': 'true', children: open ? '▴' : '▾' })
      ]
    }),
    open ? jsxs('div', { className: 'al-dd-panel', role: 'listbox', 'aria-label': 'Filter analytics by subscription or account', 'data-analytics-account-menu': 'true', children: [
      jsxs('button', {
        type: 'button', role: 'option', 'aria-selected': !hasFilter,
        className: `al-dd-item${!hasFilter ? ' al-selected' : ''}`,
        'data-analytics-account-option': 'all',
        onClick: () => { setOpen(false); onSelectAll(); },
        children: [
          jsx('span', { children: 'All subscriptions & sources' }),
          !hasFilter ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
        ]
      }),
      providerList.length ? jsx('div', { className: 'al-dd-sep' }) : null,
      providerList.length ? jsx('div', { className: 'al-dd-group', children: 'Providers (display filter)' }) : null,
      ...providerList.map(p => {
        const selected = !accountFilter && providerFilter === p.id;
        return jsxs('button', {
          type: 'button', role: 'option', 'aria-selected': selected,
          className: `al-dd-item${selected ? ' al-selected' : ''}`,
          'data-analytics-account-option': `provider::${p.id}`,
          onClick: () => { setOpen(false); onSelectProvider(p.id); },
          children: [
            jsx('span', { children: p.label }),
            selected ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
          ]
        }, `prov-${p.id}`);
      }),
      jsx('div', { className: 'al-dd-sep' }),
      jsx('div', { className: 'al-dd-group', children: 'Individual accounts (active profile only)' }),
      !isActiveProfileOnly
        ? jsx('div', { className: 'al-faint', style: { padding: '4px 8px' }, 'data-account-filter-disabled-note': 'true', children: 'Switch Profiles to Active profile only to filter by individual account. Provider filter remains available.' })
        : accounts.length
          ? accounts.map(acc => {
            const val = `${acc.provider}::${acc.id}`;
            const selected = Boolean(accountFilter && accountFilter.id === acc.id && accountFilter.provider === acc.provider);
            return jsxs('button', {
              type: 'button', role: 'option', 'aria-selected': selected,
              className: `al-dd-item${selected ? ' al-selected' : ''}`,
              'data-analytics-account-option': val,
              onClick: () => { setOpen(false); onSelectAccount(acc); },
              children: [
                jsx('span', { children: `${acc.provider_label || shortProviderTag(acc.provider)} · ${acc.label || acc.id}` }),
                selected ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
              ]
            }, val);
          })
          : jsx('div', { className: 'al-faint', style: { padding: '4px 8px' }, children: 'No individual accounts reported for this profile.' })
    ] }) : null
  ] });
}
function AnalyticsInsights({ insights, totals, activeProfile }) {
  if (!insights || typeof insights !== 'object') return null;
  const prev = insights.previous ?? null;
  const forecast = typeof insights.forecast_30d_usd === 'number' && Number.isFinite(insights.forecast_30d_usd) ? insights.forecast_30d_usd : null;
  const budgetUsd = typeof insights.budget_usd === 'number' && Number.isFinite(insights.budget_usd) ? insights.budget_usd : 0;
  const budgetAlert = insights.budget_alert || 'off';
  const byProfile = Array.isArray(insights.by_profile) ? insights.by_profile : [];
  const totalProfileCost = byProfile.reduce((acc, r) => acc + Number(r?.cost_usd || 0), 0);
  return jsxs('div', { 'data-analytics-insights': 'true', children: [
    budgetUsd > 0 && budgetAlert === 'exceeded' ? jsx('div', {
      role: 'alert', className: 'al-banner al-bad', 'data-budget-alert': 'exceeded',
      children: `Budget exceeded: displayed report spend (${formatUsd(totals?.cost_usd)}) is over your ${formatUsd(budgetUsd)} threshold.`
    }) : null,
    budgetUsd > 0 && budgetAlert === 'warning' ? jsx('div', {
      role: 'status', className: 'al-banner al-warn', 'data-budget-alert': 'warning',
      children: `Approaching budget: displayed report spend (${formatUsd(totals?.cost_usd)}) is nearing your ${formatUsd(budgetUsd)} threshold.`
    }) : null,
    jsxs('div', { className: 'al-kpi-grid', children: [
      jsxs('div', { className: 'al-kpi', 'data-insights-previous': 'true', children: [
        jsx('div', { className: 'al-kpi-k', children: 'Previous Period Comparison' }),
        jsx('div', { className: 'al-kpi-v', children: prev ? formatDeltaText(totals?.cost_usd, prev.cost_usd, formatUsd) : 'No baseline' }),
        jsx('div', {
          className: 'al-kpi-sub',
          children: prev
            ? `${prev.start_date} → ${prev.end_date}: ${formatUsd(prev.cost_usd)} · ${formatDeltaText(totals?.total_tokens, prev.total_tokens, formatCompactTokens)} tokens${prev.retention_clipped ? ' · retention clipped' : ''}`
            : 'No previous period data available for this window.'
        })
      ] }),
      jsxs('div', { className: 'al-kpi', 'data-insights-forecast': 'true', children: [
        jsx('div', { className: 'al-kpi-k', children: '30-Day Pace Estimate' }),
        jsx('div', { className: 'al-kpi-v', children: forecast !== null ? formatUsd(forecast) : '—' }),
        jsx('div', { className: 'al-kpi-sub', children: forecast !== null ? 'Projected 30-day API-equivalent run-rate' : 'Insufficient window data for 30d estimate' })
      ] }),
      budgetUsd > 0 ? jsxs('div', { className: 'al-kpi', 'data-insights-budget': 'true', children: [
        jsxs('div', { className: 'al-row', style: { justifyContent: 'space-between', marginBottom: 4 }, children: [
          jsx('div', { className: 'al-kpi-k', style: { marginBottom: 0 }, children: 'Report Budget Threshold' }),
          jsx(Badge, { tone: budgetAlert === 'exceeded' ? 'red' : budgetAlert === 'warning' ? 'yellow' : 'green', 'data-budget-alert': budgetAlert, children: budgetAlert === 'exceeded' ? 'Exceeded' : budgetAlert === 'warning' ? 'Warning' : 'OK' })
        ] }),
        jsx('div', { className: 'al-kpi-v', children: formatUsd(budgetUsd) }),
        jsx('div', { className: 'al-kpi-sub', children: `${formatUsd(totals?.cost_usd)} of ${formatUsd(budgetUsd)} in displayed report` })
      ] }) : null
    ] }),
    byProfile.length ? jsxs('div', { style: { marginBottom: 16 }, 'data-insights-by-profile': 'true', children: [
      jsxs('div', { className: 'al-section-head', children: [
        jsx('h2', { className: 'al-h2', children: 'Profile Comparison (Hermes only)' }),
        jsx('div', { className: 'al-faint', children: 'Hermes profile rows only; host-wide CLI logs are not attributed to profiles.' })
      ] }),
      jsx('div', { className: 'al-table-wrap', children: jsxs('table', { className: 'al-table', children: [
        jsx('thead', { children: jsxs('tr', { children: [
          jsx('th', { children: 'Profile' }),
          jsx('th', { className: 'al-num', children: 'Tokens' }),
          jsx('th', { className: 'al-num', children: 'Est. Cost' }),
          jsx('th', { className: 'al-num', children: 'Share' })
        ] }) }),
        jsx('tbody', { children: byProfile.map(row => {
          const share = totalProfileCost > 0 ? `${((Number(row.cost_usd || 0) / totalProfileCost) * 100).toFixed(1)}%` : '—';
          return jsxs('tr', { children: [
            jsxs('td', { children: [row.profile, row.profile === activeProfile ? jsx('span', { style: { marginLeft: 6 }, children: jsx(Badge, { tone: 'accent', children: 'Active' }) }) : null] }),
            jsx('td', { className: 'al-num', children: formatCompactTokens(row.total_tokens) }),
            jsx('td', { className: 'al-num', style: { fontWeight: 600 }, children: formatUsd(row.cost_usd) }),
            jsx('td', { className: 'al-num', children: share })
          ] }, row.profile);
        }) })
      ] }) })
    ] }) : null
  ] });
}
function AnalyticsSection({ ctx, runtime, scope, safe, enabled }) {
  const [windowKey, setWindowKey] = useState('30d');
  const [customRange, setCustomRange] = useState(() => defaultCustomRange());
  const [metric, setMetric] = useState('cost');
  const [sourceFilter, setSourceFilter] = useState('');
  const [providerFilter, setProviderFilter] = useState('');
  const [accountFilter, setAccountFilter] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [scopeBlocked, setScopeBlocked] = useState(false);
  const [configError, setConfigError] = useState('');
  const [summaryRevision, setSummaryRevision] = useState(0);
  const [exporting, setExporting] = useState('');
  const [exportState, setExportState] = useState(null);
  const client = useQueryClient();
  const isCustom = windowKey === 'custom';
  const customInvalid = isCustom && (!validIsoDate(customRange.startDate) || !validIsoDate(customRange.endDate) || customRange.startDate > customRange.endDate);
  const rangeLabel = analyticsWindowLabel(windowKey, customRange.startDate, customRange.endDate);
  const configQuery = useAnalyticsConfigQuery(ctx, runtime, scope, { enabled: safe && enabled });
  const cfg = configQuery.data?.config ?? {};
  const isActiveProfileOnly = cfg.include_other_profiles !== true && !cfg.selection_unavailable;
  const effectiveAccountFilter = isActiveProfileOnly ? accountFilter : null;
  const effectiveProvider = effectiveAccountFilter ? effectiveAccountFilter.provider : providerFilter;
  const effectiveSource = effectiveAccountFilter ? 'hermes' : sourceFilter;
  const accountsQuery = useAnalyticsAccountsQuery(ctx, runtime, scope, {
    enabled: safe && enabled && isActiveProfileOnly && !scopeBlocked,
    expectedProfile: configQuery.data?.active_profile || scope.targetProfile || scope.profile
  });
  const summaryQuery = useAnalyticsSummaryQuery(ctx, runtime, scope, {
    window: windowKey,
    startDate: customRange.startDate,
    endDate: customRange.endDate,
    source: effectiveSource,
    provider: effectiveProvider,
    account: effectiveAccountFilter?.id || '',
    revision: summaryRevision,
    enabled: safe && enabled && !scopeBlocked
  });
  const saveMutation = useAnalyticsConfigMutation(ctx, runtime, scope, {
    onStart: () => { setScopeBlocked(true); setConfigError(''); setExportState(null); },
    onDone: () => { setSummaryRevision(n => n + 1); setScopeBlocked(false); setConfigError(''); },
    onFail: msg => { setConfigError(msg); }
  });
  const rawSummary = summaryQuery.isError || customInvalid || saveMutation.isPending || summaryQuery.isFetching || scopeBlocked ? null : summaryQuery.data;
  const attributionUnavailable = Boolean(effectiveAccountFilter && rawSummary && rawSummary.account_attribution !== 'observed');
  const exportAttributionBlocked = Boolean(effectiveAccountFilter && rawSummary?.account_attribution !== 'observed');
  const data = attributionUnavailable ? null : rawSummary;
  const tz = detectLocalTimeZone();
  const activeQueryKey = JSON.stringify([scopeKey(scope), summaryRevision, windowKey, isCustom ? customRange.startDate : '', isCustom ? customRange.endDate : '', effectiveSource || 'all', effectiveProvider || 'all', effectiveAccountFilter?.id || 'all', tz]);
  if (runtime.exportGuard) runtime.exportGuard.key = activeQueryKey;
  const visibleExportState = exportState && exportState.queryKey === activeQueryKey ? exportState : null;
  const totals = data?.totals ?? null;
  const buckets = Array.isArray(data?.buckets) ? data.buckets : [];
  const bySource = Array.isArray(data?.by_source) ? data.by_source : [];
  const byProvider = Array.isArray(data?.by_provider) ? data.by_provider : [];
  const byModel = Array.isArray(data?.by_model) ? data.by_model : [];
  const unpriced = Array.isArray(data?.unpriced_models) ? data.unpriced_models : [];
  const analyticsAccounts = isActiveProfileOnly && !accountsQuery.isError && Array.isArray(accountsQuery.data?.accounts) ? accountsQuery.data.accounts : [];
  const maxVal = buckets.reduce((acc, b) => Math.max(acc, metric === 'cost' ? Number(b.cost_usd || 0) : Number(b.total_tokens || 0)), 0) || 1;
  const clearFilters = () => { setAccountFilter(null); setProviderFilter(''); setSourceFilter(''); setExportState(null); };
  const forceRefresh = async () => {
    if (refreshing || customInvalid || scopeBlocked || !current(runtime, scope)) return;
    setRefreshing(true);
    try {
      await verifyCurrent(runtime, scope);
      const qs = buildAnalyticsQueryString({
        window: windowKey, startDate: customRange.startDate, endDate: customRange.endDate,
        source: effectiveSource, provider: effectiveProvider, account: effectiveAccountFilter?.id || '',
        tz, refresh: true
      });
      const fresh = await ctx.rest(`/analytics/summary?${qs}`, { method: 'GET', timeoutMs: 90000 });
      if (current(runtime, scope)) {
        client.setQueryData(['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-summary', summaryRevision, windowKey, isCustom ? customRange.startDate : '', isCustom ? customRange.endDate : '', effectiveSource || 'all', effectiveProvider || 'all', effectiveAccountFilter?.id || 'all', tz], fresh);
      }
    } catch {
      // Surface via query state on next fetch
    } finally {
      setRefreshing(false);
    }
  };
  const runExport = async format => {
    if (exporting || customInvalid || scopeBlocked || exportAttributionBlocked || !current(runtime, scope)) return;
    const capturedAction = typeof SDK.captureGatewayFileDownload === 'function' ? SDK.captureGatewayFileDownload() : null;
    const canCaptureDownload = typeof capturedAction === 'function';
    const requestQueryKey = activeQueryKey;
    const guard = runtime.exportGuard ?? { seq: 0, key: requestQueryKey };
    const reqSeq = ++guard.seq;
    const isFreshRequest = () => current(runtime, scope) && guard.key === requestQueryKey && guard.seq === reqSeq;
    setExporting(format);
    setExportState(null);
    try {
      await verifyCurrent(runtime, scope);
      if (!isFreshRequest()) return;
      const qs = buildAnalyticsQueryString({
        window: windowKey, startDate: customRange.startDate, endDate: customRange.endDate,
        source: effectiveSource, provider: effectiveProvider, account: effectiveAccountFilter?.id || '',
        tz, format
      });
      if (canCaptureDownload) {
        const res = await ctx.rest(`/analytics/export?${qs}`, { method: 'POST', body: {}, timeoutMs: 90000 });
        if (!isFreshRequest()) return;
        if (!res || typeof res.stored_path !== 'string' || !res.stored_path || typeof res.filename !== 'string' || !res.filename) {
          throw new Error('Invalid export response.');
        }
        await capturedAction(res.stored_path, res.filename);
      } else {
        const res = await ctx.rest(`/analytics/export?${qs}`, { method: 'GET', timeoutMs: 90000 });
        if (!isFreshRequest()) return;
        if (!res || typeof res.filename !== 'string' || !res.filename || typeof res.mime !== 'string' || typeof res.base64 !== 'string') {
          throw new Error('Invalid export response.');
        }
        setExportState({
          queryKey: requestQueryKey,
          format,
          filename: res.filename,
          mime: res.mime,
          preview: format === 'csv' ? decodeBase64Utf8(res.base64) : res.base64
        });
      }
    } catch (error) {
      if (isFreshRequest()) {
        const code = errorStatus(error);
        setExportState({
          queryKey: requestQueryKey,
          error: code === 404 ? 'Analytics export is not available on this gateway backend yet.' : 'Could not export analytics report. Retry after refreshing.'
        });
      }
    } finally {
      if (current(runtime, scope) && guard.seq === reqSeq) setExporting('');
    }
  };
  if (scopeBlocked) {
    return jsxs('section', { className: 'al-section', 'aria-label': 'Cost and token analytics', 'data-analytics-panel': 'true', children: [
      jsxs('div', { role: configError ? 'alert' : 'status', className: `al-banner ${configError ? 'al-bad' : 'al-info'}`, children: [
        configError || 'Updating analytics settings on the connected server; previous totals are hidden.',
        configError ? jsx('button', {
          type: 'button', className: 'al-btn', style: { marginLeft: 10 },
          onClick: () => { setSummaryRevision(n => n + 1); setScopeBlocked(false); setConfigError(''); client.invalidateQueries({ queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch, 'analytics-config'] }); },
          children: 'Reload analytics'
        }) : null
      ] }),
      showSettings && configQuery.data ? jsx(AnalyticsSettingsPanel, { configData: configQuery.data, saveMutation }) : null
    ] });
  }
  const activeProfileName = configQuery.data?.active_profile || scope.targetProfile || scope.profile;
  return jsxs('section', { className: 'al-section', 'aria-label': 'Cost and token analytics', 'data-analytics-panel': 'true', children: [
    jsxs('div', { className: 'al-filter-bar', 'data-analytics-filter-bar': 'true', children: [
      jsxs('div', { className: 'al-row', style: { gap: 8 }, children: [
        safe && enabled && !configQuery.isError && configQuery.data?.capabilities?.profile_selection ? jsx(ProfileScopeDropdown, {
          ctx, runtime, scope, configData: configQuery.data, save: saveMutation,
          busy: refreshing || saveMutation.isPending || configQuery.isFetching,
          onBeforeScopeChange: include => { if (include) setAccountFilter(null); setExportState(null); }
        }, scopeKey(scope)) : null,
        jsx(AnalyticsAccountDropdown, {
          accounts: analyticsAccounts,
          providers: byProvider,
          isActiveProfileOnly,
          accountFilter: effectiveAccountFilter,
          providerFilter: effectiveProvider,
          busy: refreshing || saveMutation.isPending,
          onSelectAll: clearFilters,
          onSelectProvider: pid => { setAccountFilter(null); setSourceFilter(''); setProviderFilter(pid); setExportState(null); },
          onSelectAccount: acc => { setAccountFilter(acc); setProviderFilter(acc.provider); setSourceFilter('hermes'); setExportState(null); }
        }),
        jsx('button', {
          type: 'button', className: `al-btn ${effectiveSource === 'hermes' && !effectiveAccountFilter ? 'al-selected' : ''}`,
          'data-analytics-hermes-only': 'true',
          onClick: () => { setAccountFilter(null); setProviderFilter(''); setSourceFilter('hermes'); setExportState(null); },
          children: 'Hermes only'
        }),
        (effectiveSource || effectiveProvider || effectiveAccountFilter) ? jsx('button', {
          type: 'button', className: 'al-btn al-ghost', 'data-analytics-clear-filters': 'true',
          onClick: clearFilters, children: 'Clear filters'
        }) : null
      ] }),
      jsx('div', { className: 'al-faint', children: 'Display filters for analytics only — chat routing and pins do not change.' })
    ] }),
    rawSummary?.config?.selection_unavailable ? jsx('div', { role: 'status', className: 'al-banner al-warn', 'data-selection-unavailable': 'true', children: 'A selected profile is unavailable. Choose a new scope in Profiles. No Hermes profile data is included.' }) : null,
    jsxs('div', { className: 'al-toolbar', children: [
      jsxs('div', { className: 'al-row', children: [
        jsx('div', { className: 'al-seg', children: [
          jsx('button', { type: 'button', className: `al-btn ${metric === 'cost' ? 'al-selected' : ''}`, 'data-analytics-metric': 'cost', onClick: () => setMetric('cost'), children: 'Cost (USD)' }, 'cost'),
          jsx('button', { type: 'button', className: `al-btn ${metric === 'tokens' ? 'al-selected' : ''}`, 'data-analytics-metric': 'tokens', onClick: () => setMetric('tokens'), children: 'Tokens' }, 'tokens')
        ] }),
        jsx('div', { className: 'al-seg', children: ANALYTICS_WINDOWS.map(w => jsx('button', {
          type: 'button', className: `al-btn ${windowKey === w ? 'al-selected' : ''}`, 'data-analytics-window': w,
          onClick: () => { setWindowKey(w); setExportState(null); }, children: w === 'ytd' ? 'YTD' : (w === 'custom' ? 'Custom' : w)
        }, w)) })
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('button', { type: 'button', className: 'al-btn', 'data-analytics-export': 'csv', disabled: Boolean(exporting) || customInvalid || exportAttributionBlocked, onClick: () => runExport('csv'), children: exporting === 'csv' ? 'Exporting…' : 'Export CSV' }),
        jsx('button', { type: 'button', className: 'al-btn', 'data-analytics-export': 'xlsx', disabled: Boolean(exporting) || customInvalid || exportAttributionBlocked, onClick: () => runExport('xlsx'), children: exporting === 'xlsx' ? 'Exporting…' : 'Export Excel' }),
        jsx('button', { type: 'button', className: 'al-btn', 'data-analytics-refresh': 'true', disabled: refreshing || customInvalid || summaryQuery.isFetching, onClick: forceRefresh,
          children: refreshing || summaryQuery.isFetching ? 'Scanning…' : '↻ Rescan logs' }),
        jsx('button', { type: 'button', className: `al-btn ${showSettings ? 'al-selected' : ''}`, 'data-analytics-settings-toggle': 'true',
          onClick: () => setShowSettings(v => !v), children: showSettings ? 'Hide pricing & filters' : 'Pricing, aliases & retention' })
      ] })
    ] }),
    isCustom ? jsxs('div', { className: 'al-row', 'data-analytics-custom-range': 'true', style: { marginBottom: 12 }, children: [
      jsx('label', { className: 'al-faint', children: 'From:' }),
      jsx('input', { type: 'date', className: 'al-input', 'data-analytics-start-date': 'true', value: customRange.startDate, max: customRange.endDate || undefined,
        onChange: e => { setCustomRange(prev => ({ ...prev, startDate: e?.target?.value ?? '' })); setExportState(null); } }),
      jsx('label', { className: 'al-faint', children: 'To:' }),
      jsx('input', { type: 'date', className: 'al-input', 'data-analytics-end-date': 'true', value: customRange.endDate, min: customRange.startDate || undefined,
        onChange: e => { setCustomRange(prev => ({ ...prev, endDate: e?.target?.value ?? '' })); setExportState(null); } }),
      customInvalid ? jsx('span', { className: 'al-faint', role: 'alert', 'data-analytics-range-error': 'true', style: { color: 'var(--ui-red,#dc2626)' }, children: 'Start date must be on or before end date (valid calendar dates required).' }) : null
    ] }) : null,
    visibleExportState?.error ? jsx('div', { role: 'alert', className: 'al-banner al-bad', 'data-export-error': 'true', children: visibleExportState.error }) : null,
    visibleExportState && !visibleExportState.error ? jsxs('div', { className: 'al-export-box', 'data-export-ready': 'true', children: [
      jsxs('div', { className: 'al-row', style: { justifyContent: 'space-between' }, children: [
        jsx('strong', { children: `Export ready: ${visibleExportState.filename} (${visibleExportState.mime})` }),
        jsxs('div', { className: 'al-row', children: [
          typeof ctx.os?.writeClipboard === 'function' ? jsx('button', {
            type: 'button', className: 'al-btn al-primary', 'data-export-copy': 'true',
            onClick: () => ctx.os.writeClipboard(visibleExportState.preview),
            children: 'Copy to clipboard'
          }) : null,
          jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setExportState(null), children: 'Dismiss' })
        ] })
      ] }),
      jsx('div', { className: 'al-faint', children: visibleExportState.format === 'csv' ? 'Select and copy the CSV report below.' : 'Select and copy the base64 Excel (.xlsx) payload below.' }),
      jsx('textarea', {
        className: 'al-textarea', readOnly: true, 'aria-label': `Exported ${visibleExportState.format} content`,
        'data-export-preview': visibleExportState.format, value: visibleExportState.preview
      })
    ] }) : null,
    summaryQuery.isError ? jsx('p', { role: 'alert', className: 'al-banner al-bad', children: 'Analytics request failed. Ensure the gateway runs accounts-limits v5.0+.' }) : null,
    !rawSummary && summaryQuery.isLoading ? jsx('div', { className: 'al-banner al-info', children: 'Scanning local Hermes, Codex, Claude, and agent usage logs…' }) : null,
    attributionUnavailable ? jsxs('div', { role: 'status', className: 'al-banner al-warn', 'data-account-attribution-unavailable': 'true', children: [
      jsx('div', { style: { fontWeight: 600, marginBottom: 6 }, children: `Per-account usage history is unavailable for ${effectiveAccountFilter.label || effectiveAccountFilter.id}.` }),
      jsx('div', { className: 'al-faint', style: { marginBottom: 8 }, children: 'Historical attribution is unknown (not $0). Provider-wide usage is not displayed as individual account usage.' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('button', {
          type: 'button', className: 'al-btn al-primary', 'data-fallback-provider-view': 'true',
          onClick: () => { const p = effectiveAccountFilter.provider; setAccountFilter(null); setSourceFilter(''); setProviderFilter(p); },
          children: `View ${effectiveAccountFilter.provider_label || shortProviderTag(effectiveAccountFilter.provider)} (provider total)`
        }),
        jsx('button', { type: 'button', className: 'al-btn', onClick: clearFilters, children: 'Show all subscriptions' })
      ] })
    ] }) : null,
    data?.retention_clipped ? jsx('div', { className: 'al-banner al-info', 'data-retention-clipped': 'true', children: `Local retention cache is set to ${data.retention_days}d. Raise retention to 365 days or Unlimited under "Pricing, aliases & retention" to keep full history for ${rangeLabel}.` }) : null,
    unpriced.length ? jsx('div', { className: 'al-banner al-warn', children: `Unpriced model(s) detected: ${unpriced.join(', ')}. Add custom pricing or an alias under "Pricing, aliases & retention" to include them in USD totals.` }) : null,
    totals ? jsxs('div', { children: [
      jsxs('div', { className: 'al-kpi-grid', children: [
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: `API-Equivalent Cost (${rangeLabel})` }),
          jsx('div', { className: 'al-kpi-v', 'data-analytics-total-cost': 'true', children: formatUsd(totals.cost_usd) }),
          jsx('div', { className: 'al-kpi-sub', children: (totals.usage_status || data.status) === 'partial' ? 'Partial (some models unpriced)' : `Timezone: ${data.time_zone || 'UTC'}` })
        ] }),
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: `Total Tokens (${rangeLabel})` }),
          jsx('div', { className: 'al-kpi-v', 'data-analytics-total-tokens': 'true', children: formatCompactTokens(totals.total_tokens) }),
          jsx('div', { className: 'al-kpi-sub', children: `In ${formatCompactTokens(totals.input_tokens)} · Out ${formatCompactTokens(totals.output_tokens)}` })
        ] }),
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: 'Prompt Cache Hit Rate' }),
          jsx('div', { className: 'al-kpi-v', 'data-analytics-cache-hit': 'true', children: formatCacheHitRate(totals.cache_hit_rate) }),
          jsx('div', { className: 'al-kpi-sub', children: `Read ${formatCompactTokens(totals.cached_input_tokens)} · Write ${formatCompactTokens(totals.cache_creation_tokens ?? totals.cache_write_tokens)}` })
        ] }),
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: 'Observed Activity' }),
          jsx('div', { className: 'al-kpi-v', children: `${Number(totals.turns || 0).toLocaleString('en-US')} turns` }),
          jsx('div', { className: 'al-kpi-sub', children: `Cache retention: ${data.retention_days === 'unlimited' ? 'Unlimited' : `${data.retention_days ?? 92}d`}` })
        ] })
      ] }),
      data?.insights ? jsx(AnalyticsInsights, { insights: data.insights, totals, activeProfile: activeProfileName }) : null,
      jsxs('div', { className: 'al-chart-card', children: [
        jsxs('div', { className: 'al-section-head', style: { marginBottom: 6 }, children: [
          jsx('div', { style: { fontWeight: 600 }, children: `${metric === 'cost' ? 'API-Equivalent Cost' : 'Token Volume'} over ${rangeLabel}${effectiveAccountFilter ? ` (${effectiveAccountFilter.label || effectiveAccountFilter.id})` : effectiveProvider ? ` (${effectiveProvider})` : effectiveSource ? ` (${effectiveSource})` : ''}` }),
          jsx('div', { className: 'al-faint', children: `Peak: ${metric === 'cost' ? formatUsd(maxVal) : formatCompactTokens(maxVal)}` })
        ] }),
        buckets.length ? jsxs('div', { children: [
          jsx('div', { className: 'al-chart', 'data-analytics-chart': 'true', children: buckets.map(b => {
            const raw = metric === 'cost' ? Number(b.cost_usd || 0) : Number(b.total_tokens || 0);
            const pct = raw > 0 ? Math.max(3, Math.round((raw / maxVal) * 100)) : 0;
            const bDenom = Number(b.input_tokens || 0) + Number(b.cached_input_tokens || 0);
            const bHit = bDenom > 0 ? (Number(b.cached_input_tokens || 0) / bDenom) * 100 : null;
            const tip = `${b.label || b.key}: ${formatUsd(b.cost_usd)} · ${formatCompactTokens(b.total_tokens)} tokens · ${Number(b.turns || 0)} turns · cache ${formatCacheHitRate(bHit)}`;
            return jsx('div', { className: 'al-chart-col', title: tip, children: jsx('div', { className: 'al-chart-bar', style: { height: `${pct}%`, opacity: raw > 0 ? 0.88 : 0.14 } }) }, b.key);
          }) }),
          jsxs('div', { className: 'al-chart-axis', children: [
            jsx('span', { children: buckets[0]?.label || buckets[0]?.key || '' }),
            buckets.length > 2 ? jsx('span', { children: buckets[Math.floor(buckets.length / 2)]?.label || '' }) : null,
            jsx('span', { children: buckets[buckets.length - 1]?.label || buckets[buckets.length - 1]?.key || '' })
          ] })
        ] }) : jsx('div', { className: 'al-faint', children: 'No usage buckets recorded in this window.' })
      ] }),
      byProvider.length ? jsxs('div', { style: { marginBottom: 16 }, children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Hermes Subscriptions & Provider Plugins' }),
          effectiveProvider && !effectiveAccountFilter ? jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setProviderFilter(''), children: 'Clear provider filter' }) : jsx('div', { className: 'al-faint', children: 'Auto-detected from Hermes plugins & state.db; click a provider to filter.' })
        ] }),
        jsx('div', { className: 'al-source-grid', children: byProvider.map(prov => {
          const pid = prov.id;
          const active = !effectiveAccountFilter && effectiveProvider === pid;
          return jsxs('button', {
            type: 'button', className: `al-source-card${active ? ' al-active' : ''}`, 'data-provider-card': pid,
            onClick: () => { setAccountFilter(null); setSourceFilter(''); setProviderFilter(active ? '' : pid); setExportState(null); },
            children: [
              jsxs('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, marginBottom: 4 }, children: [
                jsx('span', { style: { fontWeight: 600 }, children: prov.label || pid }),
                jsx(Badge, { tone: prov.turns > 0 ? 'green' : prov.installed ? 'accent' : '', children: prov.turns > 0 ? `${prov.models_count || 0} model(s)` : prov.installed ? 'Plugin installed' : 'Historical' })
              ] }),
              jsx('div', { style: { fontWeight: 650, fontSize: 14 }, children: metric === 'cost' ? formatUsd(prov.cost_usd) : formatCompactTokens(prov.total_tokens) }),
              jsx('div', { className: 'al-faint', children: `${Number(prov.turns || 0).toLocaleString('en-US')} turns · cache ${formatCacheHitRate(prov.cache_hit_rate)}` })
            ]
          }, pid);
        }) })
      ] }) : null,
      bySource.length ? jsxs('div', { style: { marginBottom: 16 }, children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Sources on the connected host' }),
          effectiveSource && !effectiveAccountFilter ? jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setSourceFilter(''), children: 'Clear source filter' }) : jsx('div', { className: 'al-faint', children: 'Click a source card to filter charts & models.' })
        ] }),
        jsx('div', { className: 'al-source-grid', children: bySource.map(src => {
          const srcId = src.id || src.source;
          const fcount = src.files_scanned ?? src.files ?? 0;
          const active = !effectiveAccountFilter && effectiveSource === srcId;
          return jsxs('button', {
            type: 'button', className: `al-source-card${active ? ' al-active' : ''}`, 'data-source-card': srcId,
            onClick: () => { setAccountFilter(null); setProviderFilter(''); setSourceFilter(active ? '' : srcId); setExportState(null); },
            children: [
              jsxs('div', { style: { display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 6, marginBottom: 4 }, children: [
                jsx('span', { style: { fontWeight: 600 }, children: src.label || srcId }),
                jsx(Badge, { tone: src.turns > 0 ? 'green' : src.installed ? 'accent' : '', children: src.turns > 0 ? `${fcount} file(s)` : src.installed ? 'Detected' : 'Not found' })
              ] }),
              jsx('div', { style: { fontWeight: 650, fontSize: 14 }, children: metric === 'cost' ? formatUsd(src.cost_usd) : formatCompactTokens(src.total_tokens) }),
              jsx('div', { className: 'al-faint', children: `${Number(src.turns || 0).toLocaleString('en-US')} turns · cache ${formatCacheHitRate(src.cache_hit_rate)}` })
            ]
          }, srcId);
        }) })
      ] }) : null,
      jsxs('div', { children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Usage by Model' }),
          jsx('div', { className: 'al-faint', children: `${byModel.length} model(s) in ${rangeLabel}` })
        ] }),
        byModel.length ? jsx('div', { className: 'al-table-wrap', children: jsxs('table', { className: 'al-table', children: [
          jsx('thead', { children: jsxs('tr', { children: [
            jsx('th', { children: 'Model' }),
            jsx('th', { children: 'Sources' }),
            jsx('th', { className: 'al-num', children: 'Turns' }),
            jsx('th', { className: 'al-num', children: 'Input' }),
            jsx('th', { className: 'al-num', children: 'Cache Read' }),
            jsx('th', { className: 'al-num', children: 'Output' }),
            jsx('th', { className: 'al-num', children: 'Cache %' }),
            jsx('th', { className: 'al-num', children: 'Est. Cost' })
          ] }) }),
          jsx('tbody', { children: byModel.map(row => {
            const isUnpriced = Boolean(row.unpriced || row.pricing_source === 'unpriced');
            return jsxs('tr', { children: [
              jsxs('td', { children: [row.model, isUnpriced ? jsx('span', { style: { marginLeft: 6 }, children: jsx(Badge, { tone: 'yellow', children: 'Unpriced' }) }) : null] }),
              jsx('td', { className: 'al-faint', children: Array.isArray(row.sources) ? row.sources.join(', ') : (row.source || '') }),
              jsx('td', { className: 'al-num', children: Number(row.turns || 0).toLocaleString('en-US') }),
              jsx('td', { className: 'al-num', children: formatCompactTokens(row.input_tokens) }),
              jsx('td', { className: 'al-num', children: formatCompactTokens(row.cached_input_tokens) }),
              jsx('td', { className: 'al-num', children: formatCompactTokens(row.output_tokens) }),
              jsx('td', { className: 'al-num', children: formatCacheHitRate(row.cache_hit_rate) }),
              jsx('td', { className: 'al-num', style: { fontWeight: 600 }, children: isUnpriced ? '—' : formatUsd(row.cost_usd) })
            ] }, row.model);
          }) })
        ] }) }) : jsx('div', { className: 'al-faint', children: 'No model usage recorded in this time window.' })
      ] })
    ] }) : null,
    showSettings && configQuery.data ? jsx(AnalyticsSettingsPanel, { configData: configQuery.data, saveMutation }) : null
  ] });
}
function LimitsAccountFilterDropdown({ providers, accounts, value, onChange }) {
  const [open, setOpen] = useState(false);
  const currentLabel = !value || value.kind === 'all'
    ? 'View: All accounts & providers'
    : value.kind === 'provider'
      ? `Provider: ${value.label}`
      : `Account: ${value.label}`;
  const isFiltered = Boolean(value && value.kind !== 'all');
  const onKeyDown = e => { if (e?.key === 'Escape') setOpen(false); };
  return jsxs('div', { className: 'al-filter-bar', 'data-limits-filter-bar': 'true', children: [
    jsxs('div', { className: 'al-row', style: { gap: 8 }, children: [
      jsxs('div', { className: 'al-dd', onKeyDown, children: [
        jsxs('button', {
          type: 'button',
          className: `al-dd-trigger${isFiltered ? ' al-selected' : ''}`,
          'data-limits-filter-dropdown': 'true',
          'aria-haspopup': 'listbox',
          'aria-expanded': open,
          'aria-label': `Filter visible limit cards: ${currentLabel}`,
          onClick: () => setOpen(v => !v),
          children: [
            jsx('span', { className: 'al-dd-label', children: currentLabel }),
            jsx('span', { className: 'al-dd-chev', 'aria-hidden': 'true', children: open ? '▴' : '▾' })
          ]
        }),
        open ? jsxs('div', { className: 'al-dd-panel', role: 'listbox', 'aria-label': 'Filter visible account limit cards', 'data-limits-filter-menu': 'true', children: [
          jsxs('button', {
            type: 'button', role: 'option', 'aria-selected': !isFiltered,
            className: `al-dd-item${!isFiltered ? ' al-selected' : ''}`,
            'data-limits-filter-option': 'all',
            onClick: () => { setOpen(false); onChange({ kind: 'all' }); },
            children: [
              jsx('span', { children: 'All accounts & providers' }),
              !isFiltered ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
            ]
          }),
          providers.length ? jsx('div', { className: 'al-dd-sep' }) : null,
          providers.length ? jsx('div', { className: 'al-dd-group', children: 'Providers' }) : null,
          ...providers.map(p => {
            const sel = value?.kind === 'provider' && value.provider === p.id;
            return jsxs('button', {
              type: 'button', role: 'option', 'aria-selected': sel,
              className: `al-dd-item${sel ? ' al-selected' : ''}`,
              'data-limits-filter-option': `provider::${p.id}`,
              onClick: () => { setOpen(false); onChange({ kind: 'provider', provider: p.id, label: p.label }); },
              children: [
                jsx('span', { children: p.label }),
                sel ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
              ]
            }, `lp-${p.id}`);
          }),
          accounts.length ? jsx('div', { className: 'al-dd-sep' }) : null,
          accounts.length ? jsx('div', { className: 'al-dd-group', children: 'Individual accounts' }) : null,
          ...accounts.map(a => {
            const sel = value?.kind === 'account' && value.provider === a.provider && value.accountKey === a.accountKey;
            return jsxs('button', {
              type: 'button', role: 'option', 'aria-selected': sel,
              className: `al-dd-item${sel ? ' al-selected' : ''}`,
              'data-limits-filter-option': `account::${a.provider}::${a.accountKey}`,
              onClick: () => { setOpen(false); onChange({ kind: 'account', provider: a.provider, accountKey: a.accountKey, label: a.label }); },
              children: [
                jsx('span', { children: a.label }),
                sel ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null
              ]
            }, `la-${a.provider}-${a.accountKey}`);
          })
        ] }) : null
      ] }),
      isFiltered ? jsx('button', {
        type: 'button', className: 'al-btn al-ghost', 'data-limits-filter-reset': 'true',
        onClick: () => onChange({ kind: 'all' }),
        children: 'Show all'
      }) : null
    ] }),
    jsx('div', { className: 'al-faint', children: 'Display filter only — routing modes and per-chat pins are unaffected.' })
  ] });
}
function AccountsPage({ ctx, runtime, scope }) {
  const [activeTab, setActiveTab] = useState('limits');
  const [limitsFilter, setLimitsFilter] = useState({ kind: 'all' });
  const client = useQueryClient();
  const currentScopeKey = scopeKey(scope);
  const resetScopeQueries = () => {
    const filter = { queryKey: ['accounts-limits', scope.connectionId, scope.profile, scope.epoch] };
    if (typeof client.resetQueries === 'function') void client.resetQueries(filter);
    else void client.invalidateQueries?.(filter);
  };
  const retryBackend = () => {
    if (runtime.backendMissing?.get?.() === currentScopeKey) runtime.backendMissing.set(null);
    resetScopeQueries();
  };
  useEffect(() => {
    if (runtime.backendMissing?.get?.() === currentScopeKey) {
      runtime.backendMissing.set(null);
      resetScopeQueries();
    }
  }, [currentScopeKey]);
  const status = useScopedQuery(ctx, runtime, scope, 'status');
  const accountsQuery = useScopedQuery(ctx, runtime, scope, 'accounts');
  const backendMissing = isBackendNotFound(runtime, scope, status) || isBackendNotFound(runtime, scope, accountsQuery);
  const catalogData = allowed(scope) ? accountsQuery.data : null;
  const hasCatalog = Array.isArray(catalogData?.providers);
  const agyProvider = catalogData?.providers?.find(p => p.provider === 'antigravity-subscription-directsdk');
  const claudeProvider = catalogData?.providers?.find(p => p.provider === 'claude-subscription-directsdk-experimental');
  // Only this page mounts usage observers; the persistent status chip never fetches usage.
  const usage = useScopedQuery(ctx, runtime, scope, 'usage', { enabled: !backendMissing });
  const agyQuery = useScopedQuery(ctx, runtime, scope, 'agy', { enabled: !backendMissing && (!hasCatalog || Boolean(agyProvider)) });
  const bindMutation = useSessionBindingMutation(ctx, runtime, scope);
  const recoverMutation = useRecoverMutation(ctx, runtime, scope);
  const ratioMutation = usePoolRatioMutation(ctx, runtime, scope);
  const controlsState = useValue(runtime.usageControls);
  const controlsKey = scopeKey(scope);
  const controls = controlsState.key === controlsKey ? controlsState : { key: controlsKey, details: {}, expanded: {} };
  const change = fn => { if (current(runtime, scope)) {
    const old = runtime.usageControls.get();
    runtime.usageControls.set(fn(old.key === controlsKey ? old : { key: controlsKey, details: {}, expanded: {} }));
  } };
  const validRefreshKeys = new Set([
    ...USAGE_KEYS,
    ...(status.data?.accounts ?? []).map(a => a.key).filter(Boolean),
    ...(usage.data?.accounts ?? []).map(a => a.key).filter(Boolean),
    ...(catalogData?.providers ?? []).map(p => p.provider).filter(Boolean),
  ]);
  const refresh = async account => {
    if (!current(runtime, scope) || (account !== 'all' && !validRefreshKeys.has(account))) return;
    const old = runtime.usageControls.get();
    if (old.key === controlsKey && old.details[account]?.loading) return;
    change(state => ({ ...state, details: { ...state.details, [account]: { loading: true, error: false } } }));
    const key = queryKey(scope, 'usage');
    try {
      await verifyCurrent(runtime, scope);
      assertCurrent(runtime, scope);
      const path = account === 'all' ? '/usage?refresh=true' : `/usage?account=${encodeURIComponent(account)}&refresh=true`;
      const result = await ctx.rest(path, { method: 'GET', timeoutMs: account === 'all' ? 90000 : 60000 });
      assertCurrent(runtime, scope);
      if (!result || !Array.isArray(result.accounts) || (account !== 'all' && (result.accounts.length !== 1 || result.accounts[0].key !== account))) throw new Error('Invalid usage response');
      assertCurrent(runtime, scope);
      client.setQueryData(key, previous => mergeUsage(previous, result));
      assertCurrent(runtime, scope);
      change(state => ({ ...state, details: { ...state.details, [account]: { loading: false, error: false } } }));
    } catch (error) {
      if (current(runtime, scope)) change(state => ({ ...state, details: { ...state.details, [account]: { loading: false, error: true } } }));
    }
  };
  const toggle = account => change(state => ({ ...state, expanded: { ...state.expanded, [account]: !state.expanded[account] } }));
  const mutation = useModeMutation(ctx, runtime, scope);
  const pending = useValue(runtime.pending);
  const notice = useValue(runtime.message);
  const reason = blocked(scope, status);
  const safe = allowed(scope);
  const data = safe && status.data?.profile === scope.targetProfile ? status.data : null;
  const agyData = safe && agyQuery.data?.profile === scope.targetProfile ? agyQuery.data : null;
  const codexRatioText = formatRatio(data?.pool_ratio);
  const agyRatioText = formatRatio(agyData?.pool_ratio);
  const message = notice?.key === scopeKey(scope) ? notice.text : '';
  const usageRows = safe ? (usage.data?.accounts ?? []) : [];
  const allControls = { ...controls, refresh, toggle };
  const roles = codexRoles(data, Date.now(), spentKeys(usageRows));
  const codexCount = data?.accounts?.length ?? 0;
  const codexNow = data ? (data.strategy === 'round_robin' && codexCount >= 2
    ? (codexCount === 2 ? (data.mode === 'pool_ba' ? `A + B (${codexRatioText} · B→A)` : `A + B (${codexRatioText} · A→B)`) : `Pool (${codexCount} accts · ${data.primary || data.accounts[0]?.key || 'A'} primary ${codexRatioText})`)
    : (() => {
      const key = Object.keys(roles).find(k => roles[k] === 'in_use');
      const label = data.accounts.find(a => a.key === key)?.label;
      return key ? `Account ${key}${label ? ` · ${label}` : ''}` : 'None available';
    })()) : 'Unknown';
  const claudeAccounts = Array.isArray(claudeProvider?.accounts) && claudeProvider.accounts.length ? claudeProvider.accounts : null;
  const claudeUsage = usageRows.find(r => r.key === 'claude');
  const showAgy = !hasCatalog || Boolean(agyProvider) || Boolean(agyData?.accounts?.some(a => a.saved));
  const showClaude = !hasCatalog || Boolean(claudeProvider) || Boolean(claudeUsage?.available);
  const claudeLinked = Boolean(claudeAccounts?.length || claudeUsage?.available);
  const extraProviders = (catalogData?.providers ?? []).filter(p => !['openai-codex', 'antigravity-subscription-directsdk', 'claude-subscription-directsdk-experimental'].includes(p.provider));
  const limitsProviderOptions = [
    { id: 'openai-codex', label: 'OpenAI Codex' },
    ...(showAgy ? [{ id: 'antigravity-subscription-directsdk', label: 'Antigravity' }] : []),
    ...(showClaude ? [{ id: 'claude-subscription-directsdk-experimental', label: 'Claude' }] : []),
    ...extraProviders.map(p => ({ id: p.provider, label: p.label || p.provider }))
  ];
  const limitsAccountOptions = [
    ...(data?.accounts ?? []).map(a => ({ provider: 'openai-codex', accountKey: a.key, label: `Codex ${a.key}${a.label ? ` · ${a.label}` : ''}` })),
    ...(showAgy ? (agyData?.accounts ?? AGY_KEYS.map(k => ({ key: k }))).map(a => ({ provider: 'antigravity-subscription-directsdk', accountKey: a.key, label: `Antigravity ${a.key}${a.key === 'A' ? ' (main)' : ' (secondary)'}` })) : []),
    ...(showClaude ? (claudeAccounts ?? [{ key: 'claude', label: claudeUsage?.label || 'Claude subscription' }]).map(a => ({ provider: 'claude-subscription-directsdk-experimental', accountKey: a.key || 'claude', label: `Claude · ${a.label || a.key}` })) : []),
    ...extraProviders.flatMap(p => (p.accounts ?? []).map(a => ({ provider: p.provider, accountKey: a.id || a.key, label: `${p.label || p.provider} · ${a.label || a.key || a.id}` })))
  ];
  const showSection = provId => limitsFilter.kind === 'all' || limitsFilter.provider === provId;
  const sectionAccountFilter = provId => (limitsFilter.kind === 'account' && limitsFilter.provider === provId ? limitsFilter.accountKey : null);
  const visibleExtraProviders = extraProviders.filter(p => showSection(p.provider));
  const visibleClaudeAccounts = claudeAccounts
    ? (sectionAccountFilter('claude-subscription-directsdk-experimental')
      ? claudeAccounts.filter(a => a.key === sectionAccountFilter('claude-subscription-directsdk-experimental') || a.id === sectionAccountFilter('claude-subscription-directsdk-experimental'))
      : claudeAccounts)
    : null;
  const pinnedSessions = Object.entries(catalogData?.bindings ?? {}).flatMap(([sid, entry]) =>
    Object.entries(entry?.providers ?? {}).map(([prov, acct]) => ({ sid, prov, acct, rt: catalogData?.runtime?.[sid]?.[prov] ?? null }))
  );
  const hooks = data?.runtime_hooks;
  const hooksWarning = hooks && (hooks.installed === false || hooks.version_mismatch === true || hooks.stale === true)
    ? (hooks.version_mismatch
      ? `Gateway runtime hooks version mismatch (${hooks.plugin_version || 'unknown'} vs ${data.plugin_version || 'current'}). Restart the Hermes gateway so per-chat pinning and weighted pooling match the dashboard.`
      : 'Gateway runtime hooks are not active on this host. Read-only limits and A/B priority switching still work, but per-chat pinning and weighted pooling require enabling and restarting the gateway plugin.')
    : '';
  const pill = (k, v, live) => jsxs('div', { className: 'al-pill', children: [
    live ? jsx('span', { className: 'al-dot' }) : null,
    jsxs('div', { children: [jsx('div', { className: 'al-pill-k', children: k }), jsx('div', { className: 'al-pill-v', children: v })] })
  ] }, k);
  return jsxs('main', { 'aria-label': 'Accounts & Limits', className: 'al-page', style: { overflow: 'auto', height: '100%' }, children: [
    jsx('style', { children: CSS }),
    jsxs('div', { className: 'al-top', children: [
      jsxs('div', { children: [
        jsx('h1', { className: 'al-h1', children: 'Accounts & Limits' }),
        jsx('div', { className: 'al-faint', children: `Connection: ${scope.connectionId ?? 'Unresolved'} · Profile: ${scope.profile ?? 'Unresolved'}` })
      ] }),
      safe && !backendMissing && activeTab === 'limits' ? jsx('button', { type: 'button', className: 'al-btn', 'data-refresh': 'all', disabled: Boolean(controls.details.all?.loading), onClick: () => refresh('all'), children: controls.details.all?.loading ? 'Refreshing…' : '↻ Refresh all usage' }) : null
    ] }),
    !backendMissing ? jsxs('div', { className: 'al-tabs', role: 'tablist', 'aria-label': 'Accounts & Limits sections', children: [
      jsx('button', { type: 'button', role: 'tab', 'aria-selected': activeTab === 'limits', 'data-view-tab': 'limits', className: `al-tab ${activeTab === 'limits' ? 'al-active' : ''}`, onClick: () => setActiveTab('limits'), children: 'Limits & Routing' }),
      jsx('button', { type: 'button', role: 'tab', 'aria-selected': activeTab === 'analytics', 'data-view-tab': 'analytics', className: `al-tab ${activeTab === 'analytics' ? 'al-active' : ''}`, onClick: () => setActiveTab('analytics'), children: 'Cost & Tokens (90d)' })
    ] }) : null,
    backendMissing ? jsxs('div', { role: 'alert', className: 'al-banner al-warn', 'data-backend-missing': 'true', style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }, children: [
      jsx('span', { children: 'Accounts & Limits backend is not installed or not enabled on this gateway host (HTTP 404). Install and enable the accounts-limits plugin on this gateway (or switch to the gateway connection where it is installed), then retry.' }),
      jsx('button', { type: 'button', className: 'al-btn', 'data-retry-backend': 'true', onClick: retryBackend, children: '↻ Retry connection' })
    ] }) : activeTab === 'analytics' ? jsxs('div', { children: [
      message ? jsx('p', { role: 'status', 'aria-live': 'polite', className: 'al-banner al-info', children: message }) : null,
      jsx(AnalyticsSection, { ctx, runtime, scope, safe, enabled: activeTab === 'analytics' }, currentScopeKey)
    ] }) : jsxs('div', { children: [
      jsxs('div', { className: 'al-summary', 'aria-label': 'Accounts in use', children: [
        pill('Codex in use', codexNow, Boolean(data && codexCount > 0)),
        showAgy ? pill('Antigravity live', agyData?.mode === 'pool_ab' ? `A + B (${agyRatioText} · A→B)` : agyData?.mode === 'pool_ba' ? `A + B (${agyRatioText} · B→A)` : agyData?.active ? `Antigravity ${agyData.active}${agyData.active === 'A' ? ' (main)' : ' (secondary)'}` : 'Unknown', Boolean(agyData?.active || agyData?.mode === 'pool_ab' || agyData?.mode === 'pool_ba')) : null,
        showClaude ? pill('Claude', claudeAccounts && claudeAccounts.length > 1 ? `${claudeAccounts.length} accounts linked` : claudeLinked ? 'Subscription' : 'Not linked', claudeLinked) : null
      ] }),
      jsx(LimitsAccountFilterDropdown, { providers: limitsProviderOptions, accounts: limitsAccountOptions, value: limitsFilter, onChange: setLimitsFilter }),
      reason ? jsx('p', { role: status.isError ? 'alert' : 'status', className: `al-banner ${status.isError ? 'al-bad' : 'al-info'}`, children: reason }) : null,
      hooksWarning ? jsx('p', { role: 'status', className: 'al-banner al-warn', 'data-hooks-warning': 'true', children: hooksWarning }) : null,
      message ? jsx('p', { role: 'status', 'aria-live': 'polite', className: 'al-banner al-info', children: message }) : null,
      pending ? jsx('p', { role: 'status', className: 'al-faint', children: 'Saving…' }) : null,
      !safe ? jsx('p', { className: 'al-banner al-warn', children: 'Usage hidden until a verified profile/gateway connection is active.' }) : null,
      safe && usage.isError ? jsx('p', { role: 'alert', className: 'al-banner al-bad', children: 'Usage request failed; any displayed cached values may be stale.' }) : null,
      safe && controls.details.all?.error ? jsx('p', { role: 'alert', className: 'al-banner al-bad', children: 'Refresh all failed; showing last known usage.' }) : null,
      safe && usage.data && isStale(usage.data.fetched_at, 120000) ? jsx('p', { role: 'status', className: 'al-banner al-warn', children: 'Usage snapshot is stale.' }) : null,
      showSection('openai-codex') ? jsx(CodexSection, { data, reason, busy: Boolean(pending || mutation.isPending), mutation, recoverMutation, ratioMutation, runtime, scope, usageRows, controls: allControls, filterAccount: sectionAccountFilter('openai-codex') }) : null,
      showAgy && showSection('antigravity-subscription-directsdk') ? jsx(AgySection, { ctx, runtime, scope, safe, pending, usageRows, controls: allControls, ratioMutation, filterAccount: sectionAccountFilter('antigravity-subscription-directsdk') }) : null,
      showClaude && showSection('claude-subscription-directsdk-experimental') ? jsxs('section', { className: 'al-section', 'aria-label': 'Claude', children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Claude' }),
          jsx('div', { className: 'al-faint', children: 'Claude subscription credentials detected on this gateway host.' })
        ] }),
        jsx('div', { className: 'al-grid', children: visibleClaudeAccounts && visibleClaudeAccounts.length > 0 && claudeAccounts && claudeAccounts.length > 1
          ? visibleClaudeAccounts.map(acct => jsx(AccountCard, {
            letter: String(acct.key || 'C').slice(0, 2).toUpperCase(), on: acct.status === 'ok',
            title: acct.label || `Claude ${acct.key}`,
            subtitle: acct.default ? 'Default ~/.claude login' : `Isolated slot (${acct.key})`,
            badges: [acct.status === 'cooldown' ? jsx(Badge, { tone: 'yellow', children: 'Cooldown' }, 'cd') : jsx(Badge, { tone: 'green', dot: true, children: 'Ready' }, 'ok')],
            usage: acct.default ? jsx(UsageBlock, { usageKey: 'claude', account: claudeUsage, controls: allControls }) : null
          }, acct.key))
          : jsx(AccountCard, { letter: 'C', on: claudeLinked, title: claudeUsage?.label ?? 'Claude subscription',
            subtitle: claudeLinked ? 'Single subscription account' : 'No Claude login linked',
            badges: [claudeLinked ? jsx(Badge, { tone: 'green', dot: true, children: 'In use' }, 'use') : jsx(Badge, { children: 'Not linked' }, 'nl')],
            usage: jsx(UsageBlock, { usageKey: 'claude', account: claudeUsage, controls: allControls }) }) })
      ] }) : null,
      visibleExtraProviders.length ? jsxs('section', { className: 'al-section', 'aria-label': 'Other linked providers and plugins', children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Other linked providers & plugins' }),
          jsx('div', { className: 'al-faint', children: 'Auto-detected from installed Hermes provider plugins and auth.json.' })
        ] }),
        jsx('div', { className: 'al-grid', children: visibleExtraProviders.map(p => {
          const pUsage = usageRows.find(r => r.key === p.provider || r.provider === p.provider);
          const isPlugin = p.kind === 'provider_plugin';
          const filtAcc = sectionAccountFilter(p.provider);
          const matchingAccounts = filtAcc ? (p.accounts ?? []).filter(a => a.id === filtAcc || a.key === filtAcc) : (p.accounts ?? []);
          const subtitle = isPlugin
            ? `${p.provider} · installed Hermes provider plugin`
            : `${matchingAccounts.length} account(s) auto-detected in auth.json`;
          const showMeters = Boolean(pUsage || p.has_usage_hook);
          return jsx(AccountCard, {
            letter: shortProviderTag(p.provider).slice(0, 2).toUpperCase(), on: true,
            title: p.label || p.provider,
            subtitle,
            badges: [jsx(Badge, { tone: 'green', dot: true, children: isPlugin ? 'Plugin' : 'Linked' }, 'lk')],
            usage: showMeters
              ? jsx(UsageBlock, { usageKey: p.provider, account: pUsage, controls: allControls })
              : jsx('div', { className: 'al-faint', children: matchingAccounts.map(a => `${a.label} (${a.status})`).join(' · ') || 'Configured in Hermes' })
          }, p.provider);
        }) })
      ] }) : null,
      pinnedSessions.length ? jsxs('section', { className: 'al-section', 'aria-label': 'Per-chat account pins', children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Per-chat account pins' }),
          jsx('div', { className: 'al-faint', children: 'Pinned chats run on their chosen account in parallel and auto-failover if that account hits its limit.' })
        ] }),
        jsx('div', { className: 'al-grid', children: pinnedSessions.map(item => jsxs('div', { className: 'al-panel', style: { marginTop: 0 }, children: [
          jsxs('div', { children: [
            jsx('div', { style: { fontWeight: 600 }, children: `Chat ${item.sid}` }),
            jsx('div', { className: 'al-faint', children: `${shortProviderTag(item.prov)} → Account ${item.acct}${item.rt?.failed_over ? ` · ⚡ Auto-failed over to ${item.rt.active}` : ''}` })
          ] }),
          jsx('button', {
            type: 'button', className: 'al-btn', 'data-clear-session-binding': `${item.sid}:${item.prov}`,
            disabled: bindMutation.isPending,
            onClick: () => bindMutation.mutate({ storedSessionId: item.sid, sessionId: item.sid, provider: item.prov, account: null }),
            children: 'Reset to Auto'
          })
        ] }, `${item.sid}:${item.prov}`)) })
      ] }) : null
    ] }),
    jsx('footer', { className: 'al-footer', children: `${EFFECT} Existing agents and in-flight work are unaffected; no hot reload or restart is claimed. Read-only usage is cached for 30 seconds; reset times are shown in your local timezone.` })
  ] });
}
function StatusChip({ ctx, runtime }) {
  const scope = useValue(runtime.scope);
  const query = useScopedQuery(ctx, runtime, scope, 'status');
  const missing = isBackendNotFound(runtime, scope, query);
  const reason = blocked(scope, query);
  const label = missing
    ? 'backend not installed'
    : reason
      ? (allowed(scope) ? 'unavailable / stale' : 'offline')
      : query.data.mode === 'none'
        ? 'no Codex linked'
        : `Codex ${modeLabel(query.data.mode, query.data.pool_ratio)}`;
  return jsx('button', { type: 'button', style: { color: 'var(--ui-text-secondary)', padding: '0 6px' },
    title: missing ? 'Install accounts-limits on the gateway host' : (reason || 'Open Accounts & Limits'), onClick: () => host.navigate(PATH),
    children: `Accounts · ${label}` });
}
function PageRoot({ ctx, runtime }) {
  const scope = useValue(runtime.scope);
  // Remount mutation state on source/profile changes, including switch-away-and-back.
  return jsx(AccountsPage, { ctx, runtime, scope }, scopeKey(scope));
}
export default {
  id: 'accounts-limits', name: 'Accounts & Limits', version: '5.2.0', defaultEnabled: false,
  register(ctx) {
    const read = () => {
      const owner = host.state.focusedSessionOwner?.get?.();
      const hasOwner = Boolean(owner && typeof owner === 'object');
      return {
        profile: (hasOwner && owner.profile) || host.state.profile.get(),
        connectionId: (hasOwner && owner.connectionId) || host.state.connectionId.get()
      };
    };
    const runtime = { alive: true, emptyAtom: atom(null), backendMissing: atom(null), scope: atom({ ...read(), epoch: 0, routeVerified: false, targetProfile: null }), pending: atom(false), message: atom(null), usageControls: atom({ key: '', details: {}, expanded: {} }), agyStopWorkers: atom(false), exportGuard: { seq: 0, key: '' } };
    const resolveRoutes = async () => {
      const captured = runtime.scope.get();
      try {
        const routes = await host.profileRoutes();
        if (runtime.alive && scopeKey(runtime.scope.get()) === scopeKey(captured)) {
          const route = findRoute(captured, routes);
          runtime.scope.set({ ...captured, routeVerified: Boolean(route), targetProfile: route?.targetProfile ?? null });
        }
      } catch {
        if (runtime.alive && scopeKey(runtime.scope.get()) === scopeKey(captured)) runtime.scope.set({ ...captured, routeVerified: false, targetProfile: null });
      }
    };
    const update = () => {
      const previous = runtime.scope.get(), next = read();
      if (previous.profile !== next.profile || previous.connectionId !== next.connectionId) {
        runtime.backendMissing.set(null);
        runtime.exportGuard.seq += 1;
        runtime.exportGuard.key = '';
        runtime.scope.set({ ...next, epoch: previous.epoch + 1, routeVerified: false, targetProfile: null });
        void resolveRoutes();
      }
    };
    void resolveRoutes();
    ctx.onDispose(host.state.profile.listen(update));
    ctx.onDispose(host.state.connectionId.listen(update));
    if (typeof host.state.focusedSessionOwner?.listen === 'function') {
      ctx.onDispose(host.state.focusedSessionOwner.listen(update));
    }
    ctx.onDispose(() => { runtime.alive = false; });
    const entries = [
      { id: 'page', area: ROUTES_AREA, title: 'Accounts & Limits', data: { path: PATH }, render: () => jsx(PageRoot, { ctx, runtime }) },
      { id: 'nav', area: SIDEBAR_NAV_AREA, data: { path: PATH, label: 'Accounts & Limits', codicon: 'account' } },
      { id: 'status', area: STATUSBAR_AREAS.right, order: 125, render: () => jsx(StatusChip, { ctx, runtime }) },
      { id: 'open', area: PALETTE_AREA, data: { id: 'accounts-limits.open', label: 'Open Accounts & Limits', keywords: ['accounts', 'limits', 'usage', 'pool'], run: () => host.navigate(PATH) } }
    ];
    if (COMPOSER_AREAS?.actions) {
      entries.push({ id: 'composer-account', area: COMPOSER_AREAS.actions, order: 40, render: () => jsx(ComposerAccountControl, { ctx, runtime }) });
    }
    if (SESSION_ROW_AREAS?.trailing) {
      entries.push({ id: 'session-account-badge', area: SESSION_ROW_AREAS.trailing, order: 50, data: { render: ({ sessionId }) => jsx(SessionAccountBadge, { ctx, runtime, sessionId }) } });
    }
    ctx.registerMany(entries);
  }
};
