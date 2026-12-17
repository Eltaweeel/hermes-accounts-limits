// Mocked SDK/React hook + element-tree tests; NOT Electron or real React Query.
// Run: node --experimental-vm-modules --test tests/frontend.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import vm from 'node:vm';

function atom(value) {
  const listeners = new Set();
  return { get: () => value, set(next) { value = next; for (const fn of listeners) fn(next); },
    listen(fn) { listeners.add(fn); return () => listeners.delete(fn); } };
}
const now = Date.now();
const status = (extra = {}) => ({ profile: 'default', mode: 'pool_ab', strategy: 'round_robin',
  fetched_at: new Date(now).toISOString(), revision: 'r1', accounts: [
    {key:'A', id:'public-a', label:'Account A', status:'ready', unexpected:false, cooldown_until:null},
    {key:'B', id:'public-b', label:'Account B', status:'cooldown', unexpected:false, cooldown_until:'2026-11-13T00:00:00Z'}
  ], warnings: [], effect: 'New credential selections only; existing requests are not rebound.', ...extra });
const flush = () => new Promise(resolve => setImmediate(resolve));
async function load({routes, routePromise, waitRoutes=true, captureGatewayFileDownload, os} = {}) {
  const source = await readFile(new URL('../desktop/plugin.js', import.meta.url), 'utf8');
  const calls = [], registrations = [], disposers = [], queries = [], mutations = [], invalidations = [];
  const host = {state:{profile:atom('default'),connectionId:atom('vps'),gateway:atom('open'),
    focusedSessionOwner:atom(null),
    focusedSessionId:atom('rt-sess-1'),focusedStoredSessionId:atom('stored-sess-1'),model:atom('gpt-6.2-sol')},
    profileRoutes: async () => routePromise ? await routePromise : routes ?? [{profile:'default',targetProfile:'default',connectionId:'vps'}],
    navigate: path => calls.push(['navigate',path])};
  let queryResult = {data:status(),isError:false,isPending:false,isFetching:false};
  let usageResult = {data:{fetched_at:new Date(now).toISOString(),accounts:[]}};
  let agyResult = {data:undefined,isError:false,isFetching:false};
  let accountsResult = {data:undefined,isError:false,isFetching:false};
  let analyticsSummaryResult = {data:undefined,isError:false,isLoading:false,isFetching:false};
  let analyticsConfigResult = {data:undefined,isError:false,isLoading:false,isFetching:false};
  let analyticsAccountsResult = {data:undefined,isError:false,isLoading:false,isFetching:false};
  const cache = new Map();
  const removals = [];
  const client = {getQueryData: key => key.at(-1)==='status' ? queryResult.data : cache.get(JSON.stringify(key)) ?? usageResult.data,
    setQueryData: (key, update) => {const id=JSON.stringify(key); cache.set(id,typeof update==='function'?update(cache.get(id) ?? usageResult.data):update);},
    removeQueries: x => {removals.push(x);},
    invalidateQueries: x => {invalidations.push(x); return Promise.resolve();}};
  const element = (type, props, key) => ({type,props:props ?? {},key});
  const DropdownMenu = ({ open, onOpenChange, children }) => ({
    type: 'div',
    props: { 'data-dropdown-root': 'true', 'data-open': String(Boolean(open)), onOpenChange, children }
  });
  const DropdownMenuTrigger = ({ asChild, children }) => children;
  const DropdownMenuContent = props => ({ type: 'div', props: { role: 'menu', ...props } });
  const DropdownMenuItem = ({ onSelect, children, ...rest }) => ({
    type: 'button',
    props: { type: 'button', role: 'menuitem', onSelect, onClick: onSelect, ...rest, children }
  });
  const DropdownMenuSeparator = props => ({ type: 'hr', props: { role: 'separator', ...props } });
  const sdk = {host, atom, useValue: x => x.get(), useQueryClient: () => client,
    DropdownMenu, DropdownMenuTrigger, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator,
    useQuery: options => {queries.push(options); const key=options.queryKey; if (key.includes('analytics-summary')) return analyticsSummaryResult; if (key.includes('analytics-config')) return analyticsConfigResult; if (key.includes('analytics-accounts')) return analyticsAccountsResult; if(key.includes('analytics-profiles')) return options.enabled ? {data:{active_profile:'default',profiles:['default','work','dev']}} : {}; const kind=key.at(-1); return kind === 'usage'
      ? usageResult : kind === 'agy' ? agyResult : kind === 'accounts' ? accountsResult : queryResult;},
    useMutation: options => {mutations.push(options); return {isPending:false,mutate: async variables => {
      try {const result = await options.mutationFn(variables); await options.onSuccess?.(result,variables);}
      catch(error) {await options.onError?.(error,variables);}
      finally {await options.onSettled?.(undefined,undefined,variables);}
    }};}, ROUTES_AREA:'routes',SIDEBAR_NAV_AREA:'sidebar.nav',STATUSBAR_AREAS:{right:'statusBar.right'},PALETTE_AREA:'palette',
    COMPOSER_AREAS:{actions:'composer.actions'},SESSION_ROW_AREAS:{trailing:'sessionRow.trailing'},
    ...(captureGatewayFileDownload ? {captureGatewayFileDownload} : {})};
  const hookStore = new Map();
  let activeKey = 'root';
  let hookCursor = 0;
  const getSlots = () => { if (!hookStore.has(activeKey)) hookStore.set(activeKey, []); return hookStore.get(activeKey); };
  const reactMock = {
    useRef: value => {
      const slots = getSlots();
      const i = hookCursor++;
      if (!(i in slots)) slots[i] = { current: value };
      return slots[i];
    },
    useState: init => {
      const slots = getSlots();
      const i = hookCursor++;
      if (!(i in slots)) slots[i] = typeof init === 'function' ? init() : init;
      return [slots[i], next => { slots[i] = typeof next === 'function' ? next(slots[i]) : next; }];
    },
    useEffect: () => {},
  };
  const context = vm.createContext({console,Date,Map,Set,Number,JSON,Error,Object});
  const modules = {'@hermes/plugin-sdk':sdk,'react':reactMock,
    'react/jsx-runtime':{jsx:element,jsxs:element}};
  const mod = new vm.SourceTextModule(source,{context});
  await mod.link(spec => {assert.ok(modules[spec], `Forbidden import ${spec}`);
    return new vm.SyntheticModule(Object.keys(modules[spec]),function(){for(const [k,v] of Object.entries(modules[spec]))this.setExport(k,v);},{context});});
  await mod.evaluate();
  const ctx = {registerMany: entries => registrations.push(...entries),register: entry => registrations.push(entry),
    onDispose: fn => disposers.push(fn),rest: async (...args) => {calls.push(args); return status({revision:'r2'});},
    ...(os ? {os} : {})};
  mod.namespace.default.register(ctx);
  if(waitRoutes) await flush();
  function expand(node, path = 'root') {if(Array.isArray(node))return node.flatMap((c,idx)=>expand(c,`${path}[${idx}]`)); if(!node || typeof node!=='object')return node;
    if(typeof node.type === 'function'){const prevKey=activeKey,prevCursor=hookCursor,compPath=`${path}/${node.type.name||'anon'}:${node.key??''}`; activeKey=compPath; hookCursor=0; const out=node.type(node.props); activeKey=prevKey; hookCursor=prevCursor; return expand(out,compPath);}
    return {...node,props:{...node.props,children:expand(node.props.children,path)}};}
  const render = (area, props) => {
    activeKey = `area:${area}`;
    hookCursor = 0;
    const reg = registrations.find(x=>x.area===area);
    const fn = reg.render ?? reg.data?.render;
    return expand(fn(props), `area:${area}`);
  };
  return {api:mod.namespace,host,ctx,calls,registrations,queries,mutations,invalidations,removals,render,disposers,
    client,cache,setStatus: value => {queryResult = value;}, setUsage: value => {usageResult = value;}, setAgy: value => {agyResult = value;}, setAccounts: value => {accountsResult = value;}, setAnalyticsSummary: value => {analyticsSummaryResult = value;}, setAnalyticsConfig: value => {analyticsConfigResult = value;}, setAnalyticsAccounts: value => {analyticsAccountsResult = value;}};
}
function nodes(tree) {if(Array.isArray(tree))return tree.flatMap(nodes); if(!tree || typeof tree!=='object')return [];
  return [tree,...nodes(tree.props?.children)];}
const text = tree => JSON.stringify(tree);

test('usage reads allow bounded multi-provider latency without shortening to 30 seconds',async()=>{
  const h=await load();h.render('routes');h.ctx.rest=async(path,options)=>{h.calls.push([path,options]);return {accounts:[]};};
  await h.queries.find(q=>q.queryKey.at(-1)==='usage').queryFn();
  // Two sequential Antigravity /usage reads (30s each, bounded) plus Codex/Claude.
  assert.equal(h.calls[0][1].timeoutMs,90000);
});

