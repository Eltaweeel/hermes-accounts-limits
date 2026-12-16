import {
  host, useValue, useQuery, useMutation, useQueryClient,
  ROUTES_AREA, SIDEBAR_NAV_AREA, STATUSBAR_AREAS, PALETTE_AREA,
} from '@hermes/plugin-sdk';
import { useEffect, useState } from 'react';
import { jsx, jsxs } from 'react/jsx-runtime';

const STYLE_ID = 'accounts-limits-catalog-css';
const WINDOWS = ['24h', '7d', '30d', '90d', 'ytd', 'custom'];
const RATIO_PRESETS = [[50, 50], [60, 40], [70, 30], [80, 20], [90, 10]];
const STRATEGY_LABELS = {
  fill_first: 'Fill first',
  round_robin: 'Round robin',
  least_used: 'Least used',
  random: 'Random',
};

const CSS = `
.alc-page{max-width:1080px;margin:0 auto;padding:24px 28px 48px;color:var(--foreground);font-size:13px;line-height:1.45}
.alc-header{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:14px;margin-bottom:18px}
.alc-title{font-size:20px;font-weight:700;letter-spacing:-.01em;margin:0}
.alc-sub{color:var(--muted-foreground);font-size:12px;margin:3px 0 0}
.alc-tabs,.alc-seg{display:inline-flex;gap:4px;padding:3px;border-radius:10px;border:1px solid var(--border);background:color-mix(in srgb,var(--card) 75%,transparent)}
.alc-btn{appearance:none;border:1px solid var(--border);background:var(--card);color:var(--foreground);padding:5px 11px;border-radius:7px;font-size:12px;font-weight:500;cursor:pointer;transition:background .15s,border-color .15s}
.alc-btn:hover:not(:disabled){background:var(--accent)}
.alc-btn:disabled{opacity:.5;cursor:not-allowed}
.alc-tab{border:none;background:transparent;padding:5px 12px;border-radius:7px;color:var(--muted-foreground);font-weight:500;cursor:pointer}
.alc-tab.alc-on,.alc-btn.alc-on{background:var(--primary,#3b82f6);color:var(--primary-foreground,#fff);border-color:transparent}
.alc-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:16px}
.alc-card{border:1px solid var(--border);border-radius:12px;background:var(--card);padding:14px 16px;margin-bottom:14px}
.alc-card-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;margin-bottom:12px}
.alc-card-title{font-size:14px;font-weight:650;margin:0}
.alc-kpi-label{font-size:11px;color:var(--muted-foreground);text-transform:uppercase;letter-spacing:.04em}
.alc-kpi-val{font-size:22px;font-weight:700;margin-top:4px;font-variant-numeric:tabular-nums}
.alc-kpi-sub{font-size:11px;color:var(--muted-foreground);margin-top:2px}
.alc-bar-track{height:8px;border-radius:99px;background:color-mix(in srgb,var(--border) 70%,transparent);overflow:hidden}
.alc-bar-fill{height:100%;border-radius:99px;background:var(--primary,#3b82f6);transition:width .25s ease}
.alc-bar-fill.warn{background:#f59e0b}
.alc-bar-fill.danger{background:#ef4444}
.alc-row{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 0;border-top:1px solid color-mix(in srgb,var(--border) 60%,transparent)}
.alc-row:first-of-type{border-top:none}
.alc-pill{display:inline-flex;align-items:center;gap:5px;padding:2px 8px;border-radius:99px;font-size:11px;font-weight:600;border:1px solid var(--border);background:color-mix(in srgb,var(--accent) 55%,transparent)}
.alc-pill.ok{color:#16a34a;border-color:color-mix(in srgb,#16a34a 35%,var(--border))}
.alc-pill.warn{color:#d97706;border-color:color-mix(in srgb,#d97706 35%,var(--border))}
.alc-pill.err{color:#dc2626;border-color:color-mix(in srgb,#dc2626 35%,var(--border))}
.alc-chart{display:flex;align-items:flex-end;gap:3px;height:140px;padding:12px 4px 4px;border-bottom:1px solid var(--border)}
.alc-bar-col{flex:1;min-width:4px;display:flex;flex-direction:column;align-items:center;justify-content:flex-end;height:100%}
.alc-bar-rect{width:100%;max-width:22px;border-radius:4px 4px 0 0;background:var(--primary,#3b82f6);min-height:2px;opacity:.88}
.alc-bar-rect:hover{opacity:1}
.alc-table{width:100%;border-collapse:collapse;font-size:12px;font-variant-numeric:tabular-nums}
.alc-table th{text-align:left;font-weight:600;color:var(--muted-foreground);padding:7px 8px;border-bottom:1px solid var(--border)}
.alc-table td{padding:7px 8px;border-bottom:1px solid color-mix(in srgb,var(--border) 50%,transparent)}
.alc-table th.num,.alc-table td.num{text-align:right}
.alc-input{border:1px solid var(--border);background:var(--background,transparent);color:var(--foreground);border-radius:7px;padding:5px 8px;font-size:12px}
.alc-notice{padding:10px 12px;border-radius:9px;border:1px solid var(--border);background:color-mix(in srgb,var(--accent) 45%,transparent);font-size:12px;margin-bottom:12px}
.alc-sched{display:flex;flex-wrap:wrap;gap:3px;margin-top:8px}
.alc-dot{width:12px;height:12px;border-radius:3px;font-size:9px;display:inline-flex;align-items:center;justify-content:center;font-weight:700}
.alc-dot.p0{background:var(--primary,#3b82f6);color:#fff}
.alc-dot.p1{background:color-mix(in srgb,var(--muted-foreground) 35%,transparent);color:var(--foreground)}
.alc-faint{color:var(--muted-foreground);font-size:12px}
.alc-chip{appearance:none;border:none;background:transparent;color:inherit;font:inherit;cursor:pointer;display:inline-flex;align-items:center;gap:5px;padding:2px 6px;border-radius:5px}
.alc-chip:hover{background:var(--accent)}
`;

