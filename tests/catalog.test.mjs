import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { SourceTextModule, SyntheticModule, createContext } from 'node:vm';

const source = await readFile(new URL('../catalog/desktop/plugin.js', import.meta.url), 'utf8');
let activeRender;
function harness(responses = {}, opts = {}) {
  const calls = [], queries = [], mutations = [], navigations = [];
  let connection = 'server-one', profile = 'default';
  const host = { state: { connectionId: { get: () => connection }, profile: { get: () => profile }, focusedSessionOwner: { get: () => responses.owner ?? null } }, navigate: p => navigations.push(p) };
  const jsx = (type, props, key) => ({ type, props: props || {}, key });
  const queryClient = { invalidateQueries: x => calls.push(['invalidate', x]), removeQueries: x => calls.push(['remove', x]), cancelQueries: x => calls.push(['cancel', x]) };
  const slots = new Map(); let current, index = 0;
  const renderComponent = node => { if (typeof node?.type !== 'function') return node; current = node.type; index = 0; return renderComponent(node.type(node.props)); };
  const sdk = { host, useValue: atom => atom.get(), useQueryClient: () => queryClient,
    useQuery: qopts => { queries.push(qopts); const value = responses[qopts.queryKey[1]]; return { data: value instanceof Error ? undefined : value, isError: value instanceof Error, error: value }; },
    useMutation: mopts => { mutations.push(mopts); return { isPending: false, mutate: body => mopts.mutationFn(body).then(v => mopts.onSuccess?.(v)).catch(e => mopts.onError?.(e)) }; },
    ROUTES_AREA: 'routes', SIDEBAR_NAV_AREA: 'nav', STATUSBAR_AREAS: { right: 'right' }, PALETTE_AREA: 'palette',
    ...(opts.captureGatewayFileDownload ? { captureGatewayFileDownload: opts.captureGatewayFileDownload } : {}) };
  const rest = (path, ropts) => { calls.push([path, ropts]); const key = Object.prototype.hasOwnProperty.call(responses, path) ? path : Object.keys(responses).find(k => k.endsWith('*') && path.startsWith(k.slice(0, -1))); const val = key ? responses[key] : undefined; return typeof val === 'function' ? val(ropts, path) : Promise.resolve(val || {}); };
  const context = createContext({ URLSearchParams, Intl, Date, document: undefined });
  const modules = {
    '@hermes/plugin-sdk': sdk,
    react: { useState: initial => { const owner = current, i = index++; if (!slots.has(owner)) slots.set(owner, []); const row = slots.get(owner); if (!(i in row)) row[i] = typeof initial === 'function' ? initial() : initial; return [row[i], value => { row[i] = typeof value === 'function' ? value(row[i]) : value; }]; }, useEffect: () => {} },
    'react/jsx-runtime': { jsx, jsxs: jsx },
  };
  const mod = new SourceTextModule(source, { context });
  const imports = new Map();
  let pluginMeta = null;
  async function load() {
    await mod.link(name => { if (!imports.has(name)) { const values = modules[name]; assert.ok(values, name); imports.set(name, new SyntheticModule(Object.keys(values), function () { for (const [k,v] of Object.entries(values)) this.setExport(k,v); }, { context })); } return imports.get(name); });
    await mod.evaluate();
    pluginMeta = mod.namespace.default;
    const contributions = [];
    mod.namespace.default.register({ rest, registerMany: x => contributions.push(...x), ...(opts.os ? { os: opts.os } : {}) });
    return contributions;
  }
  activeRender = renderComponent;
  return { load, calls, queries, mutations, navigations, render: renderComponent, getPlugin: () => pluginMeta, setScope: (c,p) => { connection=c; profile=p; } };
}
function render(node) { return activeRender(node); }
function nodes(node) { node = render(node); if (Array.isArray(node)) return node.flatMap(nodes); if (!node || typeof node !== 'object') return []; return [node, ...nodes(node.props?.children)]; }
function text(node) { node = render(node); if (typeof node === 'string') return node; if (Array.isArray(node)) return node.map(text).join(' '); if (!node) return ''; return text(node.props?.children); }
function button(tree, label) { const result = nodes(tree).find(n => n.type === 'button' && text(n).includes(label)); assert.ok(result, `missing button ${label}`); return result; }

 test('SDK rest uses relative paths and options; navigation uses host', async () => {
  const h = harness(); const contributions = await h.load();
  const page = contributions.find(c => c.area === 'routes').render();
  nodes(page);
  const status = h.queries.find(q => q.queryKey[1] === 'status');
  await status.queryFn();
  assert.deepEqual(h.calls[0], ['/status', undefined]);
  contributions.find(c => c.area === 'palette').data.run();
  assert.deepEqual(h.navigations, ['/accounts-limits']);
  assert.match(text(page), /Connected server/);
});