test('async route inventory stays disabled until resolved and fails closed',async()=>{
  let resolve;const h=await load({routePromise:new Promise(r=>resolve=r),waitRoutes:false});
  assert.doesNotThrow(()=>h.render('routes'));
  assert.ok(nodes(h.render('routes')).filter(n=>n.props['data-mode']).every(n=>n.props.disabled));
  resolve([{profile:'default',targetProfile:'default',connectionId:'vps'}]);await flush();
  assert.ok(nodes(h.render('routes')).filter(n=>n.props['data-mode']).every(n=>!n.props.disabled));
  let reject;const j=await load({routePromise:new Promise((r,e)=>reject=e),waitRoutes:false});
  reject(new Error('inventory offline'));await flush();
  assert.ok(nodes(j.render('routes')).filter(n=>n.props['data-mode']).every(n=>n.props.disabled));
});
test('route remap is revalidated asynchronously before dispatch',async()=>{
  const h=await load();const button=nodes(h.render('routes')).find(n=>n.props['data-mode']);
  h.host.profileRoutes=async()=>[{profile:'default',targetProfile:'private',connectionId:'vps'}];
  await button.props.onClick();assert.equal(h.calls.length,0);
  assert.ok(nodes(h.render('routes')).filter(n=>n.props['data-mode']).every(n=>n.props.disabled));
});
test('ABA during route lookup prevents REST dispatch',async()=>{
  const h=await load();let release;h.host.profileRoutes=()=>new Promise(r=>release=r);
  const pending=nodes(h.render('routes')).find(n=>n.props['data-mode']).props.onClick();
  h.host.profileRoutes=async()=>[{profile:'default',targetProfile:'default',connectionId:'vps'}];
  h.host.state.connectionId.set('elsewhere');h.host.state.connectionId.set('vps');
  release([{profile:'default',targetProfile:'default',connectionId:'vps'}]);await pending;
  assert.equal(h.calls.length,0);
});
test('registers native page, sidebar, status chip, palette, composer account selector and session row badge',async()=>{
  const h=await load(); assert.equal(h.registrations.length,6);
  assert.equal(h.registrations.find(x=>x.area==='sidebar.nav').data.label,'Accounts & Limits');
  assert.ok(h.registrations.find(x=>x.area==='composer.actions'));
  assert.ok(h.registrations.find(x=>x.area==='sessionRow.trailing')?.data?.render);
  h.registrations.find(x=>x.area==='palette').data.run();
  h.render('statusBar.right').props.onClick();
  assert.deepEqual(h.calls,[['navigate','/accounts-limits'],['navigate','/accounts-limits']]);
});
test('pure status uses 70/30 weighted pool label; finite bounded numeric usage only',async()=>{
  const {api}=await load(); assert.match(api.modeLabel('pool_ab'),/70\/30/);
  assert.match(api.modeLabel('pool_ba'),/70\/30/);
  assert.equal(api.percent(0),0); assert.equal(api.percent(100),100); assert.equal(api.percent(42.5),42.5);
  for(const x of [null,undefined,NaN,Infinity,-1,101,'30']) assert.equal(api.percent(x),null);
  assert.equal(api.isStale('bad',60000,now),true);
  assert.equal(api.isStale(new Date(now-60001).toISOString(),60000,now),true);
});
test('page has exactly four mode controls, metadata, cooldown and effect footer',async()=>{
  const h=await load(), tree=h.render('routes');
  assert.equal(nodes(tree).filter(n=>n.props['data-mode']).length,4);
  assert.match(text(tree),/public-a/); assert.match(text(tree),/cooldown/);
  assert.match(text(tree),/existing requests are not rebound/);
  assert.ok(h.queries.find(q=>q.queryKey.at(-1)==='status').refetchInterval>=15000);
  assert.equal(h.queries.find(q=>q.queryKey.at(-1)==='usage').refetchInterval,30000);
});
test('targeted refresh merges only its account and guards duplicate clicks',async()=>{
  const h=await load();h.setUsage({data:{accounts:[{key:'A',label:'A',fetched_at:'2026-01-01T00:00:00Z'},{key:'B',label:'B',fetched_at:'2026-01-01T00:00:00Z'}]}});
  let release;h.ctx.rest=(path,options)=>{h.calls.push([path,options]);return new Promise(r=>release=r);};
  const buttons=nodes(h.render('routes')).filter(n=>n.props['data-refresh']);
  const a=buttons.find(n=>n.props['data-refresh']==='A');assert.ok(a);
  const first=a.props.onClick();a.props.onClick();await flush();assert.equal(h.calls.length,1);
  assert.equal(h.calls[0][0],'/usage?account=A&refresh=true');
  release({fetched_at:new Date(now).toISOString(),accounts:[{key:'A',label:'A fresh',fetched_at:new Date(now).toISOString()}]});await first;
  const cached=h.client.getQueryData(h.queries.find(q=>q.queryKey.at(-1)==='usage').queryKey);
  assert.equal(cached.accounts.find(x=>x.key==='B').label,'B');
  assert.equal(cached.accounts.find(x=>x.key==='A').label,'A fresh');
});
test('targeted failures retain cached rows and expose error; More info reads unavailable account',async()=>{
  const h=await load();h.setUsage({data:{accounts:[{key:'B',label:'Old B',available:false,fetched_at:new Date(now).toISOString()}]}});
  h.ctx.rest=async(path)=>{h.calls.push([path]);throw new Error('PRIVATE');};
  const more=nodes(h.render('routes')).find(n=>n.props['data-more']==='B');await more.props.onClick();
  assert.equal(h.calls[0][0],'/usage?account=B&refresh=true');
  const tree=h.render('routes');assert.match(text(tree),/Refresh failed/);assert.match(text(tree),/Old B/);
  assert.doesNotMatch(text(tree),/PRIVATE/);assert.match(text(tree),/Last updated/);
});
test('targeted response is discarded after ABA or disposal',async()=>{
  for(const dispose of [false,true]) {
    const h=await load();let release;h.ctx.rest=()=>new Promise(r=>release=r);
    const refresh=nodes(h.render('routes')).find(n=>n.props['data-refresh']==='A').props.onClick();await flush();
    if(dispose)for(const fn of h.disposers)fn();
    else {h.host.state.connectionId.set('other');h.host.state.connectionId.set('vps');}
    release({accounts:[{key:'A',label:'Wrong',fetched_at:new Date(now).toISOString()}]});await refresh;
    assert.equal(h.cache.size,0);
  }
});
test('older poll cannot overwrite newer targeted result',async()=>{
  const h=await load();h.render('routes');const q=h.queries.find(x=>x.queryKey.at(-1)==='usage');
  let finish;h.ctx.rest=()=>new Promise(r=>finish=r);const poll=q.queryFn();await flush();
  h.client.setQueryData(q.queryKey,{accounts:[{key:'A',fetched_at:'2026-11-12T10:00:00Z'}]});
  finish({fetched_at:'2026-11-12T09:00:00Z',accounts:[{key:'A',fetched_at:'2026-11-12T09:00:00Z'}]});await poll;
  assert.equal(h.client.getQueryData(q.queryKey).accounts[0].fetched_at,'2026-11-12T10:00:00Z');
});
test('query settlement merges again against newer targeted cache',async()=>{
  const h=await load();h.render('routes');const q=h.queries.find(x=>x.queryKey.at(-1)==='usage');
  assert.equal(typeof q.structuralSharing,'function');
  const settled=q.structuralSharing({accounts:[{key:'A',label:'new targeted',fetched_at:'2026-11-12T10:00:00Z'}]}, {accounts:[{key:'A',label:'old poll',fetched_at:'2026-11-12T09:00:00Z'},{key:'B',label:'B',fetched_at:'2026-11-12T09:00:00Z'}]});
  assert.equal(settled.accounts.find(r=>r.key==='A').label,'new targeted');
  assert.equal(settled.accounts.find(r=>r.key==='B').label,'B');
});
test('status chip polls metadata only; query identity includes connection and profile',async()=>{
  const h=await load(); h.render('statusBar.right'); assert.equal(h.queries.length,1);
  assert.ok(h.queries[0].queryKey.includes('vps')); assert.ok(h.queries[0].queryKey.includes('default'));
});
test('wrong profile and missing connection disable reads and writes',async()=>{
  for(const field of ['profile','connectionId']) {const h=await load();h.host.state[field].set(field==='profile'?'other':null);
    const tree=h.render('routes'); assert.ok(h.queries.every(q=>q.enabled===false));
    assert.ok(nodes(tree).filter(n=>n.props['data-mode']).every(n=>n.props.disabled));}
});
test('warnings, unexpected credentials, bad profile, stale and failed reads block writes',async()=>{
  const variants=[{data:status({warnings:['Inspect credentials']})},{data:status({accounts:[{unexpected:true}]})},
    {data:status({profile:'other'})},{data:status({fetched_at:'bad'})},{data:status(),isError:true,error:new Error('Offline')}];
  for(const value of variants){const h=await load();h.setStatus(value);const tree=h.render('routes');
    assert.ok(nodes(tree).filter(n=>n.props['data-mode']).every(n=>n.props.disabled));}
});
test('callback posts exact revision and mode once while concurrent clicks are pending',async()=>{
  const h=await load();let release;h.ctx.rest=(...args)=>{h.calls.push(args);return new Promise(r=>{release=r;});};
  const buttons=nodes(h.render('routes')).filter(n=>n.props['data-mode']);
  const first=buttons[0].props.onClick();await flush();const second=buttons[1].props.onClick();await flush();
  assert.equal(h.calls.length,1);assert.equal(h.calls[0][0],'/mode');assert.equal(h.calls[0][1].method,'POST');
  assert.equal(h.calls[0][1].body.revision,'r1');assert.equal(h.calls[0][1].body.mode,buttons[0].props['data-mode']);
  release(status({revision:'r2'}));await Promise.all([first,second]);assert.ok(h.invalidations.length>0);
});
test('switching route before callback prevents REST; switched response has no UI effects, including ABA',async()=>{
  const h=await load();const button=nodes(h.render('routes')).find(n=>n.props['data-mode']);
  h.host.state.connectionId.set('elsewhere');await button.props.onClick();assert.equal(h.calls.length,0);
  const j=await load();let release;j.ctx.rest=()=>new Promise(r=>{release=r;});
  const pending=nodes(j.render('routes')).find(n=>n.props['data-mode']).props.onClick();await flush();
  j.host.state.connectionId.set('elsewhere');j.host.state.connectionId.set('vps');release(status());await pending;
  assert.equal(j.invalidations.length,0);
});
test('changed revision is refused before REST and 409 refreshes only original current scope',async()=>{
  const h=await load();const button=nodes(h.render('routes')).find(n=>n.props['data-mode']);
  h.setStatus({data:status({revision:'new'})});await button.props.onClick();assert.equal(h.calls.length,0);
  const j=await load();j.ctx.rest=async()=>{throw Object.assign(new Error('Conflict'),{status:409});};
  await nodes(j.render('routes')).find(n=>n.props['data-mode']).props.onClick();assert.ok(j.invalidations.length>0);
});
test('scoped query refuses old route and validates backend status profile',async()=>{
  const h=await load();h.render('routes');const q=h.queries[0];h.host.state.profile.set('other');
  await assert.rejects(q.queryFn(),/scope|route/i);assert.equal(h.calls.length,0);
  const j=await load();j.ctx.rest=async()=>status({profile:'other'});j.render('routes');
  await assert.rejects(j.queries[0].queryFn(),/profile/i);
});
test('usage rendering shows A/B/Claude, stale/unavailable, and bars only for valid percentages',async()=>{
  const h=await load();h.setUsage({isError:true,data:{fetched_at:'invalid',accounts:[
    {key:'A',label:'A',available:true,plan:'Test',fetched_at:new Date(now).toISOString(),windows:[
      {label:'5h',used_percent:25,resets_at:'2026-11-13T00:00:00Z',scope:'account'},
      {label:'week',used_percent:'50',resets_at:null,scope:'account'},
      {label:'bad',used_percent:101,resets_at:null,scope:'account'}]},
    {key:'B',label:'B',available:false,unavailable_reason:'Provider offline',fetched_at:'bad',windows:[]},
    {key:'claude',label:'Claude',available:true,plan:null,fetched_at:'bad',windows:[{label:'week',used_percent:null}]}
  ]}});
  const tree=h.render('routes');const bars=nodes(tree).filter(n=>n.props.role==='progressbar');
  // Only the valid numeric window gets a bar; it shows remaining (100-25).
  assert.equal(bars.length,1);assert.equal(bars[0].props['aria-valuenow'],75);assert.equal(bars[0].props['aria-valuemax'],100);
  for(const expected of [/Claude/,/Unknown/,/Provider offline/,/stale/,/Usage request failed/,/75% left/,/25% used/]) assert.match(text(tree),expected);
});
test('Antigravity subscription displays four grouped quotas and scoped refresh',async()=>{
  const h=await load();h.setUsage({data:{fetched_at:new Date(now).toISOString(),accounts:[
    {key:'antigravity-A',label:'Antigravity A (main) · live',available:true,plan:null,
      fetched_at:new Date(now).toISOString(),cache_age_seconds:12,refresh_coalesced:true,
      windows:['Gemini Models','Claude and GPT models'].flatMap(group=>['Weekly Limit Remaining','Five Hour Limit Remaining'].map(label=>({label:`${group} · ${label}`,used_percent:25,remaining_percent:75,scope:'antigravity-subscription',resets_at:'2026-11-24T18:34:05+00:00'})))}
  ]}});
  const tree=h.render('routes');
  const bars=nodes(tree).filter(n=>n.props.role==='progressbar');assert.equal(bars.length,4);
  assert.ok(bars.every(n=>n.props['aria-valuenow']===75));
  for(const phrase of [/75% left/,/Gemini · Weekly/,/Claude & GPT · 5-hour/,/AI Studio\/API billing/,/cache age 12s/,/refresh coalesced/])assert.match(text(tree),phrase);
  h.ctx.rest=async(path,options)=>{h.calls.push([path,options]);return {accounts:[{key:'antigravity-A',available:false,windows:[],fetched_at:new Date(now).toISOString()}]};};
  await nodes(tree).find(n=>n.props['data-refresh']==='antigravity-A').props.onClick();
  assert.equal(h.calls[0][0],'/usage?account=antigravity-A&refresh=true');
  assert.match(text(tree),/local timezone/i);
});
test('ambiguous or unmapped routes fail closed while non-default verified profiles work',async()=>{
  for(const routes of [[],
    [{profile:'default',targetProfile:'default',connectionId:'vps'},{profile:'default',targetProfile:'default',connectionId:'vps'}]]){
    const h=await load({routes});
    const tree=h.render('routes');assert.ok(h.queries.every(q=>!q.enabled));
    assert.ok(nodes(tree).filter(n=>n.props['data-mode']).every(n=>n.props.disabled));
  }
  // Non-default profile on another gateway/profile works when verified
  const w=await load({routes:[{profile:'work',targetProfile:'work',connectionId:'team-gw'}]});
  w.host.state.connectionId.set('team-gw');w.host.state.profile.set('work');
  await flush();
  w.setStatus({data:status({profile:'work'}),isError:false,isPending:false,isFetching:false});
  const wTree=w.render('routes');
  assert.ok(nodes(wTree).filter(n=>n.props['data-mode']).every(n=>!n.props.disabled));
});
test('mutation failure is visible without raw backend body, success includes limited effect',async()=>{
  const h=await load();h.ctx.rest=async()=>{throw Object.assign(new Error('PRIVATE RAW BODY'),{status:403});};
  await nodes(h.render('routes')).find(n=>n.props['data-mode']).props.onClick();
  assert.match(text(h.render('routes')),/Mode change refused/);assert.doesNotMatch(text(h.render('routes')),/PRIVATE RAW BODY/);
  const j=await load();await nodes(j.render('routes')).find(n=>n.props['data-mode']).props.onClick();
  assert.match(text(j.render('routes')),/Mode saved for new credential selections/);
});
test('inflight reads and mutation completion are suppressed after plugin disposal',async()=>{
  const h=await load();let release;h.ctx.rest=()=>new Promise(r=>{release=r;});h.render('routes');
  const read=h.queries[0].queryFn();await flush();for(const dispose of h.disposers)dispose();release(status());
  await assert.rejects(read,/scope|route/i);
  const j=await load();let saved;j.ctx.rest=()=>new Promise(r=>{saved=r;});
  const pending=nodes(j.render('routes')).find(n=>n.props['data-mode']).props.onClick();await flush();
  for(const dispose of j.disposers)dispose();saved(status());await pending;assert.equal(j.invalidations.length,0);
});