function injectCss() {
  if (typeof document === 'undefined') return;
  if (document.getElementById(STYLE_ID)) return;
  const el = document.createElement('style');
  el.id = STYLE_ID;
  el.textContent = CSS;
  document.head.appendChild(el);
}

function useScope() {
  const conn = useValue(host.state.connectionId);
  const prof = useValue(host.state.profile);
  const owner = useValue(host.state.focusedSessionOwner ?? host.state.profile);
  return makeScope(owner, conn, prof);
}

function makeScope(owner, conn, prof) {
  const connection = owner?.connectionId || conn || 'current';
  const profile = owner?.profile || prof || 'default';
  return { key: JSON.stringify([connection, profile]), connection, profile };
}

function currentScope() {
  return makeScope(host.state.focusedSessionOwner?.get(), host.state.connectionId.get(), host.state.profile.get()).key;
}

async function scopedRest(ctx, scope, path, options) {
  if (scope.key !== currentScope()) throw new Error('Connection changed');
  const result = await ctx.rest(path, options);
  if (scope.key !== currentScope()) throw new Error('Connection changed');
  return result;
}

function fmtUsd(v) {
  const n = Number(v);
  if (!Number.isFinite(n)) return '$0.00';
  if (n >= 100) return `$${n.toFixed(2)}`;
  if (n >= 1) return `$${n.toFixed(2)}`;
  return `$${n.toFixed(4)}`;
}