test('selection picker only opens on request and submits exact scope atomically', async () => {
  const h = harness({ 'analytics-config': { config: { include_other_profiles: false, selected_profiles: [], share_usage: true }, capabilities: { profile_selection: true }, active_profile: 'default' }, '/analytics/profiles': { active_profile: 'default', profiles: ['default', 'A', 'B'] } });
  const c = await h.load(); const page = c.find(x => x.area === 'routes').render();
  button(page, 'Cost & Tokens').props.onClick();
  let tree = c.find(x => x.area === 'routes').render();
  assert.equal(h.calls.filter(c => c[0] === '/analytics/profiles').length, 0);
  const picker = nodes(tree).find(n => n.props['data-profile-picker'] === 'true');
  assert.ok(picker, 'profile scope dropdown is visible directly in analytics');
  picker.props.onClick();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(h.calls.filter(c => c[0] === '/analytics/profiles').length, 1);
  tree = c.find(x => x.area === 'routes').render();
  const cbA = nodes(tree).find(n => n.props['data-choose-profile'] === 'A');
  assert.ok(cbA, 'lists profile A checkbox inside dropdown');
  cbA.props.onChange();
  assert.equal(h.calls.filter(c => c[0] === '/analytics/config').length, 0, 'selecting subset does not post before Apply');
  tree = c.find(x => x.area === 'routes').render();
  nodes(tree).find(n => n.props['data-apply-profiles'] === 'true').props.onClick();
  assert.deepEqual(JSON.parse(JSON.stringify(h.calls.find(x => x[0] === '/analytics/config')?.[1])), { method: 'POST', body: { include_other_profiles: true, selected_profiles: ['A'] } });
});

test('pinned backend has no selector or private toggle', async () => {
  const h = harness({ 'analytics-config': { config: { include_other_profiles: false }, all_sources: [] } });
  const c = await h.load(); const route = () => c.find(x => x.area === 'routes').render();
  button(route(), 'Cost & Tokens').props.onClick();
  button(route(), 'Pricing & filters').props.onClick();
  const tree = route();
  assert.match(text(tree), /Active profile only/);
  assert.doesNotMatch(text(tree), /Choose profiles|Private \(off\)/);
  assert.equal(h.calls.filter(c => c[0] === '/analytics/profiles').length, 0);
});

test('Hermes-only shortcut requests the server source and displays the saved scope', async () => {
  const h = harness({analytics:{config:{include_other_profiles:true,selected_profiles:['Team']},totals:{total_tokens:1234567}}});
  const route = (await h.load()).find(c => c.area === 'routes').render;
  button(route(), 'Cost & Tokens').props.onClick();
  assert.match(text(route()), /Hermes: Team/);
  button(route(), 'Hermes only').props.onClick();
  nodes(route());
  await h.queries.filter(q => q.queryKey[1] === 'analytics').at(-1).queryFn();
  assert.match(h.calls.at(-1)[0], /&source=hermes/);
});

test('range errors do not trap users outside the date toolbar', async () => {
  const h = harness({analytics:new Error('range too long')});
  const route = (await h.load()).find(c => c.area === 'routes').render;
  button(route(), 'Cost & Tokens').props.onClick();
  assert.match(text(route()), /range too long/);
  button(route(), '7d').props.onClick();
  assert.doesNotMatch(text(route()), /Loading usage/);
});

test('invalid custom dates prevent fetch and stale totals display', async () => {
  const h = harness({ analytics: { totals: { cost_usd: 100 }, buckets: [] } });
  const c = await h.load(); const route = () => c.find(x => x.area === 'routes').render();
  button(route(), 'Cost & Tokens').props.onClick();
  button(route(), 'Custom').props.onClick();
  let tree = route();
  const dates = nodes(tree).filter(x => x.type === 'input' && x.props.type === 'date');
  dates[0].props.onChange({ target: { value: '2026-02-30' } });
  tree = route();
  assert.match(text(tree), /Enter valid dates/);
  assert.equal(h.queries.filter(q => q.queryKey[1] === 'analytics').at(-1).enabled, false);
  assert.doesNotMatch(text(tree), /\$100\.00/);
});