const agyStatus=(extra={})=>({profile:'default',active:'A',revision:'g1',fetched_at:new Date(now).toISOString(),workers_running:0,warnings:[],
  accounts:[{key:'A',saved:true,live:true,role:'main'},{key:'B',saved:true,live:false,role:'secondary'}],...extra});
test('Antigravity section polls its own scoped status and validates profile',async()=>{
  const h=await load();h.render('routes');
  const q=h.queries.find(x=>x.queryKey.at(-1)==='agy');
  assert.ok(q.queryKey.includes('vps')&&q.queryKey.includes('default'));
  assert.equal(q.refetchInterval,15000);
  h.ctx.rest=async(path,options)=>{h.calls.push([path,options]);return agyStatus();};
  const data=await q.queryFn();assert.equal(h.calls[0][0],'/antigravity/accounts');assert.equal(data.active,'A');
  h.ctx.rest=async()=>({profile:'other'});await assert.rejects(q.queryFn());
});
test('switch posts exact account and revision; live account button disabled',async()=>{
  const h=await load();h.setAgy({data:agyStatus(),isError:false});
  const tree=h.render('routes');
  assert.match(text(tree),/Live account: Antigravity A \(main\)/);
  const a=nodes(tree).find(n=>n.props['data-agy-select']==='A'),b=nodes(tree).find(n=>n.props['data-agy-select']==='B');
  assert.equal(a.props.disabled,true);assert.equal(b.props.disabled,false);
  h.ctx.rest=async(path,options)=>{h.calls.push([path,options]);return agyStatus({active:'B',revision:'g2'});};
  await b.props.onClick();
  const posts=h.calls.filter(c=>c[0]==='/antigravity/select');
  assert.equal(posts.length,1);
  assert.deepEqual(JSON.parse(JSON.stringify(posts[0][1].body)),{account:'B',revision:'g1',stop_workers:false});
  const keys=h.invalidations.map(x=>x.queryKey.at(-1));assert.ok(keys.includes('agy')&&keys.includes('usage'));
});
test('running workers block switch until stop is explicitly ticked; missing login disables button',async()=>{
  const h=await load();h.setAgy({data:agyStatus({workers_running:2,accounts:[{key:'A',saved:true,live:true},{key:'B',saved:false,live:false}]}),isError:false});
  let tree=h.render('routes');
  assert.match(text(tree),/2 Antigravity worker\(s\) running/);
  const b=nodes(tree).find(n=>n.props['data-agy-select']==='B');assert.equal(b.props.disabled,true);assert.match(text(b),/no login saved/);
  h.setAgy({data:agyStatus({workers_running:1}),isError:false});
  tree=h.render('routes');
  assert.equal(nodes(tree).find(n=>n.props['data-agy-select']==='B').props.disabled,true);
  nodes(tree).find(n=>n.props['data-agy-stop']).props.onChange({target:{checked:true}});
  tree=h.render('routes');
  const ready=nodes(tree).find(n=>n.props['data-agy-select']==='B');assert.equal(ready.props.disabled,false);
  h.ctx.rest=async(path,options)=>{h.calls.push([path,options]);return agyStatus({active:'B',stopped_workers:1});};
  await ready.props.onClick();
  assert.equal(JSON.parse(JSON.stringify(h.calls.find(c=>c[0]==='/antigravity/select')[1].body)).stop_workers,true);
});
test('old backend (agy status error) and wrong profile disable switching with explicit reason',async()=>{
  const h=await load();h.setAgy({data:undefined,isError:true});
  let tree=h.render('routes');
  assert.match(text(tree),/backend may need the upgrade/);
  assert.ok(nodes(tree).filter(n=>n.props['data-agy-select']).every(n=>n.props.disabled));
  const w=await load();w.host.state.profile.set('other');w.setAgy({data:agyStatus(),isError:false});
  tree=w.render('routes');
  assert.ok(nodes(tree).filter(n=>n.props['data-agy-select']).every(n=>n.props.disabled));
  assert.ok(w.queries.filter(q=>q.queryKey.at(-1)==='agy').every(q=>q.enabled===false));
});
test('switch 409 shows nothing-changed message without raw body',async()=>{
  const h=await load();h.setAgy({data:agyStatus(),isError:false});
  const tree=h.render('routes');
  h.ctx.rest=async()=>{const e=new Error('SECRET backend detail');e.status=409;throw e;};
  await nodes(tree).find(n=>n.props['data-agy-select']==='B').props.onClick();
  const page=text(h.render('routes'));
  assert.match(page,/Nothing was changed/);assert.doesNotMatch(page,/SECRET/);
});
test('localTime formats reset timestamps and handles bad input',async()=>{
  const {api}=await load();
  const formatted=api.localTime('2026-11-24T23:28:20+00:00');
  assert.notEqual(formatted,'Unknown');
  assert.match(formatted,/\d{2}:\d{2}/);
  assert.equal(api.localTime('bad'),'Unknown');
});

