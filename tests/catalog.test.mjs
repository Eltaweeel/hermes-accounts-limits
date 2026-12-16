import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { SourceTextModule, SyntheticModule, createContext } from 'node:vm';

const source = await readFile(new URL('../catalog/desktop/plugin.js', import.meta.url), 'utf8');
let activeRender;
function harness(responses = {}) {
  const calls = [], queries = [], mutations = [], navigations = [];
  let connection = 'server-one', profile = 'default';
  const host = { state: { connectionId: { get: () => connection }, profile: { get: () => profile }, focusedSessionOwner: { get: () => responses.owner ?? null } }, navigate: p => navigations.push(p) };
  const jsx = (type, props, key) => ({ type, props: props || {}, key });
  const queryClient = { invalidateQueries: x => calls.push(['invalidate', x]), removeQueries: x => calls.push(['remove', x]), cancelQueries: x => calls.push(['cancel', x]) };
  const slots = new Map(); let current, index = 0;
  const renderComponent = node => { if (typeof node?.type !== 'function') return node; current = node.type; index = 0; return renderComponent(node.type(node.props)); };
  const sdk = { host, useValue: atom => atom.get(), useQueryClient: () => queryClient,
    useQuery: opts => { queries.push(opts); const value = responses[opts.queryKey[1]]; return { data: value instanceof Error ? undefined : value, isError: value instanceof Error, error: value }; },
    useMutation: opts => { mutations.push(opts); return { isPending: false, mutate: body => opts.mutationFn(body).then(v => opts.onSuccess?.(v)).catch(e => opts.onError?.(e)) }; },
    ROUTES_AREA: 'routes', SIDEBAR_NAV_AREA: 'nav', STATUSBAR_AREAS: { right: 'right' }, PALETTE_AREA: 'palette' };
  const rest = (path, opts) => { calls.push([path, opts]); return typeof responses[path] === 'function' ? responses[path](opts) : Promise.resolve(responses[path] || {}); };
  const context = createContext({ URLSearchParams, Intl, Date, document: undefined });
  const modules = {
    '@hermes/plugin-sdk': sdk,
    react: { useState: initial => { const owner = current, i = index++; if (!slots.has(owner)) slots.set(owner, []); const row = slots.get(owner); if (!(i in row)) row[i] = typeof initial === 'function' ? initial() : initial; return [row[i], value => { row[i] = typeof value === 'function' ? value(row[i]) : value; }]; }, useEffect: () => {} },
    'react/jsx-runtime': { jsx, jsxs: jsx },
  };
  const mod = new SourceTextModule(source, { context });
  const imports = new Map();
  async function load() {
    await mod.link(name => { if (!imports.has(name)) { const values = modules[name]; assert.ok(values, name); imports.set(name, new SyntheticModule(Object.keys(values), function () { for (const [k,v] of Object.entries(values)) this.setExport(k,v); }, { context })); } return imports.get(name); });
    await mod.evaluate();
    const contributions = [];
    mod.namespace.default.register({ rest, registerMany: x => contributions.push(...x) });
    return contributions;
  }
  activeRender = renderComponent;
  return { load, calls, queries, mutations, navigations, render: renderComponent, setScope: (c,p) => { connection=c; profile=p; } };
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
  button(tree, 'Pricing & filters').props.onClick();
  tree = c.find(x => x.area === 'routes').render();
  assert.equal(h.calls.filter(c => c[0] === '/analytics/profiles').length, 0);
  button(tree, 'Choose profiles').props.onClick();
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(h.calls.filter(c => c[0] === '/analytics/profiles').length, 1);
  tree = c.find(x => x.area === 'routes').render();
  button(tree, 'A').props.onClick();
  tree = c.find(x => x.area === 'routes').render();
  button(tree, 'Save profile scope').props.onClick();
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
  button(route(), 'Pricing & filters').props.onClick();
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