test('focused remote profile overrides local shell and fences writes even with same profile name', async () => {
  const responses = { owner: { connectionId:'vps', profile:'default' } };
  const h = harness(responses);
  h.setScope('local', 'default');
  const route = (await h.load()).find(c => c.area === 'routes');
  assert.match(text(route.render()), /Connected server: vps/);
  const read = h.queries.find(q => q.queryKey[1] === 'status');
  const write = h.mutations.find(x => String(x.mutationFn).includes('/strategy'));
  assert.equal(read.queryKey[2], JSON.stringify(['vps','default']));
  responses.owner = null;
  await assert.rejects(read.queryFn(), /Connection changed/);
  await assert.rejects(write.mutationFn({}), /Connection changed/);
  assert.equal(h.calls.length, 0);
});

test('stale mutation completion cannot publish previous server results', async () => {
  const h = harness();
  const c = await h.load();
  nodes(c.find(x => x.area === 'routes').render());
  const strategy = h.mutations.find(x => String(x.mutationFn).includes('/strategy'));
  h.setScope('server-two', 'A');
  strategy.onSuccess({ provider: 'openai', strategy: 'random' });
  assert.equal(h.calls.filter(x => x[0] === 'invalidate').length, 0);
});

test('YTD query and per-provider limit shape use the SDK contract', async () => {
  const h = harness({ status: { plugin_version: '4.9', providers: [{ provider: 'openai-codex', account_count: 2, accounts: [], has_pool: true }] }, usage: { providers: [{ provider: 'openai-codex', windows: [{ label: 'Weekly', used_percent: 40 }] }] } });
  const c = await h.load(); const route = () => c.find(x => x.area === 'routes').render();
  assert.match(text(route()), /Market 4\.9 · provider-wide limits/);
  button(route(), 'Cost & Tokens').props.onClick();
  button(route(), 'YTD').props.onClick();
  nodes(route());
  const q = h.queries.filter(q => q.queryKey[1] === 'analytics').at(-1);
  await q.queryFn();
  assert.match(h.calls.at(-1)[0], /^\/analytics\/summary\?window=ytd&tz=/);
});

test('failed privacy mutation hides prior totals and offers reload', async () => {
  const h = harness({ analytics: { totals: { cost_usd: 100 }, buckets: [] },
    'analytics-config': { config: { include_other_profiles: false }, capabilities: { profile_selection: true } },
    '/analytics/config': () => Promise.reject(new Error('offline')) });
  const c = await h.load(); const route = () => c.find(x => x.area === 'routes').render();
  button(route(), 'Cost & Tokens').props.onClick();
  button(route(), 'Shared (on)').props.onClick();
  await new Promise(resolve => setImmediate(resolve));
  const tree = route();
  assert.match(text(tree), /Settings were not saved/);
  assert.match(text(tree), /Reload analytics/);
  assert.doesNotMatch(text(tree), /\$100\.00/);
});

test('404 on connected server offers retry instead of suggesting a laptop install', async () => {
  const missing = new Error('not found'); missing.status = 404;
  const h = harness({ status: missing });
  const c = await h.load(); const route = () => c.find(x => x.area === 'routes').render();
  assert.match(text(route()), /plugin is installed and enabled on that server/);
  button(route(), 'Retry').props.onClick();
  assert.equal(h.calls.at(-1)[0], 'invalidate');
  assert.doesNotMatch(text(route()), /restart it/);
});