test('Codex cards mark exactly which account is in use and switch with one click',async()=>{
  const h=await load();h.setStatus({data:status({mode:'a_first',strategy:'fill_first',accounts:[
    {key:'A',id:'public-a',label:'Account A',status:'ok',unexpected:false,cooldown_until:null},
    {key:'B',id:'public-b',label:'Account B',status:'ok',unexpected:false,cooldown_until:null}]}),isError:false});
  const tree=h.render('routes');
  assert.match(text(tree),/Codex in use/);assert.match(text(tree),/Account A · Account A/);
  const a=nodes(tree).find(n=>n.props['data-mode']==='a_first'),b=nodes(tree).find(n=>n.props['data-mode']==='b_first');
  assert.equal(a.props['aria-pressed'],true);assert.match(text(a),/Using A first/);assert.match(text(b),/Use account B/);
  await b.props.onClick();
  const post=h.calls.find(c=>c[0]==='/mode');assert.equal(post[1].body.mode,'b_first');
});
test('codexRoles: fill_first picks first healthy, cooldown skipped; round_robin marks rotation',async()=>{
  const {api}=await load();
  const future=new Date(now+3600e3).toISOString();
  assert.deepEqual({...api.codexRoles({strategy:'fill_first',accounts:[{key:'A',status:'ok'},{key:'B',status:'ok'}]},now)},{A:'in_use',B:'backup'});
  assert.deepEqual({...api.codexRoles({strategy:'fill_first',accounts:[{key:'A',status:'ok',cooldown_until:future},{key:'B',status:'ok'}]},now)},{A:'cooldown',B:'in_use'});
  assert.deepEqual({...api.codexRoles({strategy:'round_robin',accounts:[{key:'B',status:'ok'},{key:'A',status:'ok'}]},now)},{B:'rotation',A:'rotation'});
});
test('summary shows the live Antigravity account and resetLabel gives countdown',async()=>{
  const h=await load();h.setAgy({data:agyStatus(),isError:false});
  const tree=h.render('routes');assert.match(text(tree),/Antigravity live/);assert.match(text(tree),/Live · in use/);
  const {api}=await load();
  assert.match(api.resetLabel(new Date(now+90*60e3).toISOString(),now),/resets in 1h 30m/);
  assert.match(api.resetLabel('bad',now),/Unknown/);
});

test('exhausted account gets Limit reached badge and is not shown as in use',async()=>{
  const {api}=await load();
  assert.equal(api.exhausted({available:true,windows:[{used_percent:100}]}),true);
  assert.equal(api.exhausted({available:true,windows:[{used_percent:82}]}),false);
  assert.deepEqual({...api.codexRoles({strategy:'fill_first',accounts:[{key:'A',status:'ok'},{key:'B',status:'ok'}]},now,new Set(['A']))},{A:'cooldown',B:'in_use'});
  const h=await load();h.setUsage({data:{fetched_at:new Date(now).toISOString(),accounts:[{key:'B',label:'B',available:true,fetched_at:new Date(now).toISOString(),windows:[{label:'Weekly',used_percent:100}]}]}});
  assert.match(text(h.render('routes')),/Limit reached/);
});

test('Antigravity pool buttons post /antigravity/mode, show rotating pill, and disable without both logins',async()=>{
  const h=await load();h.setAgy({data:agyStatus({mode:'a_first',strategy:'fill_first'}),isError:false});
  let tree=h.render('routes');
  const poolAB=nodes(tree).find(n=>n.props['data-agy-mode']==='pool_ab');
  const poolBA=nodes(tree).find(n=>n.props['data-agy-mode']==='pool_ba');
  assert.ok(poolAB&&poolBA);assert.equal(poolAB.props.disabled,false);assert.equal(poolBA.props.disabled,false);
  h.ctx.rest=async(path,options)=>{h.calls.push([path,options]);return agyStatus({mode:'pool_ab',strategy:'round_robin',revision:'g2'});};
  await poolAB.props.onClick();
  const post=h.calls.find(c=>c[0]==='/antigravity/mode');
  assert.ok(post);
  assert.deepEqual(JSON.parse(JSON.stringify(post[1].body)),{mode:'pool_ab',revision:'g1',stop_workers:false});
  h.setAgy({data:agyStatus({mode:'pool_ab',strategy:'round_robin',revision:'g2'}),isError:false});
  tree=h.render('routes');
  assert.match(text(tree),/A \+ B \(70\/30 · A→B\)/);
  assert.match(text(tree),/In rotation/);
  assert.equal(nodes(tree).find(n=>n.props['data-agy-select']==='A').props.disabled,false);
  h.setAgy({data:agyStatus({accounts:[{key:'A',saved:true,live:true,role:'main'},{key:'B',saved:false,live:false,role:'secondary'}]}),isError:false});
  tree=h.render('routes');
  assert.equal(nodes(tree).find(n=>n.props['data-agy-mode']==='pool_ab').props.disabled,true);
  assert.equal(nodes(tree).find(n=>n.props['data-agy-mode']==='pool_ba').props.disabled,true);
});

test('Codex cards display Codex CLI slot readiness from cli_slots',async()=>{
  const h=await load();h.setStatus({data:status({cli_slots:{A:{saved:true},B:{saved:false}}}),isError:false});
  const page=text(h.render('routes'));
  assert.match(page,/Codex CLI slot ready/);
  assert.match(page,/Codex CLI slot missing/);
});

test('inferProviderFromModel maps Codex, Antigravity, and Claude models across linked providers',async()=>{
  const {api}=await load();
  const providers=[
    {provider:'openai-codex',accounts:[{key:'A',label:'Primary'},{key:'B',label:'Secondary'}]},
    {provider:'antigravity-subscription-directsdk',accounts:[{key:'A',label:'AGY A'},{key:'B',label:'AGY B'}]},
    {provider:'claude-subscription-directsdk-experimental',accounts:[{key:'default',label:'Claude'}]},
  ];
  assert.equal(api.inferProviderFromModel('gpt-6.2-sol',providers),'openai-codex');
  assert.equal(api.inferProviderFromModel('gemini-4-neon',providers),'antigravity-subscription-directsdk');
  assert.equal(api.inferProviderFromModel('claude-opus-4-6',providers),'claude-subscription-directsdk-experimental');
  assert.equal(api.inferProviderFromModel('unknown-model',providers),null);
});

test('composer account selector pins active chat via /session-binding and renders failover badge',async()=>{
  const h=await load();
  const catalog={
    api_version:4, profile:'default', pool_ratio:[70,30],
    providers:[
      {provider:'openai-codex',label:'OpenAI Codex',mode:'pool_ba',accounts:[
        {key:'A',label:'acct-primary',status:'cooldown'},
        {key:'B',label:'acct-secondary',status:'ok'}
      ]},
      {provider:'antigravity-subscription-directsdk',label:'Antigravity (Google)',mode:'a_first',accounts:[
        {key:'A',label:'Antigravity A',status:'ok'},
        {key:'B',label:'Antigravity B',status:'ok'}
      ]}
    ],
    bindings:{'stored-sess-1':{providers:{'openai-codex':'A'}}},
    runtime:{'stored-sess-1':{'openai-codex':{pinned:'A',active:'B',failed_over:true,reason:'Pinned A hit limit; auto-failed over to B.'}}}
  };
  h.setAccounts({data:catalog,isError:false,isFetching:false});
  const composer=h.render('composer.actions');
  const styleNode=nodes(composer).find(n=>n.type==='style');
  assert.ok(styleNode,'composer trigger injects theme CSS');
  assert.match(String(styleNode.props.children),/--ui-text-primary/);
  const ddRoot=nodes(composer).find(n=>n.props['data-dropdown-root']);
  assert.ok(ddRoot,'uses native SDK DropdownMenu portal');
  const trigger=nodes(composer).find(n=>n.props['data-chat-account-select']);
  assert.ok(trigger);
  assert.equal(trigger.type,'button','uses SDK DropdownMenu trigger button');
  assert.equal(trigger.props['data-chat-account-value'],'openai-codex::A');
  const failoverBadge=nodes(composer).find(n=>n.props['data-chat-failover-badge']);
  assert.ok(failoverBadge);
  assert.match(text(failoverBadge),/Failover → B/);
  // Opening DropdownMenu renders portaled content with align=end, side=top, collisionPadding=8
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return {ok:true};};
  ddRoot.props.onOpenChange(true);
  const openComposer=h.render('composer.actions');
  const menu=nodes(openComposer).find(n=>n.props['data-chat-account-menu']);
  assert.ok(menu,'SDK DropdownMenuContent renders');
  assert.equal(menu.props.align,'end');
  assert.equal(menu.props.side,'top');
  assert.equal(menu.props.collisionPadding,8);
  const optB=nodes(openComposer).find(n=>n.props['data-chat-account-option']==='openai-codex::B');
  assert.ok(optB);
  await optB.props.onSelect();
  assert.equal(h.calls[0][0],'/session-binding');
  assert.deepEqual(JSON.parse(JSON.stringify(h.calls[0][1].body)),{
    session_id:'rt-sess-1',stored_session_id:'stored-sess-1',provider:'openai-codex',account:'B'
  });
  // Selecting Auto resets to Auto (account: null)
  const optAuto=nodes(openComposer).find(n=>n.props['data-chat-account-option']==='');
  assert.ok(optAuto);
  await optAuto.props.onSelect();
  assert.equal(h.calls[1][1].body.account,null);
  // Sidebar badge renders failover pill for pinned session and null for unpinned
  const badge=h.render('sessionRow.trailing',{sessionId:'stored-sess-1'});
  assert.match(text(badge),/⚡ Codex A→B/);
  assert.equal(h.render('sessionRow.trailing',{sessionId:'other-sess'}),null);
  // AccountsPage lists active per-chat pin with Reset to Auto button
  const page=h.render('routes');
  const resetBtn=nodes(page).find(n=>n.props['data-clear-session-binding']==='stored-sess-1:openai-codex');
  assert.ok(resetBtn);
});