function fmtTokens(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n <= 0) return '0';
  if (n >= 1e9) return `${(n / 1e9).toFixed(2)}B`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(2)}M`;
  if (n >= 1e3) return `${(n / 1e3).toFixed(1)}K`;
  return String(Math.round(n));
}

function fmtCachePct(v) {
  if (v == null) return '—';
  const n = Number(v);
  if (!Number.isFinite(n)) return '—';
  return `${n.toFixed(1)}%`;
}

function fmtReset(iso) {
  if (!iso) return '';
  const ms = Date.parse(iso) - Date.now();
  if (!Number.isFinite(ms)) return '';
  if (ms <= 0) return 'resetting';
  const mins = Math.round(ms / 60000);
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  if (hrs >= 24) return `${Math.floor(hrs / 24)}d ${hrs % 24}h`;
  return hrs > 0 ? `${hrs}h ${remM}m` : `${remM}m`;
}

function barClass(used) {
  if (used >= 90) return 'alc-bar-fill danger';
  if (used >= 75) return 'alc-bar-fill warn';
  return 'alc-bar-fill';
}

function PoolRatioEditor({ provider, ratio, onSave, pending }) {
  const curP = ratio?.primary_pct ?? 70;
  const curS = ratio?.secondary_pct ?? 30;
  const [customP, setCustomP] = useState(String(curP));
  useEffect(() => { setCustomP(String(curP)); }, [curP]);
  const sched = Array.isArray(ratio?.schedule_preview) ? ratio.schedule_preview : [];
  const parsed = parseInt(customP, 10);
  const customValid = Number.isInteger(parsed) && parsed >= 5 && parsed <= 95;

  return jsxs('div', { style: { marginTop: 10, paddingTop: 10, borderTop: '1px solid color-mix(in srgb,var(--border) 60%,transparent)' }, children: [
    jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }, children: [
      jsxs('div', { children: [
        jsx('strong', { children: 'Weighted ratio preview (not enforced)' }),
        jsx('span', { className: 'alc-faint', style: { marginLeft: 8 }, children: `Primary ${curP}% / Secondary ${curS}%` }),
      ] }),
      jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6 }, children: [
        ...RATIO_PRESETS.map(([p, s]) => jsx('button', {
          type: 'button',
          disabled: pending,
          className: `alc-btn ${curP === p && curS === s ? 'alc-on' : ''}`,
          onClick: () => onSave({ provider, primary_pct: p, secondary_pct: s }),
          children: `${p}/${s}`,
        }, `${p}/${s}`)),
        jsx('input', {
          type: 'number', min: 5, max: 95, step: 1, value: customP,
          className: 'alc-input', style: { width: 64 },
          'aria-label': `Custom primary percent for ${provider}`,
          onChange: e => setCustomP(e.target.value),
        }),
        jsx('button', {
          type: 'button',
          disabled: pending || !customValid,
          className: 'alc-btn',
          onClick: () => { if (customValid) onSave({ provider, primary_pct: parsed, secondary_pct: 100 - parsed }); },
          children: 'Apply',
        }),
      ] }),
    ] }),
    sched.length > 0 ? jsxs('div', { className: 'alc-sched', title: 'Deterministic interleaved slot schedule (1=Primary, 2=Secondary)', children: [
      jsx('span', { className: 'alc-faint', style: { marginRight: 6 }, children: 'Schedule:' }),
      ...sched.slice(0, 20).map((slot, i) => jsx('span', {
        className: `alc-dot ${slot === 0 ? 'p0' : 'p1'}`,
        children: slot === 0 ? '1' : '2',
      }, i)),
    ] }) : null,
  ] });
}

function LimitsTab({ ctx, scope }) {
  const qc = useQueryClient();
  const [banner, setBanner] = useState('');

  const statusQ = useQuery({
    queryKey: ['accounts-limits', 'status', scope.key],
    queryFn: () => scopedRest(ctx, scope, '/status'),
    retry: false,
  });
  const usageQ = useQuery({
    queryKey: ['accounts-limits', 'usage', scope.key],
    queryFn: () => scopedRest(ctx, scope, '/usage', { timeoutMs: 90000 }),
    enabled: statusQ.data?.edition === 'catalog' && !statusQ.isError,
    retry: false,
  });

  const ratioMut = useMutation({
    mutationFn: body => scopedRest(ctx, scope, '/pool/ratio', { method: 'POST', body }),
    onSuccess: res => {
      if (scope.key !== currentScope()) return;
      setBanner(`Saved ${res.provider} ratio preview: ${res.pool_ratio?.label ?? ''}`);
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'status', scope.key] });
    },
    onError: err => { if (scope.key === currentScope()) setBanner(`Failed to save ratio: ${err?.message ?? 'error'}`); },
  });

  const stratMut = useMutation({
    mutationFn: body => scopedRest(ctx, scope, '/strategy', { method: 'POST', body }),
    onSuccess: res => {
      if (scope.key !== currentScope()) return;
      setBanner(`Updated ${res.provider} strategy to ${res.strategy}`);
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'status', scope.key] });
    },
    onError: err => { if (scope.key === currentScope()) setBanner(`Failed to update strategy: ${err?.message ?? 'error'}`); },
  });

  const refreshUsage = () => {
    scopedRest(ctx, scope, '/usage?refresh=true', { timeoutMs: 90000 }).then(() => {
      if (scope.key === currentScope()) qc.invalidateQueries({ queryKey: ['accounts-limits', 'usage', scope.key] });
    }).catch(err => { if (scope.key === currentScope()) setBanner(`Could not refresh limits: ${err?.message ?? 'error'}`); });
  };

  if (statusQ.isError) {
    const status = statusQ.error?.status ?? (/\b404\b/.test(statusQ.error?.message) ? 404 : null);
    return jsxs('div', { className: 'alc-notice', children: [status === 404
      ? 'Market API is unavailable on the connected server. Check that the plugin is installed and enabled on that server, or switch to a server with Market installed.'
      : `Could not load Market status from the connected server: ${statusQ.error?.message ?? 'unknown error'}`,
      jsx('button', { type: 'button', className: 'alc-btn', onClick: () => qc.invalidateQueries({ queryKey: ['accounts-limits', 'status', scope.key] }), children: 'Retry' })] });
  }

  if (!statusQ.data) return jsx('div', { className:'alc-notice', children:'Loading account inventory…' });
  if (!Array.isArray(statusQ.data.providers)) return jsx('div', { className:'alc-notice', children:'Standalone backend detected. Open Cost & Tokens for analytics. To manage accounts here, use the same edition on both ends.' });
  const providers = statusQ.data.providers;
  const usageByProvider = Object.fromEntries((usageQ.data?.providers ?? []).map(u => [u.provider, u]));
  const strategies = statusQ.data?.supported_strategies ?? ['fill_first', 'round_robin', 'least_used', 'random'];

  return jsxs('div', { children: [
    banner ? jsx('div', { className: 'alc-notice', children: banner }) : null,
    jsxs('div', { className: 'alc-card-head', children: [
      jsx('div', { className: 'alc-faint', children: `${providers.length} linked provider${providers.length === 1 ? '' : 's'} & subscription plugin${providers.length === 1 ? '' : 's'} discovered on connected server · Market ${statusQ.data?.plugin_version ?? 'version unavailable'} · provider-wide limits (not per-account)` }),
      jsx('button', { type: 'button', className: 'alc-btn', onClick: refreshUsage, children: usageQ.isFetching ? 'Refreshing…' : 'Refresh limits' }),
    ] }),
    providers.length === 0 ? jsx('div', { className: 'alc-card alc-faint', children: 'No linked accounts or subscription plugins found in the active profile yet. Add accounts with `hermes auth add` or install a provider plugin to see them here.' }) : null,
    ...providers.map(p => {
      const u = usageByProvider[p.provider];
      const hasPool = p.has_pool !== false && (p.account_count ?? (p.accounts?.length ?? 0)) > 0;
      const title = p.display_name && p.display_name !== p.provider ? `${p.display_name}` : p.provider;
      const subText = hasPool
        ? `${p.account_count} account${p.account_count === 1 ? '' : 's'} · strategy: ${STRATEGY_LABELS[p.strategy] ?? p.strategy}`
        : `${p.provider} · installed Hermes provider plugin`;
      return jsxs('div', { className: 'alc-card', children: [
        jsxs('div', { className: 'alc-card-head', children: [
          jsxs('div', { children: [
            jsx('h3', { className: 'alc-card-title', children: title }),
            jsx('div', { className: 'alc-faint', children: subText }),
          ] }),
          hasPool ? jsxs('div', { style: { display: 'flex', gap: 6, flexWrap: 'wrap' }, children: strategies.map(s => jsx('button', {
            type: 'button',
            disabled: stratMut.isPending,
            className: `alc-btn ${p.strategy === s ? 'alc-on' : ''}`,
            onClick: () => stratMut.mutate({ provider: p.provider, strategy: s }),
            children: STRATEGY_LABELS[s] ?? s,
          }, s)) }) : jsx('span', { className: 'alc-pill ok', children: 'Plugin' }),
        ] }),
        u?.windows?.length && p.account_count > 1 ? jsx('div', { className: 'alc-faint', children: 'Provider snapshot · not per-account usage' }) : null,
        u?.windows?.length ? jsxs('div', { style: { marginBottom: 10 }, children: u.windows.map((w, idx) => {
          const used = Number(w.used_percent ?? 0);
          const rem = w.remaining_percent != null ? `${Number(w.remaining_percent).toFixed(0)}% left` : `${used.toFixed(0)}% used`;
          const reset = fmtReset(w.resets_at);
          return jsxs('div', { style: { marginBottom: 8 }, children: [
            jsxs('div', { style: { display: 'flex', justifyContent: 'space-between', fontSize: 12, marginBottom: 4 }, children: [
              jsx('span', { children: w.label }),
              jsx('span', { className: 'alc-faint', children: reset ? `${rem} · resets in ${reset}` : rem }),
            ] }),
            jsx('div', { className: 'alc-bar-track', children: jsx('div', { className: barClass(used), style: { width: `${Math.max(0, Math.min(100, used))}%` } }) }),
          ] }, idx);
        }) }) : (u?.error ? jsx('div', { className: 'alc-faint', style: { marginBottom: 8 }, children: `Limits: ${u.error}` }) : null),
        Array.isArray(u?.details) && u.details.length ? jsx('div', { className: 'alc-faint', style: { marginBottom: 8 }, children: u.details.join(' · ') }) : null,
        ...(p.accounts ?? []).map((acc, idx) => {
          const st = acc.last_status || 'ok';
          const cls = st === 'ok' ? 'ok' : st === 'exhausted' ? 'warn' : 'err';
          return jsxs('div', { className: 'alc-row', children: [
            jsxs('div', { children: [
              jsx('strong', { children: acc.label || acc.id }),
              jsx('span', { className: 'alc-faint', style: { marginLeft: 8 }, children: `Pool position ${idx + 1} · ${acc.auth_type || 'account'} · ${acc.request_count ?? 0} reqs` }),
            ] }),
            jsx('span', { className: `alc-pill ${cls}`, children: st }),
          ] }, acc.id || idx);
        }),
        hasPool && p.pool_ratio ? jsx(PoolRatioEditor, {
          provider: p.provider,
          ratio: p.pool_ratio,
          pending: ratioMut.isPending,
          onSave: body => ratioMut.mutate(body),
        }) : null,
      ] }, p.provider);
    }),
  ] });
}

function AnalyticsSettings({ ctx, scope, configData, onSave, pending }) {
  const cfg = configData?.config ?? {};
  const allSources = configData?.all_sources ?? [];
  const [retention, setRetention] = useState(cfg.retention_days === 'unlimited' ? '0' : String(cfg.retention_days ?? 92));
  const [filterMode, setFilterMode] = useState(cfg.model_filter?.mode ?? 'all');
  const [filterList, setFilterList] = useState((cfg.model_filter?.models ?? []).join(', '));
  const [aliasFrom, setAliasFrom] = useState('');
  const [aliasTo, setAliasTo] = useState('');
  const [priceModel, setPriceModel] = useState('');
  const [priceIn, setPriceIn] = useState('2.50');
  const [priceCached, setPriceCached] = useState('0.25');
  const [priceWrite, setPriceWrite] = useState('3.75');
  const [priceOut, setPriceOut] = useState('10.00');

  const enabled = cfg.enabled_sources ?? {};
  const includeOtherProfiles = cfg.include_other_profiles === true;
  const canSelect = configData?.capabilities?.profile_selection === true;
  const [picker, setPicker] = useState(false);
  const [profileList, setProfileList] = useState(null);
  const [selected, setSelected] = useState([]);
  const [profileError, setProfileError] = useState('');
  const openPicker = () => {
    setPicker(true); setProfileError(''); setProfileList(null);
    setSelected(includeOtherProfiles ? (cfg.selected_profiles ?? []) : []);
    scopedRest(ctx, scope, '/analytics/profiles').then(data => {
      if (scope.key !== currentScope()) return;
      if (!Array.isArray(data?.profiles) || data.active_profile !== configData.active_profile || !data.profiles.includes(data.active_profile)) {
        setProfileError('Invalid profile list from the connected server.'); return;
      }
      setProfileList(data);
    }).catch(err => { if (scope.key === currentScope()) setProfileError(`Could not list profiles: ${err?.message ?? 'error'}`); });
  };
  const aliases = cfg.model_aliases ?? {};
  const pricing = cfg.custom_pricing ?? {};

  return jsxs('div', { className: 'alc-card', children: [
    jsx('h3', { className: 'alc-card-title', style: { marginBottom: 10 }, children: 'Analytics Settings' }),
    jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center', marginBottom: 12 }, children: [
      jsx('span', { children: 'Hermes profile scope:' }),
      !canSelect ? jsx('button', { type: 'button', disabled: pending, className: `alc-btn ${includeOtherProfiles ? 'alc-on' : ''}`,
        onClick: () => onSave({ include_other_profiles: !includeOtherProfiles }),
        children: includeOtherProfiles ? 'All eligible profiles (on)' : 'Active profile only (default)',
      }) : jsxs('div', { children: [
        jsx('span', { children: cfg.selection_unavailable ? 'Selection unavailable — choose again' : includeOtherProfiles ? (cfg.selected_profiles?.length ? `Selected: ${cfg.selected_profiles.join(', ')}` : 'All eligible profiles') : 'Active profile only' }),
        jsx('button', { type: 'button', className: 'alc-btn', disabled: pending, onClick: openPicker, children: 'Choose profiles' }),
        includeOtherProfiles || cfg.selection_unavailable ? jsx('button', { type: 'button', className: 'alc-btn', disabled: pending, onClick: () => onSave({ include_other_profiles: false, selected_profiles: [] }), children: 'Reset to active profile' }) : null,
      ] }),
    ] }),
    canSelect ? jsxs('div', { className: 'alc-notice', children: [
      jsx('span', { children: 'Share this profile’s usage with other eligible profiles:' }),
      jsx('button', { type: 'button', className: 'alc-btn', disabled: pending, onClick: () => onSave({ share_usage: cfg.share_usage === false }), children: cfg.share_usage === false ? 'Private (off)' : 'Shared (on)' }),
      jsx('div', { className: 'alc-faint', children: 'Consumption analytics on the connected server only. CLI usage logs may still be machine-wide; this does not change their collection or access.' }),
    ] }) : null,
    canSelect && picker ? jsxs('div', { className: 'alc-card', children: [
      jsx('strong', { children: 'Select profiles on this connected server' }),
      profileError ? jsx('div', { className: 'alc-notice', children: profileError }) : null,
      !profileList && !profileError ? jsx('div', { children: 'Loading eligible profiles…' }) : null,
      ...(profileList?.profiles ?? []).map(name => jsx('button', { type: 'button', className: `alc-btn ${selected.includes(name) ? 'alc-on' : ''}`,
        onClick: () => setSelected(cur => cur.includes(name) ? cur.filter(p => p !== name) : [...cur, name]), children: name }, name)),
      profileList ? jsx('button', { type: 'button', className: 'alc-btn', disabled: pending || !selected.length || selected.some(p => !profileList.profiles.includes(p)), onClick: () => { onSave({ include_other_profiles: true, selected_profiles: selected }); setPicker(false); }, children: 'Save profile scope' }) : null,
      profileList ? jsx('button', { type: 'button', className: 'alc-btn', disabled: pending, onClick: () => { onSave({ include_other_profiles: true, selected_profiles: [] }); setPicker(false); }, children: 'All eligible profiles' }) : null,
      jsx('button', { type: 'button', className: 'alc-btn', onClick: () => setPicker(false), children: 'Cancel' }),
    ] }) : null,
    jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 10, alignItems: 'center', marginBottom: 12 }, children: [
      jsx('span', { children: 'Retention (days, 0 = unlimited):' }),
      jsx('input', { type: 'number', min: 0, max: 3650, className: 'alc-input', style: { width: 84 }, value: retention, onChange: e => setRetention(e.target.value) }),
      jsx('button', { type: 'button', className: 'alc-btn', disabled: pending, onClick: () => {
        const n = parseInt(retention, 10);
        onSave({ retention_days: !Number.isFinite(n) || n <= 0 ? 'unlimited' : n });
      }, children: 'Save retention' }),
    ] }),
    jsxs('div', { style: { marginBottom: 12 }, children: [
      jsx('div', { className: 'alc-faint', style: { marginBottom: 6 }, children: 'Enabled local sources:' }),
      jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 6 }, children: allSources.map(src => {
        const isOn = enabled[src] !== false;
        return jsx('button', {
          type: 'button',
          disabled: pending,
          className: `alc-btn ${isOn ? 'alc-on' : ''}`,
          onClick: () => onSave({ enabled_sources: { ...enabled, [src]: !isOn } }),
          children: src,
        }, src);
      }) }),
    ] }),
    jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center', marginBottom: 12 }, children: [
      jsx('span', { children: 'Model filter:' }),
      jsx('select', { className: 'alc-input', value: filterMode, onChange: e => setFilterMode(e.target.value), children: [
        jsx('option', { value: 'all', children: 'All models' }),
        jsx('option', { value: 'include', children: 'Include only' }),
        jsx('option', { value: 'exclude', children: 'Exclude' }),
      ] }),
      jsx('input', { className: 'alc-input', style: { minWidth: 220 }, placeholder: 'gpt-5, claude-opus...', value: filterList, onChange: e => setFilterList(e.target.value) }),
      jsx('button', { type: 'button', className: 'alc-btn', disabled: pending, onClick: () => onSave({
        model_filter_mode: filterMode,
        model_filter_list: filterList.split(',').map(s => s.trim()).filter(Boolean),
      }), children: 'Save filter' }),
    ] }),
    jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center', marginBottom: 10 }, children: [
      jsx('span', { children: 'Map model alias:' }),
      jsx('input', { className: 'alc-input', placeholder: 'raw-model-id', value: aliasFrom, onChange: e => setAliasFrom(e.target.value) }),
      jsx('span', { children: '→' }),
      jsx('input', { className: 'alc-input', placeholder: 'canonical-model', value: aliasTo, onChange: e => setAliasTo(e.target.value) }),
      jsx('button', { type: 'button', className: 'alc-btn', disabled: pending || !aliasFrom.trim() || !aliasTo.trim(), onClick: () => {
        onSave({ model_aliases: { ...aliases, [aliasFrom.trim()]: aliasTo.trim() } });
        setAliasFrom(''); setAliasTo('');
      }, children: 'Add alias' }),
    ] }),
    jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }, children: [
      jsx('span', { children: 'Custom USD/1M:' }),
      jsx('input', { className: 'alc-input', style: { width: 150 }, placeholder: 'model-name', value: priceModel, onChange: e => setPriceModel(e.target.value) }),
      jsx('input', { className: 'alc-input', style: { width: 68 }, placeholder: 'In', value: priceIn, onChange: e => setPriceIn(e.target.value) }),
      jsx('input', { className: 'alc-input', style: { width: 68 }, placeholder: 'Cache', value: priceCached, onChange: e => setPriceCached(e.target.value) }),
      jsx('input', { className: 'alc-input', style: { width: 68 }, placeholder: 'Write', value: priceWrite, onChange: e => setPriceWrite(e.target.value) }),
      jsx('input', { className: 'alc-input', style: { width: 68 }, placeholder: 'Out', value: priceOut, onChange: e => setPriceOut(e.target.value) }),
      jsx('button', { type: 'button', className: 'alc-btn', disabled: pending || !priceModel.trim(), onClick: () => {
        onSave({ custom_pricing: { ...pricing, [priceModel.trim()]: {
          input_per_m: parseFloat(priceIn) || 0,
          cached_input_per_m: parseFloat(priceCached) || 0,
          cache_write_per_m: parseFloat(priceWrite) || 0,
          output_per_m: parseFloat(priceOut) || 0,
        } } });
        setPriceModel('');
      }, children: 'Save price' }),
    ] }),
  ] });
}

function fmtIsoDateLocal(d) {
  const dt = d instanceof Date ? d : new Date();
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, '0');
  const day = String(dt.getDate()).padStart(2, '0');
  return `${y}-${m}-${day}`;
}

function defaultCustomRange() {
  const now = new Date();
  const end = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const start = new Date(end.getTime());
  start.setDate(start.getDate() - 29);
  return { startDate: fmtIsoDateLocal(start), endDate: fmtIsoDateLocal(end) };
}

function fmtWindowLabel(w, startDate, endDate) {
  if (w === 'ytd') return 'YTD';
  if (w === 'custom') return startDate && endDate ? `${startDate} → ${endDate}` : 'Custom';
  return w;
}

function validDate(value) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return false;
  const date = new Date(`${value}T00:00:00Z`);
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function AnalyticsTab({ ctx, scope }) {
  const qc = useQueryClient();
  const [win, setWin] = useState('30d');
  const [customRange, setCustomRange] = useState(() => defaultCustomRange());
  const [metric, setMetric] = useState('cost');
  const [srcFilter, setSrcFilter] = useState('');
  const [provFilter, setProvFilter] = useState('');
  const [showSettings, setShowSettings] = useState(false);
  const [scopeBlocked, setScopeBlocked] = useState(false);
  const [summaryRevision, setSummaryRevision] = useState(0);
  const [configError, setConfigError] = useState('');
  const tz = typeof Intl !== 'undefined' ? (Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC') : 'UTC';
  const isCustom = win === 'custom';
  const customInvalid = isCustom && (!validDate(customRange.startDate) || !validDate(customRange.endDate) || customRange.startDate > customRange.endDate);
  const rangeLabel = fmtWindowLabel(win, customRange.startDate, customRange.endDate);

  const summaryQ = useQuery({
    queryKey: ['accounts-limits', 'analytics', scope.key, summaryRevision, win, isCustom ? customRange.startDate : '', isCustom ? customRange.endDate : '', srcFilter, provFilter, tz],
    enabled: !customInvalid && !scopeBlocked,
    gcTime: 0, staleTime: 0, refetchOnMount: 'always',
    queryFn: () => {
      const qs = new URLSearchParams({ window: win, tz });
      if (isCustom && customRange.startDate && customRange.endDate) {
        qs.set('start_date', customRange.startDate);
        qs.set('end_date', customRange.endDate);
      }
      if (srcFilter) qs.set('source', srcFilter);
      if (provFilter) qs.set('provider', provFilter);
      return scopedRest(ctx, scope, `/analytics/summary?${qs.toString()}`, { timeoutMs: 90000 });
    },
    retry: false,
  });

  const configQ = useQuery({
    queryKey: ['accounts-limits', 'analytics-config', scope.key],
    queryFn: () => scopedRest(ctx, scope, '/analytics/config'),
    gcTime: 0, staleTime: 0, refetchOnMount: 'always',
    enabled: showSettings,
    retry: false,
  });

  const saveCfg = useMutation({
    mutationFn: body => {
      setScopeBlocked(true);
      setConfigError('');
      qc.removeQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] });
      return scopedRest(ctx, scope, '/analytics/config', { method: 'POST', body });
    },
    onSuccess: () => {
      if (scope.key !== currentScope()) return;
      setSummaryRevision(n => n + 1);
      setScopeBlocked(false);
      qc.removeQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] });
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics-config', scope.key] });
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] });
    },
    onError: err => { if (scope.key === currentScope()) setConfigError(`Settings were not saved: ${err?.message ?? 'error'}. Retry or reload; old totals are hidden.`); },
  });


  if (scopeBlocked) return jsxs('div', { children: [
    jsx('div', { className: 'alc-notice', children: configError || 'Updating analytics scope on the connected server; previous totals are hidden.' }),
    configError ? jsx('button', { type: 'button', className: 'alc-btn', onClick: () => { setSummaryRevision(n => n + 1); setScopeBlocked(false); qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics-config', scope.key] }); }, children: 'Reload analytics' }) : null,
    showSettings ? jsx(AnalyticsSettings, { ctx, scope, configData: configQ.data, onSave: b => saveCfg.mutate(b), pending: saveCfg.isPending }) : null,
  ] });

  const data = customInvalid || summaryQ.isError || summaryQ.isFetching ? {} : (summaryQ.data ?? {});
  const profileLabel = data.config?.include_other_profiles === true
    ? data.config.selected_profiles?.join(', ') || 'All sharing profiles' : scope.profile;
  const totals = data.totals ?? {};
  const buckets = data.buckets ?? [];
  const sources = data.by_source ?? data.sources ?? [];
  const providers = data.by_provider ?? [];
  const models = data.by_model ?? data.models ?? [];
  const maxVal = Math.max(1e-9, ...buckets.map(b => metric === 'cost' ? Number(b.cost_usd || 0) : Number(b.total_tokens || 0)));

  return jsxs('div', { children: [
    jsxs('div', { className: 'alc-card-head', children: [
      jsxs('div', { className: 'alc-seg', children: WINDOWS.map(w => jsx('button', {
        type: 'button',
        className: `alc-tab ${win === w ? 'alc-on' : ''}`,
        onClick: () => setWin(w),
        children: w === 'ytd' ? 'YTD' : (w === 'custom' ? 'Custom' : w),
      }, w)) }),
      jsxs('div', { style: { display: 'flex', gap: 6, flexWrap: 'wrap' }, children: [
        jsxs('div', { className: 'alc-seg', children: [
          jsx('button', { type: 'button', className: `alc-tab ${metric === 'cost' ? 'alc-on' : ''}`, onClick: () => setMetric('cost'), children: 'Cost (USD)' }),
          jsx('button', { type: 'button', className: `alc-tab ${metric === 'tokens' ? 'alc-on' : ''}`, onClick: () => setMetric('tokens'), children: 'Tokens' }),
        ] }),
        jsx('button', { type: 'button', className: 'alc-btn', onClick: () => setShowSettings(s => !s), children: showSettings ? 'Hide settings' : 'Profiles · Pricing & filters' }),
      ] }),
    ] }),
    isCustom ? jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center', marginBottom: 12 }, children: [
      jsx('span', { className: 'alc-faint', children: 'From:' }),
      jsx('input', { type: 'date', className: 'alc-input', value: customRange.startDate, max: customRange.endDate || undefined,
        onChange: e => setCustomRange(prev => ({ ...prev, startDate: e?.target?.value ?? '' })) }),
      jsx('span', { className: 'alc-faint', children: 'To:' }),
      jsx('input', { type: 'date', className: 'alc-input', value: customRange.endDate, min: customRange.startDate || undefined,
        onChange: e => setCustomRange(prev => ({ ...prev, endDate: e?.target?.value ?? '' })) }),
      customInvalid ? jsx('span', { className: 'alc-faint', style: { color: '#dc2626' }, children: 'Enter valid dates with start on or before end.' }) : null,
    ] }) : null,
    jsxs('div', { className: 'alc-card-head', children: [
      data.config && !data.config.selection_unavailable ? jsx('span', { children: `Hermes: ${profileLabel} · ${srcFilter || 'All enabled sources'} · ${tz}` }) : null,
      jsx('button', { type: 'button', className: 'alc-btn', onClick: () => { setSrcFilter('hermes'); setProvFilter(''); }, children: 'Hermes only' }),
      srcFilter || provFilter ? jsx('button', { type: 'button', className: 'alc-btn', onClick: () => { setSrcFilter(''); setProvFilter(''); }, children: 'All enabled sources' }) : null,
    ] }),
    data.config?.selection_unavailable ? jsx('div', { className: 'alc-notice', children: 'A selected profile is unavailable. Choose a new scope in Profiles. No Hermes profile data is included.' }) : null,
    data.retention_clipped ? jsx('div', { className: 'alc-notice', children: `History may be incomplete: ${data.retention_days} days retained. Adjust retention under Pricing & filters.` }) : null,
    showSettings && configQ.isError ? jsx('div', { className:'alc-notice', children:'Settings unavailable. Close settings and retry.' }) : null,
    showSettings && configQ.data && !configQ.isError && !configQ.isFetching ? jsx(AnalyticsSettings, { ctx, scope, configData: configQ.data, onSave: b => saveCfg.mutate(b), pending: saveCfg.isPending }) : null,
    summaryQ.isError ? jsxs('div', { className: 'alc-notice', children: [
      summaryQ.error?.status === 404 ? 'Analytics API unavailable on the connected server. Check the Market installation there.' : `Could not load this range: ${summaryQ.error?.message ?? 'error'}`,
      jsx('button', { type: 'button', className: 'alc-btn', onClick: () => qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] }), children: 'Retry' })
    ] }) : !data.totals ? jsx('div', { className:'alc-faint', children:customInvalid ? 'Choose a valid date range.' : 'Loading usage…' }) : jsxs('div', { className: 'alc-grid', children: [
      jsxs('div', { className: 'alc-card', style: { marginBottom: 0 }, children: [
        jsx('div', { className: 'alc-kpi-label', children: `API-Equivalent Spend (${rangeLabel})` }),
        jsx('div', { className: 'alc-kpi-val', children: fmtUsd(totals.cost_usd) }),
        jsx('div', { className: 'alc-kpi-sub', children: `Status: ${totals.usage_status || 'ok'}` }),
      ] }),
      jsxs('div', { className: 'alc-card', style: { marginBottom: 0 }, children: [
        jsx('div', { className: 'alc-kpi-label', children: 'Total Tokens' }),
        jsx('div', { className: 'alc-kpi-val', title: totals.total_tokens?.toLocaleString(), children: fmtTokens(totals.total_tokens) }),
        jsx('div', { className: 'alc-kpi-sub', children: `In ${fmtTokens(totals.input_tokens)} · Out ${fmtTokens(totals.output_tokens)}` }),
      ] }),
      jsxs('div', { className: 'alc-card', style: { marginBottom: 0 }, children: [
        jsx('div', { className: 'alc-kpi-label', children: 'Prompt Cache Hit Rate' }),
        jsx('div', { className: 'alc-kpi-val', children: fmtCachePct(totals.cache_hit_rate) }),
        jsx('div', { className: 'alc-kpi-sub', children: `Cached ${fmtTokens(totals.cached_input_tokens)}` }),
      ] }),
      jsxs('div', { className: 'alc-card', style: { marginBottom: 0 }, children: [
        jsx('div', { className: 'alc-kpi-label', children: 'Recorded Turns' }),
        jsx('div', { className: 'alc-kpi-val', children: String(totals.turns ?? 0) }),
        jsx('div', { className: 'alc-kpi-sub', children: `Timezone: ${data.time_zone || data.timezone || tz}` }),
      ] }),
    ] }),
    jsxs('div', { className: 'alc-card', children: [
      jsx('div', { className: 'alc-card-title', style: { marginBottom: 4 }, children: `${metric === 'cost' ? 'Estimated API-Equivalent Spend' : 'Token Volume'} (${rangeLabel})` }),
      buckets.length ? jsx('div', { className: 'alc-chart', children: buckets.map((b, idx) => {
        const val = metric === 'cost' ? Number(b.cost_usd || 0) : Number(b.total_tokens || 0);
        const pct = Math.max(2, Math.round((val / maxVal) * 100));
        const tip = `${b.label || b.key}: ${fmtUsd(b.cost_usd)} · ${fmtTokens(b.total_tokens)} tokens`;
        return jsx('div', { className: 'alc-bar-col', title: tip, children: jsx('div', { className: 'alc-bar-rect', style: { height: `${pct}%` } }) }, b.key || idx);
      }) }) : jsx('div', { className: 'alc-faint', children: 'No usage buckets recorded in this window.' }),
    ] }),
    providers.length ? jsxs('div', { className: 'alc-card', children: [
      jsxs('div', { className: 'alc-card-head', children: [
        jsx('h3', { className: 'alc-card-title', children: 'Hermes Subscriptions & Provider Plugins' }),
        provFilter ? jsx('button', { type: 'button', className: 'alc-btn', onClick: () => setProvFilter(''), children: 'Clear provider filter' }) : null,
      ] }),
      jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 8 }, children: providers.map(p => {
        const pid = p.id;
        return jsx('button', {
          type: 'button',
          className: `alc-btn ${provFilter === pid ? 'alc-on' : ''}`,
          onClick: () => { setSrcFilter(''); setProvFilter(cur => cur === pid ? '' : pid); },
          children: `${p.label || pid}: ${fmtUsd(p.cost_usd)} · ${fmtTokens(p.total_tokens)}`,
        }, pid);
      }) }),
    ] }) : null,
    sources.length ? jsxs('div', { className: 'alc-card', children: [
      jsxs('div', { className: 'alc-card-head', children: [
        jsx('h3', { className: 'alc-card-title', children: 'Sources on connected server' }),
        srcFilter ? jsx('button', { type: 'button', className: 'alc-btn', onClick: () => setSrcFilter(''), children: 'Clear filter' }) : null,
      ] }),
      jsxs('div', { style: { display: 'flex', flexWrap: 'wrap', gap: 8 }, children: sources.map(s => {
        const sid = s.id || s.key;
        return jsx('button', {
          type: 'button',
          className: `alc-btn ${srcFilter === sid ? 'alc-on' : ''}`,
          onClick: () => { setProvFilter(''); setSrcFilter(cur => cur === sid ? '' : sid); },
          children: `${s.label}: ${fmtUsd(s.cost_usd)} · ${fmtTokens(s.total_tokens)}`,
        }, sid);
      }) }),
    ] }) : null,
    jsxs('div', { className: 'alc-card', children: [
      jsx('h3', { className: 'alc-card-title', style: { marginBottom: 8 }, children: 'Per-Model Breakdown' }),
      models.length ? jsxs('table', { className: 'alc-table', children: [
        jsx('thead', { children: jsxs('tr', { children: [
          jsx('th', { children: 'Model' }),
          jsx('th', { className: 'num', children: 'Cost' }),
          jsx('th', { className: 'num', children: 'Tokens' }),
          jsx('th', { className: 'num', children: 'Cache Hit' }),
          jsx('th', { className: 'num', children: 'Turns' }),
        ] }) }),
        jsx('tbody', { children: models.slice(0, 25).map((m, idx) => jsxs('tr', { children: [
          jsx('td', { children: m.model }),
          jsx('td', { className: 'num', children: fmtUsd(m.cost_usd) }),
          jsx('td', { className: 'num', children: fmtTokens(m.total_tokens) }),
          jsx('td', { className: 'num', children: fmtCachePct(m.cache_hit_rate) }),
          jsx('td', { className: 'num', children: String(m.turns ?? 0) }),
        ] }, m.model || idx)) }),
      ] }) : jsx('div', { className: 'alc-faint', children: 'No model usage recorded in this window.' }),
    ] }),
  ] });
}

function AccountsLimitsPage({ ctx }) {
  injectCss();
  const scope = useScope();
  const [tab, setTab] = useState('limits');

  return jsxs('div', { className: 'alc-page', children: [
    jsxs('div', { className: 'alc-header', children: [
      jsxs('div', { children: [
        jsx('h1', { className: 'alc-title', children: 'Accounts & Limits' }),
        jsx('p', { className: 'alc-sub', children: `Connected server: ${scope.connection} · Active profile: ${scope.profile}. Limits are provider-wide; consumption analytics are scoped to this server.` }),
      ] }),
      jsxs('div', { className: 'alc-tabs', children: [
        jsx('button', { type: 'button', className: `alc-tab ${tab === 'limits' ? 'alc-on' : ''}`, onClick: () => setTab('limits'), children: 'Limits & Routing' }),
        jsx('button', { type: 'button', className: `alc-tab ${tab === 'analytics' ? 'alc-on' : ''}`, onClick: () => setTab('analytics'), children: 'Cost & Tokens' }),
      ] }),
    ] }),
    tab === 'limits' ? jsx(LimitsTab, { ctx, scope }, scope.key) : jsx(AnalyticsTab, { ctx, scope }, scope.key),
  ] });
}

function StatusChip({ ctx }) {
  injectCss();
  return jsx('button', {
    type: 'button',
    className: 'alc-chip',
    title: 'Open Accounts & Limits',
    onClick: () => host.navigate('/accounts-limits'),
    children: 'Accounts & Limits',
  });
}

export default {
  id: 'accounts-limits',
  name: 'Accounts & Limits',
  version: '5.1.0',
  defaultEnabled: false,
  register(ctx) {
    ctx.registerMany([
      {
        area: ROUTES_AREA,
        id: 'accounts-limits:page',
        data: { path: '/accounts-limits' },
        render: () => jsx(AccountsLimitsPage, { ctx }),
      },
      {
        area: SIDEBAR_NAV_AREA,
        id: 'accounts-limits:nav',
        data: { codicon: 'account', label: 'Accounts & Limits', path: '/accounts-limits' },
      },
      {
        area: PALETTE_AREA,
        id: 'accounts-limits:open',
        data: {
          id: 'accounts-limits.open',
          label: 'Open Accounts & Limits',
          keywords: ['accounts', 'limits', 'usage', 'analytics', 'cost', 'tokens', 'pool', 'ratio'],
          run: () => host.navigate('/accounts-limits'),
        },
      },
      {
        area: STATUSBAR_AREAS.right,
        id: 'accounts-limits:chip',
        render: () => jsx(StatusChip, { ctx }),
      },
    ]);
  },
};