test('Market shares exact .al-* CSS with Full, uses no document/alc-* or standalone routing endpoints', async () => {
  const fullSource = await readFile(new URL('../desktop/plugin.js', import.meta.url), 'utf8');
  const extract = (src, name) => {
    const s = src.indexOf('/* === SHARED_AL_CSS_START === */');
    const e = src.indexOf('/* === SHARED_AL_CSS_END === */');
    assert.ok(s >= 0 && e > s, `missing CSS markers in ${name}`);
    return src.slice(s, e);
  };
  const sharedCss = extract(source, 'catalog');
  assert.equal(sharedCss, extract(fullSource, 'full'), 'shared .al-* CSS must match Full verbatim');
  assert.doesNotMatch(sharedCss, /#1c1c1e/i, 'dropdown panel must not hardcode dark fallback background');
  assert.match(sharedCss, /\.al-dd-panel\{[^}]*background:var\(--ui-bg-elevated,var\(--card,var\(--ui-bg-primary,Canvas\)\)\);color:var\(--ui-text-primary,var\(--foreground,CanvasText\)\)/, 'dropdown panel pairs Canvas background and CanvasText foreground fallbacks');
  assert.doesNotMatch(source, /\balc-/, 'no legacy alc-* styles remain in Market');
  assert.doesNotMatch(source, /\b(document|navigator|Blob|Buffer|process|atob|btoa|globalThis|URL\.createObjectURL)\b|\bwindow\.(location|open|document|localStorage|sessionStorage|fetch|addEventListener)\b|\bfetch\s*\(/, 'no browser-only or Node-only globals in Market');
  assert.doesNotMatch(source, /host\.downloadFile|host\.saveFile|ctx\.download|copyText/, 'no guessed download or copy APIs in Market');
  assert.doesNotMatch(source, /\/session-binding|COMPOSER_AREAS|SESSION_ROW_AREAS/, 'Market keeps catalog SDK contract only');
});

test('Market Limits display filter dropdown filters provider cards and account rows without changing routing', async () => {
  const h = harness({
    status: {
      edition: 'catalog',
      plugin_version: '5.1.0',
      providers: [
        { provider: 'openai-codex', display_name: 'OpenAI Codex', account_count: 2, strategy: 'fill_first', has_pool: true,
          accounts: [{ id: 'codex-1', label: 'Primary Codex', last_status: 'ok' }, { id: 'codex-2', label: 'Backup Codex', last_status: 'ok' }] },
        { provider: 'anthropic', display_name: 'Anthropic', account_count: 1, strategy: 'fill_first', has_pool: true,
          accounts: [{ id: 'cl-1', label: 'Claude Pro', last_status: 'ok' }] },
      ],
    },
  });
  const c = await h.load();
  const route = () => c.find(x => x.area === 'routes').render();
  let tree = route();
  nodes(tree).find(n => n.props['data-limits-filter-dropdown'] === 'true').props.onClick();
  tree = route();
  nodes(tree).find(n => n.props['data-limits-filter-option'] === 'account::openai-codex::codex-1').props.onClick();
  tree = route();
  assert.match(text(tree), /Primary Codex/);
  assert.doesNotMatch(text(tree), /Backup Codex/);
  assert.doesNotMatch(text(tree), /Claude Pro/);
  assert.equal(h.calls.filter(x => x[0] === '/strategy' || x[0] === '/pool/ratio').length, 0);
});

test('Market Analytics account dropdown queries account+provider+source=hermes, blocks cross-profile, and handles unavailable attribution', async () => {
  const responses = {
    'analytics-config': { active_profile: 'default', capabilities: { profile_selection: true }, config: { include_other_profiles: false, selected_profiles: [], share_usage: true } },
    'analytics-accounts': { active_profile: 'default', accounts: [{ id: 'acct-opaque-7', label: 'Main Sub', provider: 'openai-codex', provider_label: 'OpenAI Codex' }] },
    analytics: { totals: { cost_usd: 55, total_tokens: 500000 }, buckets: [], by_provider: [{ id: 'openai-codex', label: 'OpenAI Codex', cost_usd: 55, total_tokens: 500000, turns: 10 }] },
  };
  const h = harness(responses);
  const c = await h.load();
  const route = () => c.find(x => x.area === 'routes').render();
  button(route(), 'Cost & Tokens').props.onClick();
  nodes(route()).find(n => n.props['data-analytics-account-dropdown'] === 'true').props.onClick();
  nodes(route()).find(n => n.props['data-analytics-account-option'] === 'openai-codex::acct-opaque-7').props.onClick();
  nodes(route());
  await h.queries.filter(q => q.queryKey[1] === 'analytics').at(-1).queryFn();
  const url = h.calls.at(-1)[0];
  assert.match(url, /account=acct-opaque-7/);
  assert.match(url, /provider=openai-codex/);
  assert.match(url, /source=hermes/);

  // Older gateway omitting account_attribution MUST block provider totals from appearing as account usage
  let tree = route();
  assert.ok(nodes(tree).find(n => n.props['data-account-attribution-unavailable'] === 'true'));
  assert.doesNotMatch(text(tree), /\$55\.00/, 'must not leak provider totals when account_attribution is missing');
  assert.equal(nodes(tree).find(n => n.props['data-analytics-export'] === 'csv').props.disabled, true);

  // Explicit unavailable attribution hides totals and renders actionable fallback
  responses.analytics = { account_attribution: 'unavailable', totals: { cost_usd: 888, total_tokens: 999999 }, buckets: [] };
  tree = route();
  assert.ok(nodes(tree).find(n => n.props['data-account-attribution-unavailable'] === 'true'));
  assert.doesNotMatch(text(tree), /\$888\.00/);

  // Only explicit account_attribution === 'observed' renders account costs
  responses.analytics = { account_attribution: 'observed', totals: { cost_usd: 33.5, total_tokens: 120000 }, buckets: [] };
  tree = route();
  assert.equal(nodes(tree).find(n => n.props['data-account-attribution-unavailable'] === 'true'), undefined);
  assert.match(text(tree), /\$33\.50/);

  // Cross-profile scope disables individual account options
  responses['analytics-config'] = { active_profile: 'default', capabilities: { profile_selection: true }, config: { include_other_profiles: true, selected_profiles: ['work'], share_usage: true } };
  nodes(route()).find(n => n.props['data-analytics-account-dropdown'] === 'true').props.onClick();
  tree = route();
  assert.ok(nodes(tree).find(n => n.props['data-account-filter-disabled-note'] === 'true'));
  assert.equal(nodes(tree).find(n => n.props['data-analytics-account-option'] === 'openai-codex::acct-opaque-7'), undefined);
});

test('Market Analytics renders insights, saves budget_usd, and supports GET fallback export with explicit ctx.os.writeClipboard', async () => {
  const clipboard = [];
  const h = harness({
    'analytics-config': { active_profile: 'default', config: { include_other_profiles: false, budget_usd: 50 }, all_sources: [] },
    analytics: {
      totals: { cost_usd: 75, total_tokens: 1_200_000, turns: 12 },
      buckets: [],
      insights: {
        previous: { start_date: '2026-10-01', end_date: '2026-10-30', total_tokens: 800_000, cost_usd: 50, retention_clipped: false },
        forecast_30d_usd: 90,
        budget_usd: 50,
        budget_alert: 'exceeded',
        by_profile: [{ profile: 'default', total_tokens: 1_200_000, cost_usd: 75 }],
      },
    },
    '/analytics/export?*': (_opts, path) => path.includes('format=csv')
      ? { filename: 'report.csv', mime: 'text/csv', base64: 'YSxiCjEsMg==' }
      : { filename: 'report.xlsx', mime: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', base64: 'UEsDBAo=' },
  }, { os: { writeClipboard: v => clipboard.push(v) } });
  const c = await h.load();
  assert.equal(h.getPlugin().version, '5.2.0');
  assert.equal(c.length, 4, 'Market registers only routes, nav, palette, statusBar (no chat pin)');
  const route = () => c.find(x => x.area === 'routes').render();
  button(route(), 'Cost & Tokens').props.onClick();
  let tree = route();
  assert.ok(nodes(tree).find(n => n.props['data-budget-alert'] === 'exceeded'));
  assert.match(text(nodes(tree).find(n => n.props['data-insights-forecast'] === 'true')), /\$90\.00/);
  assert.match(text(nodes(tree).find(n => n.props['data-insights-by-profile'] === 'true')), /Hermes only/);

  // Export CSV via GET never auto-copies and offers explicit ctx.os.writeClipboard
  await nodes(tree).find(n => n.props['data-analytics-export'] === 'csv').props.onClick();
  assert.equal(h.calls.at(-1)[1].method, 'GET');
  assert.match(h.calls.at(-1)[0], /^\/analytics\/export\?.*format=csv/);
  assert.equal(clipboard.length, 0, 'never auto-copies');
  tree = route();
  assert.equal(nodes(tree).find(n => n.props['data-export-preview'] === 'csv')?.props.value, 'a,b\n1,2');
  nodes(tree).find(n => n.props['data-export-copy'] === 'true').props.onClick();
  assert.deepEqual(clipboard, ['a,b\n1,2']);

  // Save budget_usd
  button(tree, 'Pricing & filters').props.onClick();
  tree = route();
  nodes(tree).find(n => n.props['data-budget-input'] === 'true').props.onChange({ target: { value: '120' } });
  tree = route();
  nodes(tree).find(n => n.props['data-save-budget'] === 'true').props.onClick();
  await new Promise(resolve => setImmediate(resolve));
  assert.deepEqual(JSON.parse(JSON.stringify(h.calls.find(x => x[0] === '/analytics/config')[1])), { method: 'POST', body: { budget_usd: 120 } });
});

test('Market captureGatewayFileDownload captures before REST, posts empty body, invokes action without path/saved claim, and drops stale filter exports', async () => {
  const events = [];
  let release;
  const h = harness({
    'analytics-config': { active_profile: 'default', config: { include_other_profiles: false } },
    analytics: { totals: { cost_usd: 15, total_tokens: 1000 }, buckets: [] },
    '/analytics/export?*': (opts, path) => {
      events.push(['rest', opts.method, path, opts.body]);
      if (release === 'defer') return new Promise(r => { release = r; });
      return Promise.resolve({ stored_path: '/srv/private/exports/file.xlsx', filename: 'market-30d.xlsx' });
    },
  }, {
    captureGatewayFileDownload: () => {
      events.push('captured');
      return async (storedPath, filename) => { events.push(['download', storedPath, filename]); };
    },
  });
  const c = await h.load();
  const route = () => c.find(x => x.area === 'routes').render();
  button(route(), 'Cost & Tokens').props.onClick();
  await nodes(route()).find(n => n.props['data-analytics-export'] === 'xlsx').props.onClick();
  assert.equal(events[0], 'captured');
  assert.equal(events[1][0], 'rest');
  assert.equal(events[1][1], 'POST');
  assert.match(events[1][2], /^\/analytics\/export\?.*format=xlsx/);
  assert.deepEqual({ ...events[1][3] }, {});
  assert.deepEqual(events[2], ['download', '/srv/private/exports/file.xlsx', 'market-30d.xlsx']);
  const pageText = text(route());
  assert.doesNotMatch(pageText, /\/srv\/private\/exports|file\.xlsx/, 'never retains or shows stored_path');
  assert.doesNotMatch(pageText, /Exported market-30d\.xlsx/, 'never claims saved');

  // Filter change while export in-flight discards stale result
  events.length = 0;
  release = 'defer';
  const inflight = nodes(route()).find(n => n.props['data-analytics-export'] === 'csv').props.onClick();
  await new Promise(resolve => setImmediate(resolve));
  button(route(), '7d').props.onClick();
  nodes(route());
  release({ stored_path: '/srv/stale.csv', filename: 'stale.csv' });
  await inflight;
  assert.equal(events.filter(e => Array.isArray(e) && e[0] === 'download').length, 0);
});

test('Market Limits shows linear pace estimate only when window.estimated_limit_at is before resets_at', async () => {
  const nowMs = Date.now();
  const soon = new Date(nowMs + 75 * 60e3).toISOString();
  const reset = new Date(nowMs + 180 * 60e3).toISOString();
  const afterReset = new Date(nowMs + 240 * 60e3).toISOString();
  const h = harness({
    status: { edition: 'catalog', plugin_version: '5.2.0', providers: [{ provider: 'openai-codex', account_count: 1, accounts: [], has_pool: true }] },
    usage: { providers: [{ provider: 'openai-codex', windows: [
      { label: '5h', used_percent: 65, resets_at: reset, estimated_limit_at: soon },
      { label: 'Weekly', used_percent: 15, resets_at: reset, estimated_limit_at: afterReset },
    ] }] },
  });
  const c = await h.load();
  const tree = c.find(x => x.area === 'routes').render();
  const paceNodes = nodes(tree).filter(n => n.props['data-estimated-limit-at']);
  assert.equal(paceNodes.length, 1);
  assert.equal(paceNodes[0].props['data-estimated-limit-at'], soon);
  assert.match(text(paceNodes[0]), /Linear pace est\.: limit in 1h 15m/);
});