test('errorStatus parses HTTP codes from Electron IPC serialized error messages',async()=>{
  const {api}=await load();
  assert.equal(api.errorStatus({status:409}),409);
  assert.equal(api.errorStatus(new Error("Error invoking remote method 'hermes:api': Error: 403: {\"detail\":\"forbidden\"}")),403);
  assert.equal(api.errorStatus(new Error('HTTP 422: Unprocessable Entity')),422);
  assert.equal(api.errorStatus(new Error('Network failure')),undefined);
});

test('Codex recovery button posts /recover when has_pending_recovery is true',async()=>{
  const h=await load();
  h.setStatus({data:status({has_pending_recovery:true,warnings:['Previous routing update did not finish cleanly.']}),isError:false});
  const tree=h.render('routes');
  const btn=nodes(tree).find(n=>n.props['data-recover-pending']==='true');
  assert.ok(btn,'renders pending recovery button');
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return status({has_pending_recovery:false});};
  await btn.props.onClick();
  assert.equal(h.calls[0][0],'/recover');
  assert.equal(h.calls[0][1].method,'POST');
});

test('Codex 3-account pool posts strategy+primary for C and supports dynamic modeLabel',async()=>{
  const h=await load();
  const three=status({
    mode:'pool_a',strategy:'round_robin',primary:'A',
    accounts:[
      {key:'A',id:'id-a',label:'Account A',status:'ready',unexpected:false,cooldown_until:null},
      {key:'B',id:'id-b',label:'Account B',status:'ready',unexpected:false,cooldown_until:null},
      {key:'C',id:'id-c',label:'Account C',status:'ready',unexpected:false,cooldown_until:null}
    ]
  });
  h.setStatus({data:three,isError:false});
  const tree=h.render('routes');
  const poolC=nodes(tree).find(n=>n.props['data-mode']==='pool_c');
  assert.ok(poolC,'renders dynamic 3rd account pool button');
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return status({...three,mode:'pool_c',primary:'C',revision:'r2'});};
  await poolC.props.onClick();
  assert.equal(h.calls[0][0],'/mode');
  assert.deepEqual({...h.calls[0][1].body},{strategy:'round_robin',primary:'C',revision:'r1'});
});

test('AccountsPage shows runtime hooks warning when hooks are inactive or mismatched',async()=>{
  const h=await load();
  h.setStatus({data:status({plugin_version:'4.2.0',runtime_hooks:{installed:false,version_mismatch:false,stale:false}}),isError:false});
  const tree1=h.render('routes');
  const warn1=nodes(tree1).find(n=>n.props['data-hooks-warning']==='true');
  assert.ok(warn1);
  assert.match(text(warn1),/runtime hooks are not active/i);
  h.setStatus({data:status({plugin_version:'4.2.0',runtime_hooks:{installed:true,plugin_version:'4.1.0',version_mismatch:true,stale:false}}),isError:false});
  const tree2=h.render('routes');
  const warn2=nodes(tree2).find(n=>n.props['data-hooks-warning']==='true');
  assert.ok(warn2);
  assert.match(text(warn2),/version mismatch/i);
});

test('ComposerAccountControl disables read-only providers with capabilities.pin === false',async()=>{
  const h=await load();
  h.setAccounts({data:{
    api_version:4,profile:'default',pool_ratio:[70,30],
    providers:[{
      provider:'custom-readonly',label:'Read Only',mode:'a_first',
      capabilities:{pin:false,pool:false},
      accounts:[{key:'A',label:'RO Account',status:'ok'}]
    }],
    bindings:{},runtime:{}
  },isError:false,isFetching:false});
  const dd=nodes(h.render('composer.actions')).find(n=>n.props['data-dropdown-root']);
  dd.props.onOpenChange(true);
  const openTree=h.render('composer.actions');
  const roOpt=nodes(openTree).find(n=>n.props['data-chat-account-option']==='custom-readonly::A');
  assert.ok(roOpt);
  assert.equal(roOpt.props.disabled,true);
  assert.match(text(roOpt),/read-only/);
  await roOpt.props.onSelect();
  assert.equal(h.calls.length,0);
});

test('v5 helpers format pool ratios, USD, compact tokens, and 0..100 cache hit rates accurately',async()=>{
  const h=await load();
  assert.deepEqual([...h.api.normalizePoolRatio('60/40')],[60,40]);
  assert.deepEqual([...h.api.normalizePoolRatio([50,50])],[50,50]);
  assert.deepEqual([...h.api.normalizePoolRatio(null)],[70,30]);
  assert.equal(h.api.formatRatio([80,20]),'80/20');
  assert.equal(h.api.formatUsd(1234.567),'$1,234.57');
  assert.equal(h.api.formatUsd(0.0042),'$0.0042');
  assert.equal(h.api.formatCompactTokens(7_110_000_000),'7.11B');
  assert.equal(h.api.formatCompactTokens(603_170_000),'603.17M');
  assert.equal(h.api.formatCacheHitRate(96.23),'96.2%');
  assert.equal(h.api.formatCacheHitRate(null),'—');
});

test('PoolRatioControl displays dynamic 60/40 ratio and posts POST /pool/ratio on preset click',async()=>{
  const h=await load();
  h.setStatus({data:status({plugin_version:'5.0.0',mode:'pool_ab',pool_ratio:[60,40]}),isError:false});
  const tree=h.render('routes');
  assert.match(text(tree),/60\/40/);
  const chip=h.render('statusBar.right');
  assert.match(text(chip),/60\/40/);
  const btn50=nodes(tree).find(n=>n.props['data-provider']==='openai-codex'&&n.props['data-pool-ratio-preset']==='50/50');
  assert.ok(btn50,'renders 50/50 preset button for Codex');
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return {pool_ratio:[50,50],pool_config:{ratios:{'openai-codex':[50,50]}}};};
  await btn50.props.onClick();
  assert.equal(h.calls[0][0],'/pool/ratio');
  assert.equal(h.calls[0][1].method,'POST');
  assert.deepEqual({...h.calls[0][1].body},{provider:'openai-codex',primary_pct:50,secondary_pct:50});
});

test('Cost & Tokens (90d) tab renders KPIs, sources, models, unpriced badge, and saves *_per_m pricing config',async()=>{
  const h=await load();
  h.setAnalyticsSummary({data:{
    window:'30d',time_zone:'Africa/Cairo',retention_days:92,
    totals:{cost_usd:142.5,total_tokens:520_000_000,input_tokens:40_000_000,cached_input_tokens:450_000_000,cache_creation_tokens:20_000_000,output_tokens:10_000_000,cache_hit_rate:91.84,turns:412,usage_status:'partial'},
    buckets:[{key:'2026-12-08',label:'Dec 8',cost_usd:80.5,total_tokens:300_000_000,input_tokens:20_000_000,cached_input_tokens:270_000_000,turns:210},{key:'2026-12-09',label:'Dec 9',cost_usd:62.0,total_tokens:220_000_000,input_tokens:20_000_000,cached_input_tokens:180_000_000,turns:202}],
    by_source:[{id:'hermes',label:'Hermes Agent',installed:true,enabled:true,files_scanned:3,cost_usd:100.0,total_tokens:400_000_000,turns:300,cache_hit_rate:92.5},{id:'codex',label:'Codex CLI',installed:true,enabled:true,files_scanned:12,cost_usd:42.5,total_tokens:120_000_000,turns:112,cache_hit_rate:89.1}],
    by_model:[{model:'gpt-5.4',sources:['hermes','codex'],turns:400,input_tokens:39_000_000,cached_input_tokens:450_000_000,output_tokens:9_000_000,cache_hit_rate:92.0,cost_usd:142.5,pricing_source:'default'},{model:'custom-x',sources:['hermes'],turns:12,input_tokens:1_000_000,cached_input_tokens:0,output_tokens:1_000_000,cache_hit_rate:0,cost_usd:0,pricing_source:'unpriced'}],
    unpriced_models:['custom-x']
  },isError:false,isLoading:false,isFetching:false});
  h.setAnalyticsConfig({data:{
    config:{retention_days:92,enabled_sources:{hermes:true,codex:true},model_aliases:{},custom_pricing:{},model_filter:{mode:'all',models:[]}},
    sources:{hermes:{label:'Hermes Agent'},codex:{label:'Codex CLI'}},
    retention_presets:[30,60,90,92,180,365,'unlimited']
  },isError:false,isLoading:false,isFetching:false});

  const tree1=h.render('routes');
  const analyticsTab=nodes(tree1).find(n=>n.props['data-view-tab']==='analytics');
  assert.ok(analyticsTab,'renders Cost & Tokens (90d) tab');
  analyticsTab.props.onClick();

  const tree2=h.render('routes');
  const costKpi=nodes(tree2).find(n=>n.props['data-analytics-total-cost']==='true');
  const hitKpi=nodes(tree2).find(n=>n.props['data-analytics-cache-hit']==='true');
  assert.equal(text(costKpi).includes('$142.50'),true);
  assert.equal(text(hitKpi).includes('91.8%'),true);
  assert.ok(nodes(tree2).find(n=>n.props['data-source-card']==='hermes'));
  assert.match(text(tree2),/Unpriced/);
  assert.match(text(tree2),/custom-x/);

  const settingsBtn=nodes(tree2).find(n=>n.props['data-analytics-settings-toggle']==='true');
  settingsBtn.props.onClick();
  const tree3=h.render('routes');
  const saveBtn=nodes(tree3).find(n=>n.props['data-save-analytics-basic']==='true');
  assert.ok(saveBtn,'renders analytics settings save button');
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return {config:{retention_days:92,model_filter:{mode:'all',models:[]}}};};
  saveBtn.props.onClick();
  await flush();
  assert.equal(h.calls[0][0],'/analytics/config');
  assert.equal(h.calls[0][1].method,'POST');
  assert.equal(h.calls[0][1].body.retention_days,92);
});

test('backendMissing 404 banner offers Retry connection that clears latch and re-enables queries',async()=>{
  const h=await load();
  h.setStatus({data:undefined,isError:true,error:Object.assign(new Error('HTTP 404: Plugin not found'),{status:404})});
  h.ctx.rest=async()=>{throw Object.assign(new Error('HTTP 404: Plugin not found'),{status:404});};
  const tree1=h.render('routes');
  const statusQ=h.queries.find(q=>q.queryKey.at(-1)==='status');
  assert.ok(statusQ,'status query registered');
  await assert.rejects(()=>statusQ.queryFn(),/404/);
  const tree2=h.render('routes');
  assert.ok(nodes(tree2).find(n=>n.props['data-backend-missing']==='true'),'renders backend missing banner');
  const retryBtn=nodes(tree2).find(n=>n.props['data-retry-backend']==='true');
  assert.ok(retryBtn,'renders Retry connection button');
  h.setStatus({data:status({plugin_version:'5.0.0'}),isError:false});
  retryBtn.props.onClick();
  assert.equal(h.invalidations.length,1,'invalidates scope queries on retry');
  const tree3=h.render('routes');
  assert.equal(nodes(tree3).find(n=>n.props['data-backend-missing']==='true'),undefined,'clears missing banner after retry');
});

test('AnalyticsSettings include_other_profiles checkbox defaults off and posts explicit booleans',async()=>{
  const h=await load();
  h.setAnalyticsSummary({data:{
    window:'30d',time_zone:'UTC',retention_days:92,
    totals:{cost_usd:10,total_tokens:1000,input_tokens:1000,cached_input_tokens:0,cache_creation_tokens:0,output_tokens:0,cache_hit_rate:null,turns:1,usage_status:'complete'},
    buckets:[],by_source:[],by_model:[],unpriced_models:[]
  },isError:false,isLoading:false,isFetching:false});
  h.setAnalyticsConfig({data:{
    config:{retention_days:92,enabled_sources:{hermes:true},include_other_profiles:false,model_aliases:{},custom_pricing:{},model_filter:{mode:'all',models:[]}},
    sources:{hermes:{label:'Hermes Agent',profile_scope:'active_profile',paths_count:1}},
    retention_presets:[30,60,90,92,180,365,'unlimited']
  },isError:false,isLoading:false,isFetching:false});
  const tree1=h.render('routes');
  nodes(tree1).find(n=>n.props['data-view-tab']==='analytics').props.onClick();
  const tree2=h.render('routes');
  nodes(tree2).find(n=>n.props['data-analytics-settings-toggle']==='true').props.onClick();
  const tree3=h.render('routes');
  const cb=nodes(tree3).find(n=>n.props['data-include-other-profiles']==='true');
  assert.ok(cb,'renders include_other_profiles checkbox');
  assert.equal(cb.props.checked,false);
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return {config:{include_other_profiles:true}};};
  cb.props.onChange();
  await flush();
  assert.equal(h.calls[0][0],'/analytics/config');
  assert.equal(h.calls[0][1].method,'POST');
  assert.deepEqual({...h.calls[0][1].body},{include_other_profiles:true});
});

test('Analytics supports YTD and Custom date range picker with validation and retention notice',async()=>{
  const h=await load();
  assert.deepEqual([...h.api.ANALYTICS_WINDOWS],['24h','7d','30d','90d','ytd','custom']);
  assert.equal(h.api.analyticsWindowLabel('ytd'),'YTD');
  assert.equal(h.api.analyticsWindowLabel('custom','2026-01-01','2026-06-30'),'2026-01-01 → 2026-06-30');
  const baseSummary={
    window:'ytd',start_date:'2026-01-01',end_date:'2026-12-13',days_in_range:347,time_zone:'UTC',retention_days:92,retention_clipped:true,
    totals:{cost_usd:250,total_tokens:5_000_000,input_tokens:4_000_000,cached_input_tokens:500_000,cache_creation_tokens:0,output_tokens:500_000,cache_hit_rate:11.1,turns:50,usage_status:'complete'},
    buckets:[{key:'2026-12-13',label:'Dec 13',cost_usd:250,total_tokens:5_000_000,input_tokens:4_000_000,cached_input_tokens:500_000,turns:50}],
    by_source:[],by_model:[],unpriced_models:[]
  };
  h.setAnalyticsSummary({data:baseSummary,isError:false,isLoading:false,isFetching:false});
  const tree1=h.render('routes');
  nodes(tree1).find(n=>n.props['data-view-tab']==='analytics').props.onClick();
  const tree2=h.render('routes');
  const ytdBtn=nodes(tree2).find(n=>n.props['data-analytics-window']==='ytd');
  const customBtn=nodes(tree2).find(n=>n.props['data-analytics-window']==='custom');
  assert.ok(ytdBtn,'renders YTD window button');
  assert.ok(customBtn,'renders Custom window button');
  assert.ok(nodes(tree2).find(n=>n.props['data-retention-clipped']==='true'),'renders retention clipped notice');

  // Select YTD
  ytdBtn.props.onClick();
  h.render('routes');
  const ytdQ=[...h.queries].reverse().find(q=>q.queryKey.includes('analytics-summary')&&q.queryKey.includes('ytd'));
  assert.ok(ytdQ,'registers YTD query');
  assert.equal(ytdQ.enabled,true);

  // Select Custom -> renders date pickers and queries with start_date & end_date
  customBtn.props.onClick();
  const tree3=h.render('routes');
  assert.ok(nodes(tree3).find(n=>n.props['data-analytics-custom-range']==='true'),'renders custom date range bar');
  const startIn=nodes(tree3).find(n=>n.props['data-analytics-start-date']==='true');
  const endIn=nodes(tree3).find(n=>n.props['data-analytics-end-date']==='true');
  assert.ok(startIn&&endIn,'renders start and end date inputs');
  startIn.props.onChange({target:{value:'2026-10-01'}});
  endIn.props.onChange({target:{value:'2026-10-31'}});
  h.render('routes');
  const customQ=[...h.queries].reverse().find(q=>q.queryKey.includes('analytics-summary')&&q.queryKey.includes('custom'));
  assert.ok(customQ&&customQ.enabled,'enables valid custom range query');
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return baseSummary;};
  await customQ.queryFn();
  assert.match(h.calls.at(-1)[0],/window=custom/);
  assert.match(h.calls.at(-1)[0],/start_date=2026-10-01/);
  assert.match(h.calls.at(-1)[0],/end_date=2026-10-31/);

  // Inverted custom dates disable query and render validation alert
  const tree4=h.render('routes');
  nodes(tree4).find(n=>n.props['data-analytics-start-date']==='true').props.onChange({target:{value:'2026-12-10'}});
  nodes(tree4).find(n=>n.props['data-analytics-end-date']==='true').props.onChange({target:{value:'2026-12-01'}});
  const tree5=h.render('routes');
  assert.ok(nodes(tree5).find(n=>n.props['data-analytics-range-error']==='true'),'renders range validation alert');
  const badQ=[...h.queries].reverse().find(q=>q.queryKey.includes('analytics-summary')&&q.queryKey.includes('custom'));
  assert.equal(badQ.enabled,false,'disables query when start_date > end_date');
});

test('Analytics renders Hermes Subscriptions & Provider Plugins cards and filters by provider',async()=>{
  const h=await load();
  const baseSummary={
    window:'30d',start_date:'2026-11-15',end_date:'2026-12-14',days_in_range:30,time_zone:'UTC',retention_days:92,retention_clipped:false,
    totals:{cost_usd:1005.64,total_tokens:1533906530,input_tokens:1000000,cached_input_tokens:500000,cache_creation_tokens:0,output_tokens:33906530,cache_hit_rate:33.3,turns:8210,usage_status:'complete'},
    buckets:[{key:'2026-12-14',label:'Dec 14',cost_usd:1005.64,total_tokens:1533906530,input_tokens:1000000,cached_input_tokens:500000,turns:8210}],
    by_source:[{id:'hermes',label:'Hermes Agent',installed:true,enabled:true,files_scanned:1,cost_usd:1005.64,total_tokens:1533906530,turns:8210}],
    by_provider:[
      {id:'claude-subscription-directsdk-experimental',label:'Claude Code (subscription)',installed:true,cost_usd:769.93,total_tokens:1147223049,cache_hit_rate:88.2,turns:4715,models_count:2},
      {id:'antigravity-subscription-directsdk',label:'Antigravity Subscription DirectSDK',installed:true,cost_usd:235.71,total_tokens:386683481,cache_hit_rate:61.5,turns:3495,models_count:2},
    ],
    by_model:[],unpriced_models:[]
  };
  h.setAnalyticsSummary({data:baseSummary,isError:false,isLoading:false,isFetching:false});
  const tree1=h.render('routes');
  nodes(tree1).find(n=>n.props['data-view-tab']==='analytics').props.onClick();
  const tree2=h.render('routes');
  const claudeCard=nodes(tree2).find(n=>n.props['data-provider-card']==='claude-subscription-directsdk-experimental');
  const agyCard=nodes(tree2).find(n=>n.props['data-provider-card']==='antigravity-subscription-directsdk');
  assert.ok(claudeCard&&agyCard,'renders dynamic provider plugin cards in Analytics');
  claudeCard.props.onClick();
  h.render('routes');
  const provQ=[...h.queries].reverse().find(q=>q.queryKey.includes('analytics-summary')&&q.queryKey.includes('claude-subscription-directsdk-experimental'));
  assert.ok(provQ&&provQ.enabled,'registers provider-filtered analytics query');
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return baseSummary;};
  await provQ.queryFn();
  assert.match(h.calls.at(-1)[0],/provider=claude-subscription-directsdk-experimental/);
});

test('Full: pick an exact profile without first enabling all; revoke sharing independently', async () => {
  const h=await load();
  h.setAnalyticsConfig({data:{active_profile:'default',capabilities:{profile_selection:true},
    config:{include_other_profiles:false,selected_profiles:[],share_usage:true}}});
  h.ctx.rest=async(path,opts)=>{h.calls.push([path,opts]);return {};};
  const el=k=>nodes(h.render('routes')).find(n=>n.props[k]);
  nodes(h.render('routes')).find(n=>n.props['data-view-tab']==='analytics').props.onClick();
  assert.ok(el('data-profile-picker'));
  el('data-profile-picker').props.onClick();
  const item=nodes(h.render('routes')).find(n=>n.props['data-choose-profile']==='work');
  item.props.onChange();
  assert.equal(h.calls.length,0);
  el('data-apply-profiles').props.onClick(); await flush();
  assert.deepEqual(JSON.parse(JSON.stringify(h.calls[0][1].body)),{include_other_profiles:true,selected_profiles:['work']});
  el('data-share-usage').props.onChange(); await flush();
  assert.deepEqual({...h.calls[1][1].body},{share_usage:false});
});

test('Full: focusedSessionOwner overrides local shell for remote VPS and fences stale writes', async () => {
  const h = await load({ routes: [
    { profile: 'default', targetProfile: 'default', connectionId: 'local' },
    { profile: 'default', targetProfile: 'default', connectionId: 'vps' }
  ] });
  h.host.state.connectionId.set('local');
  h.host.state.profile.set('default');
  h.host.state.focusedSessionOwner.set({ connectionId: 'vps', profile: 'default' });
  await flush();
  const tree = h.render('routes');
  assert.match(text(tree), /Connection: vps/);
  const statusQ = [...h.queries].reverse().find(q => q.queryKey.at(-1) === 'status');
  assert.ok(statusQ.queryKey.includes('vps'));
  // Switching focusedSessionOwner away fences a button captured for vps
  const btn = nodes(tree).find(n => n.props['data-mode']);
  h.host.state.focusedSessionOwner.set(null);
  await flush();
  await btn.props.onClick();
  assert.equal(h.calls.length, 0);
});

test('Full: Limits display filter dropdown filters cards by provider or individual account without altering routing', async () => {
  const h = await load();
  h.setAgy({ data: agyStatus(), isError: false });
  let tree = h.render('routes');
  const dd = nodes(tree).find(n => n.props['data-limits-filter-dropdown'] === 'true');
  assert.ok(dd, 'renders limits display filter dropdown');
  dd.props.onClick();
  tree = h.render('routes');
  const optA = nodes(tree).find(n => n.props['data-limits-filter-option'] === 'account::openai-codex::A');
  assert.ok(optA, 'lists individual Codex account A in limits dropdown');
  optA.props.onClick();
  tree = h.render('routes');
  assert.match(text(tree), /public-a/);
  assert.doesNotMatch(text(tree), /public-b/);
  assert.doesNotMatch(text(tree), /Live account: Antigravity/);
  assert.equal(h.calls.length, 0, 'display filter triggers zero routing REST calls');
  // Reset back to All restores all cards
  nodes(tree).find(n => n.props['data-limits-filter-reset'] === 'true').props.onClick();
  tree = h.render('routes');
  assert.match(text(tree), /public-b/);
});

test('Full: Analytics account dropdown passes account+provider+source=hermes, clears on All, and disables across profiles', async () => {
  const h = await load();
  h.setAnalyticsConfig({ data: { active_profile: 'default', capabilities: { profile_selection: true }, config: { include_other_profiles: false, selected_profiles: [], share_usage: true } } });
  h.setAnalyticsAccounts({ data: { active_profile: 'default', accounts: [
    { id: 'opaque-codex-1', label: 'Work Codex', provider: 'openai-codex', provider_label: 'OpenAI Codex' }
  ] }, isError: false });
  const baseSummary = { window: '30d', time_zone: 'UTC', retention_days: 92, totals: { cost_usd: 42, total_tokens: 1000, input_tokens: 500, cached_input_tokens: 0, output_tokens: 500, turns: 5 }, buckets: [], by_source: [], by_provider: [{ id: 'openai-codex', label: 'OpenAI Codex', cost_usd: 42, total_tokens: 1000, turns: 5 }], by_model: [], unpriced_models: [] };
  h.setAnalyticsSummary({ data: baseSummary, isError: false, isLoading: false, isFetching: false });

  nodes(h.render('routes')).find(n => n.props['data-view-tab'] === 'analytics').props.onClick();
  let tree = h.render('routes');
  nodes(tree).find(n => n.props['data-analytics-account-dropdown'] === 'true').props.onClick();
  tree = h.render('routes');
  const accOpt = nodes(tree).find(n => n.props['data-analytics-account-option'] === 'openai-codex::opaque-codex-1');
  assert.ok(accOpt, 'lists individual account option');
  accOpt.props.onClick();
  h.render('routes');
  const accQ = [...h.queries].reverse().find(q => q.queryKey.includes('analytics-summary'));
  h.ctx.rest = async (path, opts) => { h.calls.push([path, opts]); return baseSummary; };
  await accQ.queryFn();
  const reqUrl = h.calls.at(-1)[0];
  assert.match(reqUrl, /account=opaque-codex-1/);
  assert.match(reqUrl, /provider=openai-codex/);
  assert.match(reqUrl, /source=hermes/);

  // Selecting All clears account, provider, and source
  nodes(h.render('routes')).find(n => n.props['data-analytics-account-dropdown'] === 'true').props.onClick();
  nodes(h.render('routes')).find(n => n.props['data-analytics-account-option'] === 'all').props.onClick();
  h.render('routes');
  const allQ = [...h.queries].reverse().find(q => q.queryKey.includes('analytics-summary'));
  await allQ.queryFn();
  const allUrl = h.calls.at(-1)[0];
  assert.doesNotMatch(allUrl, /account=|provider=|source=/);

  // Switching to cross-profile disables individual account selection while keeping provider filter
  h.setAnalyticsConfig({ data: { active_profile: 'default', capabilities: { profile_selection: true }, config: { include_other_profiles: true, selected_profiles: ['work'], share_usage: true } } });
  nodes(h.render('routes')).find(n => n.props['data-analytics-account-dropdown'] === 'true').props.onClick();
  tree = h.render('routes');
  assert.ok(nodes(tree).find(n => n.props['data-account-filter-disabled-note'] === 'true'));
  assert.equal(nodes(tree).find(n => n.props['data-analytics-account-option'] === 'openai-codex::opaque-codex-1'), undefined);
  assert.ok(nodes(tree).find(n => n.props['data-analytics-account-option'] === 'provider::openai-codex'), 'provider-only filter stays available');
});

test('Full: only account_attribution===observed shows account costs; older gateway/unavailable blocks provider leakage', async () => {
  const h = await load();
  h.setAnalyticsConfig({ data: { active_profile: 'default', config: { include_other_profiles: false } } });
  h.setAnalyticsAccounts({ data: { active_profile: 'default', accounts: [{ id: 'acc-1', label: 'Primary A', provider: 'openai-codex', provider_label: 'OpenAI Codex' }] } });
  // 1) Older gateway omits account_attribution completely -> must NOT display provider totals
  h.setAnalyticsSummary({ data: { window: '30d', time_zone: 'UTC', totals: { cost_usd: 999, total_tokens: 999999 }, buckets: [] } });
  nodes(h.render('routes')).find(n => n.props['data-view-tab'] === 'analytics').props.onClick();
  nodes(h.render('routes')).find(n => n.props['data-analytics-account-dropdown'] === 'true').props.onClick();
  nodes(h.render('routes')).find(n => n.props['data-analytics-account-option'] === 'openai-codex::acc-1').props.onClick();
  let tree = h.render('routes');
  assert.ok(nodes(tree).find(n => n.props['data-account-attribution-unavailable'] === 'true'));
  assert.doesNotMatch(text(tree), /\$999\.00/, 'older gateway without account_attribution must not leak provider totals');
  assert.equal(nodes(tree).find(n => n.props['data-analytics-export'] === 'csv').props.disabled, true);
  // 2) Explicit account_attribution === 'unavailable' also blocks
  h.setAnalyticsSummary({ data: { window: '30d', time_zone: 'UTC', account_attribution: 'unavailable', totals: { cost_usd: 888, total_tokens: 888888 }, buckets: [] } });
  tree = h.render('routes');
  assert.ok(nodes(tree).find(n => n.props['data-account-attribution-unavailable'] === 'true'));
  assert.doesNotMatch(text(tree), /\$888\.00/);
  assert.ok(nodes(tree).find(n => n.props['data-fallback-provider-view'] === 'true'));
  // 3) Explicit account_attribution === 'observed' displays account costs & enables export
  h.setAnalyticsSummary({ data: { window: '30d', time_zone: 'UTC', account_attribution: 'observed', totals: { cost_usd: 42.5, total_tokens: 12000 }, buckets: [] } });
  tree = h.render('routes');
  assert.equal(nodes(tree).find(n => n.props['data-account-attribution-unavailable'] === 'true'), undefined);
  assert.match(text(tree), /\$42\.50/);
  assert.equal(nodes(tree).find(n => n.props['data-analytics-export'] === 'csv').props.disabled, false);
});

test('Full: Analytics renders insights, saves budget_usd, and supports GET fallback export with explicit ctx.os.writeClipboard only', async () => {
  const clipboard = [];
  const h = await load({ os: { writeClipboard: text => clipboard.push(text) } });
  assert.equal(h.api.default.version, '5.2.0');
  h.setAnalyticsConfig({ data: { active_profile: 'default', config: { retention_days: 92, budget_usd: 100, enabled_sources: {}, model_aliases: {}, custom_pricing: {}, model_filter: { mode: 'all', models: [] } }, sources: {}, retention_presets: [30, 92] } });
  h.setAnalyticsSummary({ data: {
    window: '30d', time_zone: 'UTC', retention_days: 92,
    totals: { cost_usd: 150, total_tokens: 2_000_000, input_tokens: 1_000_000, cached_input_tokens: 500_000, output_tokens: 500_000, cache_hit_rate: 33.3, turns: 25 },
    buckets: [], by_source: [], by_provider: [], by_model: [], unpriced_models: [],
    insights: {
      previous: { start_date: '2026-10-16', end_date: '2026-11-14', total_tokens: 1_000_000, cost_usd: 100, retention_clipped: true },
      forecast_30d_usd: 185.5,
      budget_usd: 100,
      budget_alert: 'exceeded',
      by_profile: [{ profile: 'default', total_tokens: 1_500_000, cost_usd: 120 }, { profile: 'work', total_tokens: 500_000, cost_usd: 30 }]
    }
  } });
  nodes(h.render('routes')).find(n => n.props['data-view-tab'] === 'analytics').props.onClick();
  let tree = h.render('routes');
  assert.ok(nodes(tree).find(n => n.props['data-budget-alert'] === 'exceeded'));
  assert.match(text(nodes(tree).find(n => n.props['data-insights-previous'] === 'true')), /retention clipped/);
  assert.match(text(nodes(tree).find(n => n.props['data-insights-forecast'] === 'true')), /\$185\.50/);
  assert.match(text(nodes(tree).find(n => n.props['data-insights-by-profile'] === 'true')), /Hermes only/);
  assert.match(text(nodes(tree).find(n => n.props['data-insights-by-profile'] === 'true')), /work/);

  // Save budget_usd via POST /analytics/config
  nodes(tree).find(n => n.props['data-analytics-settings-toggle'] === 'true').props.onClick();
  tree = h.render('routes');
  nodes(tree).find(n => n.props['data-budget-input'] === 'true').props.onChange({ target: { value: '250' } });
  tree = h.render('routes');
  h.ctx.rest = async (path, opts) => { h.calls.push([path, opts]); return { config: { budget_usd: 250 } }; };
  nodes(tree).find(n => n.props['data-save-budget'] === 'true').props.onClick();
  await flush();
  assert.equal(h.calls[0][0], '/analytics/config');
  assert.deepEqual({ ...h.calls[0][1].body }, { budget_usd: 250 });

  // Export CSV without captureGatewayFileDownload uses GET and never auto-copies
  h.ctx.rest = async (path, opts) => {
    h.calls.push([path, opts]);
    return { filename: 'usage-30d.csv', mime: 'text/csv', base64: 'bW9kZWwsY29zdApncHQtNSwxNTA=' };
  };
  await nodes(h.render('routes')).find(n => n.props['data-analytics-export'] === 'csv').props.onClick();
  assert.equal(h.calls.at(-1)[1].method, 'GET');
  assert.match(h.calls.at(-1)[0], /^\/analytics\/export\?.*format=csv/);
  assert.equal(clipboard.length, 0, 'never auto-copies export');
  tree = h.render('routes');
  const preview = nodes(tree).find(n => n.props['data-export-preview'] === 'csv');
  assert.ok(preview, 'renders pure-JS decoded CSV preview');
  assert.equal(preview.props.value, 'model,cost\ngpt-5,150');
  // Explicit click calls ctx.os.writeClipboard
  nodes(tree).find(n => n.props['data-export-copy'] === 'true').props.onClick();
  assert.deepEqual(clipboard, ['model,cost\ngpt-5,150']);
  // Changing filter hides stale export preview
  nodes(tree).find(n => n.props['data-analytics-window'] === '7d').props.onClick();
  tree = h.render('routes');
  assert.equal(nodes(tree).find(n => n.props['data-export-ready'] === 'true'), undefined);
});

test('Full: captureGatewayFileDownload captures before REST, posts empty body, invokes action without claiming saved or showing path, and drops stale filter exports', async () => {
  const events = [];
  const captureGatewayFileDownload = () => {
    events.push('captured');
    return async (storedPath, filename) => { events.push(['download', storedPath, filename]); };
  };
  const h = await load({ captureGatewayFileDownload });
  h.setAnalyticsSummary({ data: { window: '30d', time_zone: 'UTC', totals: { cost_usd: 10, total_tokens: 100 }, buckets: [] } });
  nodes(h.render('routes')).find(n => n.props['data-view-tab'] === 'analytics').props.onClick();
  h.ctx.rest = async (path, opts) => {
    events.push(['rest', opts.method, path, opts.body]);
    return { stored_path: '/var/private/exports/secret.xlsx', filename: 'usage-30d.xlsx' };
  };
  await nodes(h.render('routes')).find(n => n.props['data-analytics-export'] === 'xlsx').props.onClick();
  assert.equal(events[0], 'captured', 'captures download handle synchronously before REST');
  assert.equal(events[1][0], 'rest');
  assert.equal(events[1][1], 'POST');
  assert.match(events[1][2], /^\/analytics\/export\?.*format=xlsx/);
  assert.deepEqual({ ...events[1][3] }, {});
  assert.deepEqual(events[2], ['download', '/var/private/exports/secret.xlsx', 'usage-30d.xlsx']);
  const pageText = text(h.render('routes'));
  assert.doesNotMatch(pageText, /\/var\/private\/exports|secret\.xlsx/, 'never retains or displays stored_path');
  assert.doesNotMatch(pageText, /Exported usage-30d\.xlsx/, 'never claims saved (host handles toast/dialog)');

  // Changing filter while export is in-flight cancels stale download callback
  events.length = 0;
  let release;
  h.ctx.rest = (path, opts) => { events.push(['rest', opts.method]); return new Promise(r => { release = r; }); };
  const inFlight = nodes(h.render('routes')).find(n => n.props['data-analytics-export'] === 'csv').props.onClick();
  await flush();
  nodes(h.render('routes')).find(n => n.props['data-analytics-window'] === '7d').props.onClick();
  h.render('routes');
  release({ stored_path: '/tmp/stale.csv', filename: 'stale.csv' });
  await inFlight;
  assert.equal(events.filter(e => Array.isArray(e) && e[0] === 'download').length, 0, 'stale export after filter change is discarded');
});

test('Full: limits Meter shows linear pace estimate only when window.estimated_limit_at is before resets_at', async () => {
  const h = await load();
  const soon = new Date(now + 90 * 60e3).toISOString();
  const reset = new Date(now + 180 * 60e3).toISOString();
  const afterReset = new Date(now + 240 * 60e3).toISOString();
  h.setUsage({ data: { fetched_at: new Date(now).toISOString(), accounts: [
    { key: 'A', label: 'A', available: true, fetched_at: new Date(now).toISOString(), windows: [
      { label: '5h', used_percent: 60, resets_at: reset, estimated_limit_at: soon },
      { label: 'Weekly', used_percent: 20, resets_at: reset, estimated_limit_at: afterReset }
    ] }
  ] } });
  const tree = h.render('routes');
  const paceNodes = nodes(tree).filter(n => n.props['data-estimated-limit-at']);
  assert.equal(paceNodes.length, 1, 'shows pace estimate only when before reset');
  assert.equal(paceNodes[0].props['data-estimated-limit-at'], soon);
  assert.match(text(paceNodes[0]), /Linear pace est\.: limit in 1h 30m/);
});

test('Full: per-chat Codex chooser works for both Codex A and B on fresh and existing chats and disables without session ID', async () => {
  const h = await load();
  const catalog = {
    api_version: 4, profile: 'default', pool_ratio: [70, 30],
    providers: [{
      provider: 'openai-codex', label: 'OpenAI Codex', mode: 'pool_ab',
      accounts: [{ key: 'A', label: 'Codex Primary', status: 'ok' }, { key: 'B', label: 'Codex Secondary', status: 'ok' }]
    }],
    bindings: {}, runtime: {}
  };
  h.setAccounts({ data: catalog, isError: false, isFetching: false });
  // Fresh chat: focusedSessionId set, focusedStoredSessionId null
  h.host.state.focusedSessionId.set('rt-fresh-1');
  h.host.state.focusedStoredSessionId.set(null);
  let composer = h.render('composer.actions');
  assert.equal(nodes(composer).find(n => n.props['data-chat-account-select']).props.disabled, false);
  nodes(composer).find(n => n.props['data-dropdown-root']).props.onOpenChange(true);
  composer = h.render('composer.actions');
  const optA = nodes(composer).find(n => n.props['data-chat-account-option'] === 'openai-codex::A');
  const optB = nodes(composer).find(n => n.props['data-chat-account-option'] === 'openai-codex::B');
  assert.ok(optA && optB, 'lists both Codex accounts on fresh chat');
  h.ctx.rest = async (path, opts) => { h.calls.push([path, opts]); return { ok: true }; };
  await optA.props.onSelect();
  assert.deepEqual(JSON.parse(JSON.stringify(h.calls[0][1].body)), {
    session_id: 'rt-fresh-1', stored_session_id: null, provider: 'openai-codex', account: 'A'
  });
  await optB.props.onSelect();
  assert.deepEqual(JSON.parse(JSON.stringify(h.calls[1][1].body)), {
    session_id: 'rt-fresh-1', stored_session_id: null, provider: 'openai-codex', account: 'B'
  });
  // No session ID disables trigger
  h.host.state.focusedSessionId.set(null);
  h.host.state.focusedStoredSessionId.set(null);
  composer = h.render('composer.actions');
  assert.equal(nodes(composer).find(n => n.props['data-chat-account-select']).props.disabled, true);
});

test('Full: shipped desktop/plugin.js uses no browser-only or Node-only globals or guessed download APIs', async () => {
  const source = await readFile(new URL('../desktop/plugin.js', import.meta.url), 'utf8');
  assert.doesNotMatch(source, /\b(document|navigator|Blob|Buffer|process|atob|btoa|globalThis|URL\.createObjectURL)\b|\bwindow\.(location|open|document|localStorage|sessionStorage|fetch|addEventListener)\b|\bfetch\s*\(/);
  assert.doesNotMatch(source, /host\.downloadFile|host\.saveFile|ctx\.download|copyText/);
});
