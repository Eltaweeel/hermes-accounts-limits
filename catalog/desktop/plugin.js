import * as SDK from '@hermes/plugin-sdk';
import {
  host, useValue, useQuery, useMutation, useQueryClient,
  ROUTES_AREA, SIDEBAR_NAV_AREA, STATUSBAR_AREAS, PALETTE_AREA,
} from '@hermes/plugin-sdk';
import { useEffect, useState } from 'react';
import { jsx, jsxs } from 'react/jsx-runtime';

const WINDOWS = ['24h', '7d', '30d', '90d', 'ytd', 'custom'];
const RATIO_PRESETS = [[50, 50], [60, 40], [70, 30], [80, 20], [90, 10]];
const STRATEGY_LABELS = {
  fill_first: 'Fill first',
  round_robin: 'Round robin',
  least_used: 'Least used',
  random: 'Random',
};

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

function useScope() {
  const conn = useValue(host.state.connectionId);
  const prof = useValue(host.state.profile);
  const owner = useValue(host.state.focusedSessionOwner ?? host.state.profile);
  return makeScope(owner, conn, prof);
}

function makeScope(owner, conn, prof) {
  const hasOwner = Boolean(owner && typeof owner === 'object');
  const connection = (hasOwner && owner.connectionId) || conn || 'current';
  const profile = (hasOwner && owner.profile) || prof || 'default';
  return { key: JSON.stringify([connection, profile]), connection, profile };
}

function currentScope() {
  return makeScope(host.state.focusedSessionOwner?.get?.(), host.state.connectionId.get(), host.state.profile.get()).key;
}

async function scopedRest(ctx, scope, path, options) {
  if (scope.key !== currentScope()) throw new Error('Connection changed');
  const result = await ctx.rest(path, options);
  if (scope.key !== currentScope()) throw new Error('Connection changed');
  return result;
}

function fmtUsd(v) {
  const n = Number(v);
  if (!Number.isFinite(n) || n < 0) return '$0.00';
  if (n === 0) return '$0.00';
  if (n < 0.01) return `$${n.toFixed(4)}`;
  if (n < 1000) return `$${n.toFixed(2)}`;
  return `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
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
  if (v == null || v === '') return '—';
  const n = Number(v);
  if (!Number.isFinite(n) || n < 0) return '—';
  return `${n.toFixed(1)}%`;
}

function fmtLocalTime(iso) {
  const time = typeof iso === 'string' ? Date.parse(iso) : NaN;
  if (!Number.isFinite(time)) return 'Unknown';
  try {
    return new Intl.DateTimeFormat(undefined, { weekday: 'short', day: '2-digit', month: 'short',
      hour: '2-digit', minute: '2-digit', hour12: false, timeZoneName: 'short' }).format(new Date(time));
  } catch { return iso; }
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

function fmtEstimatedLimit(estimatedAt, resetsAt, now = Date.now()) {
  const est = typeof estimatedAt === 'string' ? Date.parse(estimatedAt) : NaN;
  if (!Number.isFinite(est)) return '';
  const reset = typeof resetsAt === 'string' ? Date.parse(resetsAt) : NaN;
  if (Number.isFinite(reset) && est >= reset) return '';
  const ms = est - now;
  if (ms <= 0) return `Linear pace est.: limit imminent (${fmtLocalTime(estimatedAt)})`;
  const mins = Math.max(0, Math.round(ms / 60000));
  const hrs = Math.floor(mins / 60);
  const remM = mins % 60;
  const dur = hrs >= 24 ? `${Math.floor(hrs / 24)}d ${hrs % 24}h` : (hrs > 0 ? `${hrs}h ${remM}m` : `${remM}m`);
  return `Linear pace est.: limit in ${dur} · ${fmtLocalTime(estimatedAt)}`;
}

function pctTone(left) {
  return left > 40 ? 'al-green' : left > 15 ? 'al-yellow' : 'al-red';
}

function shortTag(provider) {
  if (provider === 'openai-codex') return 'CX';
  if (provider === 'antigravity-subscription-directsdk') return 'AG';
  if (provider === 'claude-subscription-directsdk-experimental') return 'CL';
  return String(provider || 'P').replace(/[^A-Za-z0-9]/g, '').slice(0, 2).toUpperCase() || 'P';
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

function buildAnalyticsQuery({ window = '30d', startDate = '', endDate = '', source = '', provider = '', account = '', tz = 'UTC', format = '' } = {}) {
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
  if (format) parts.push(`format=${encodeURIComponent(format)}`);
  return parts.join('&');
}

function decodeBase64Utf8(b64) {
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

function fmtDelta(curVal, prevVal, fmt) {
  const cur = Number(curVal ?? 0), prev = Number(prevVal ?? 0);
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

function Badge({ tone, children, dot }) {
  return jsxs('span', { className: `al-badge${tone ? ` al-${tone}` : ''}`, children: [dot ? jsx('span', { className: 'al-dot' }) : null, children] });
}

function PoolRatioEditor({ provider, ratio, onSave, pending }) {
  const curP = ratio?.primary_pct ?? 70;
  const curS = ratio?.secondary_pct ?? 30;
  const [customP, setCustomP] = useState(String(curP));
  useEffect(() => { setCustomP(String(curP)); }, [curP]);
  const sched = Array.isArray(ratio?.schedule_preview) ? ratio.schedule_preview : [];
  const parsed = parseInt(customP, 10);
  const customValid = Number.isInteger(parsed) && parsed >= 5 && parsed <= 95;

  return jsxs('div', { className: 'al-ratio-bar', children: [
    jsxs('div', { style: { width: '100%', display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 8 }, children: [
      jsxs('div', { children: [
        jsx('strong', { children: 'Weighted ratio preview (not enforced)' }),
        jsx('span', { className: 'al-faint', style: { marginLeft: 8 }, children: `Primary ${curP}% / Secondary ${curS}%` }),
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('div', { className: 'al-seg', children: RATIO_PRESETS.map(([p, s]) => jsx('button', {
          type: 'button',
          disabled: pending,
          className: `al-btn ${curP === p && curS === s ? 'al-selected' : ''}`,
          onClick: () => onSave({ provider, primary_pct: p, secondary_pct: s }),
          children: `${p}/${s}`,
        }, `${p}/${s}`)) }),
        jsxs('div', { className: 'al-ratio-custom', children: [
          jsx('input', {
            type: 'number', min: 5, max: 95, step: 1, value: customP,
            className: 'al-input al-input-sm',
            'aria-label': `Custom primary percent for ${provider}`,
            onChange: e => setCustomP(e.target.value),
          }),
          jsx('button', {
            type: 'button',
            disabled: pending || !customValid,
            className: 'al-btn al-primary',
            onClick: () => { if (customValid) onSave({ provider, primary_pct: parsed, secondary_pct: 100 - parsed }); },
            children: 'Apply',
          }),
        ] }),
      ] }),
    ] }),
    sched.length > 0 ? jsxs('div', { className: 'al-sched', title: 'Deterministic interleaved slot schedule (1=Primary, 2=Secondary)', children: [
      jsx('span', { className: 'al-faint', style: { marginRight: 6 }, children: 'Schedule:' }),
      ...sched.slice(0, 20).map((slot, i) => jsx('span', {
        className: `al-sched-dot ${slot === 0 ? 'p0' : 'p1'}`,
        children: slot === 0 ? '1' : '2',
      }, i)),
    ] }) : null,
  ] });
}

function LimitsFilterDropdown({ providers, value, onChange }) {
  const [open, setOpen] = useState(false);
  const accountOpts = providers.flatMap(p => (p.accounts ?? []).map((acc, idx) => {
    const key = String(acc.id || acc.key || idx);
    const pLabel = p.display_name || p.provider;
    return { provider: p.provider, accountKey: key, label: `${pLabel} · ${acc.label || acc.id || key}` };
  }));
  const isFiltered = Boolean(value && value.kind !== 'all');
  const currentLabel = !isFiltered
    ? 'View: All accounts & providers'
    : value.kind === 'provider'
      ? `Provider: ${value.label}`
      : `Account: ${value.label}`;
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
            jsx('span', { className: 'al-dd-chev', 'aria-hidden': 'true', children: open ? '▴' : '▾' }),
          ],
        }),
        open ? jsxs('div', { className: 'al-dd-panel', role: 'listbox', 'aria-label': 'Filter visible provider and account cards', 'data-limits-filter-menu': 'true', children: [
          jsxs('button', {
            type: 'button', role: 'option', 'aria-selected': !isFiltered,
            className: `al-dd-item${!isFiltered ? ' al-selected' : ''}`,
            'data-limits-filter-option': 'all',
            onClick: () => { setOpen(false); onChange({ kind: 'all' }); },
            children: [
              jsx('span', { children: 'All accounts & providers' }),
              !isFiltered ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
            ],
          }),
          providers.length ? jsx('div', { className: 'al-dd-sep' }) : null,
          providers.length ? jsx('div', { className: 'al-dd-group', children: 'Providers' }) : null,
          ...providers.map(p => {
            const pLabel = p.display_name || p.provider;
            const sel = value?.kind === 'provider' && value.provider === p.provider;
            return jsxs('button', {
              type: 'button', role: 'option', 'aria-selected': sel,
              className: `al-dd-item${sel ? ' al-selected' : ''}`,
              'data-limits-filter-option': `provider::${p.provider}`,
              onClick: () => { setOpen(false); onChange({ kind: 'provider', provider: p.provider, label: pLabel }); },
              children: [
                jsx('span', { children: pLabel }),
                sel ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
              ],
            }, `lp-${p.provider}`);
          }),
          accountOpts.length ? jsx('div', { className: 'al-dd-sep' }) : null,
          accountOpts.length ? jsx('div', { className: 'al-dd-group', children: 'Individual accounts' }) : null,
          ...accountOpts.map(a => {
            const sel = value?.kind === 'account' && value.provider === a.provider && value.accountKey === a.accountKey;
            return jsxs('button', {
              type: 'button', role: 'option', 'aria-selected': sel,
              className: `al-dd-item${sel ? ' al-selected' : ''}`,
              'data-limits-filter-option': `account::${a.provider}::${a.accountKey}`,
              onClick: () => { setOpen(false); onChange({ kind: 'account', provider: a.provider, accountKey: a.accountKey, label: a.label }); },
              children: [
                jsx('span', { children: a.label }),
                sel ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
              ],
            }, `la-${a.provider}-${a.accountKey}`);
          }),
        ] }) : null,
      ] }),
      isFiltered ? jsx('button', {
        type: 'button', className: 'al-btn al-ghost', 'data-limits-filter-reset': 'true',
        onClick: () => onChange({ kind: 'all' }),
        children: 'Show all',
      }) : null,
    ] }),
    jsx('div', { className: 'al-faint', children: 'Display filter only — provider routing strategies are unaffected.' }),
  ] });
}

function LimitsTab({ ctx, scope }) {
  const qc = useQueryClient();
  const [banner, setBanner] = useState('');
  const [limitsFilter, setLimitsFilter] = useState({ kind: 'all' });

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
    return jsxs('div', { role: 'alert', className: 'al-banner al-warn', style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }, children: [
      jsx('span', { children: status === 404
        ? 'Market API is unavailable on the connected server. Check that the plugin is installed and enabled on that server, or switch to a server with Market installed.'
        : `Could not load Market status from the connected server: ${statusQ.error?.message ?? 'unknown error'}` }),
      jsx('button', { type: 'button', className: 'al-btn', onClick: () => qc.invalidateQueries({ queryKey: ['accounts-limits', 'status', scope.key] }), children: 'Retry' }),
    ] });
  }

  if (!statusQ.data) return jsx('div', { className: 'al-banner al-info', children: 'Loading account inventory…' });
  if (!Array.isArray(statusQ.data.providers)) return jsx('div', { className: 'al-banner al-warn', children: 'Standalone backend detected. Open Cost & Tokens for analytics. To manage accounts here, use the same edition on both ends.' });
  const providers = statusQ.data.providers;
  const usageByProvider = Object.fromEntries((usageQ.data?.providers ?? []).map(u => [u.provider, u]));
  const strategies = statusQ.data?.supported_strategies ?? ['fill_first', 'round_robin', 'least_used', 'random'];
  const visibleProviders = limitsFilter.kind === 'all'
    ? providers
    : providers.filter(p => p.provider === limitsFilter.provider);

  return jsxs('div', { children: [
    banner ? jsx('div', { role: 'status', className: 'al-banner al-info', children: banner }) : null,
    providers.length ? jsxs('div', { className: 'al-summary', 'aria-label': 'Discovered providers', children: providers.slice(0, 4).map(p => {
      const hasPool = p.has_pool !== false && (p.account_count ?? (p.accounts?.length ?? 0)) > 0;
      const val = hasPool ? `${p.account_count} acct${p.account_count === 1 ? '' : 's'} · ${STRATEGY_LABELS[p.strategy] ?? p.strategy ?? 'Active'}` : 'Plugin installed';
      return jsxs('div', { className: 'al-pill', children: [
        jsx('span', { className: 'al-dot' }),
        jsxs('div', { children: [
          jsx('div', { className: 'al-pill-k', children: p.display_name || p.provider }),
          jsx('div', { className: 'al-pill-v', children: val }),
        ] }),
      ] }, p.provider);
    }) }) : null,
    providers.length ? jsx(LimitsFilterDropdown, { providers, value: limitsFilter, onChange: setLimitsFilter }) : null,
    jsxs('div', { className: 'al-section-head', children: [
      jsx('div', { className: 'al-faint', children: `${providers.length} linked provider${providers.length === 1 ? '' : 's'} & subscription plugin${providers.length === 1 ? '' : 's'} discovered on connected server · Market ${statusQ.data?.plugin_version ?? 'version unavailable'} · provider-wide limits (not per-account)` }),
      jsx('button', { type: 'button', className: 'al-btn', onClick: refreshUsage, children: usageQ.isFetching ? 'Refreshing…' : '↻ Refresh limits' }),
    ] }),
    providers.length === 0 ? jsx('div', { className: 'al-banner al-info', children: 'No linked accounts or subscription plugins found in the active profile yet. Add accounts with `hermes auth add` or install a provider plugin to see them here.' }) : null,
    jsx('div', { className: 'al-grid', children: visibleProviders.map(p => {
      const u = usageByProvider[p.provider];
      const hasPool = p.has_pool !== false && (p.account_count ?? (p.accounts?.length ?? 0)) > 0;
      const title = p.display_name && p.display_name !== p.provider ? `${p.display_name}` : p.provider;
      const subText = hasPool
        ? `${p.account_count} account${p.account_count === 1 ? '' : 's'} · strategy: ${STRATEGY_LABELS[p.strategy] ?? p.strategy}`
        : `${p.provider} · installed Hermes provider plugin`;
      const visibleAccounts = limitsFilter.kind === 'account' && limitsFilter.provider === p.provider
        ? (p.accounts ?? []).filter((acc, idx) => String(acc.id || acc.key || idx) === limitsFilter.accountKey)
        : (p.accounts ?? []);
      return jsxs('article', { className: 'al-card al-on', 'data-provider-limits-card': p.provider, children: [
        jsxs('div', { className: 'al-card-head', children: [
          jsx('div', { className: 'al-avatar', children: shortTag(p.provider) }),
          jsxs('div', { className: 'al-grow', children: [
            jsx('div', { className: 'al-title', children: title }),
            jsx('div', { className: 'al-faint', children: subText }),
          ] }),
          jsx('div', { className: 'al-badges', children: jsx(Badge, { tone: 'green', dot: true, children: hasPool ? 'Active' : 'Plugin' }) }),
        ] }),
        hasPool ? jsxs('div', { className: 'al-seg', children: strategies.map(s => jsx('button', {
          type: 'button',
          disabled: stratMut.isPending,
          className: `al-btn ${p.strategy === s ? 'al-selected' : ''}`,
          'aria-pressed': p.strategy === s,
          onClick: () => stratMut.mutate({ provider: p.provider, strategy: s }),
          children: STRATEGY_LABELS[s] ?? s,
        }, s)) }) : null,
        u?.windows?.length && p.account_count > 1 ? jsx('div', { className: 'al-faint', children: 'Provider snapshot · not per-account usage' }) : null,
        u?.windows?.length ? jsxs('div', { className: 'al-meters', children: u.windows.map((w, idx) => {
          const used = Math.max(0, Math.min(100, Number(w.used_percent ?? 0)));
          const left = w.remaining_percent != null ? Math.round(Number(w.remaining_percent)) : Math.round(100 - used);
          const reset = fmtReset(w.resets_at);
          const pace = fmtEstimatedLimit(w.estimated_limit_at, w.resets_at);
          return jsxs('div', { children: [
            jsxs('div', { className: 'al-meter-head', children: [
              jsx('span', { className: 'al-meter-name', children: w.label }),
              jsx('span', { className: 'al-meter-val', children: `${left}% left` }),
            ] }),
            jsx('div', { className: 'al-track', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': left,
              children: jsx('div', { className: `al-fill ${pctTone(left)}`, style: { width: `${left}%` } }) }),
            jsx('div', { className: 'al-meter-sub', children: `${Math.round(used)}% used${reset ? ` · resets in ${reset}` : ''}` }),
            pace ? jsx('div', { className: 'al-meter-sub', 'data-estimated-limit-at': w.estimated_limit_at, children: pace }) : null,
          ] }, idx);
        }) }) : (u?.error ? jsx('div', { className: 'al-banner al-warn', children: `Limits: ${u.error}` }) : null),
        Array.isArray(u?.details) && u.details.length ? jsx('div', { className: 'al-faint', children: u.details.join(' · ') }) : null,
        visibleAccounts.length ? jsxs('div', { children: visibleAccounts.map((acc, idx) => {
          const st = acc.last_status || 'ok';
          const tone = st === 'ok' ? 'green' : st === 'exhausted' ? 'yellow' : 'red';
          return jsxs('div', { className: 'al-acct-row', 'data-limits-account-row': String(acc.id || acc.key || idx), children: [
            jsxs('div', { children: [
              jsx('strong', { children: acc.label || acc.id }),
              jsx('span', { className: 'al-faint', style: { marginLeft: 8 }, children: `Pool position ${idx + 1} · ${acc.auth_type || 'account'} · ${acc.request_count ?? 0} reqs` }),
            ] }),
            jsx(Badge, { tone, children: st }),
          ] }, acc.id || idx);
        }) }) : null,
        hasPool && p.pool_ratio ? jsx(PoolRatioEditor, {
          provider: p.provider,
          ratio: p.pool_ratio,
          pending: ratioMut.isPending,
          onSave: body => ratioMut.mutate(body),
        }) : null,
      ] }, p.provider);
    }) }),
  ] });
}

function ProfileScopeDropdown({ ctx, scope, configData, onSave, pending, onBeforeScopeChange }) {
  const cfg = configData?.config ?? {};
  const includeOtherProfiles = cfg.include_other_profiles === true;
  const saved = includeOtherProfiles ? (cfg.selected_profiles ?? []) : [];
  const active = configData?.active_profile || scope.profile;
  const [open, setOpen] = useState(false);
  const [profileList, setProfileList] = useState(null);
  const [selected, setSelected] = useState([]);
  const [profileError, setProfileError] = useState('');

  const toggleOpen = () => {
    const next = !open;
    setOpen(next);
    if (!next) return;
    setProfileError('');
    setProfileList(null);
    setSelected(saved);
    scopedRest(ctx, scope, '/analytics/profiles').then(data => {
      if (scope.key !== currentScope()) return;
      if (!Array.isArray(data?.profiles) || data.active_profile !== configData.active_profile || !data.profiles.includes(data.active_profile)) {
        setProfileError('Invalid profile list from the connected server.');
        return;
      }
      setProfileList(data);
    }).catch(err => {
      if (scope.key === currentScope()) setProfileError(`Could not list profiles: ${err?.message ?? 'error'}`);
    });
  };

  const apply = (include, profiles) => {
    setOpen(false);
    onBeforeScopeChange?.(include, profiles);
    onSave({ include_other_profiles: include, selected_profiles: profiles });
  };

  const modeText = cfg.selection_unavailable
    ? 'Selection unavailable'
    : !includeOtherProfiles
      ? `Active (${active})`
      : saved.length
        ? `Selected (${saved.join(', ')})`
        : 'All sharing';

  const onKeyDown = e => { if (e?.key === 'Escape') setOpen(false); };

  return jsxs('div', { className: 'al-row', style: { gap: 8 }, children: [
    jsxs('div', { className: 'al-dd', onKeyDown, children: [
      jsxs('button', {
        type: 'button',
        className: `al-dd-trigger${includeOtherProfiles || cfg.selection_unavailable ? ' al-selected' : ''}`,
        disabled: pending,
        'data-profile-picker': 'true',
        'aria-haspopup': 'dialog',
        'aria-expanded': open,
        'aria-label': `Choose profiles: ${modeText}`,
        onClick: toggleOpen,
        children: [
          jsx('span', { className: 'al-dd-label', children: `Profiles: ${modeText}` }),
          jsx('span', { className: 'al-dd-chev', 'aria-hidden': 'true', children: open ? '▴' : '▾' }),
        ],
      }),
      open ? jsxs('div', { className: 'al-dd-panel', role: 'dialog', 'aria-label': 'Select profiles on this connected server', 'data-profile-menu': 'true', children: [
        jsx('div', { className: 'al-dd-group', children: 'Profile scope (Hermes analytics only)' }),
        jsxs('button', {
          type: 'button',
          className: `al-dd-item${!includeOtherProfiles && !cfg.selection_unavailable ? ' al-selected' : ''}`,
          'data-profile-mode': 'active',
          disabled: pending,
          onClick: () => apply(false, []),
          children: [
            jsx('span', { children: `Active profile only (${active})` }),
            !includeOtherProfiles && !cfg.selection_unavailable ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
          ],
        }),
        jsxs('button', {
          type: 'button',
          className: `al-dd-item${includeOtherProfiles && !saved.length && !cfg.selection_unavailable ? ' al-selected' : ''}`,
          'data-profile-mode': 'all',
          disabled: pending,
          onClick: () => apply(true, []),
          children: [
            jsx('span', { children: 'All eligible profiles' }),
            includeOtherProfiles && !saved.length && !cfg.selection_unavailable ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
          ],
        }),
        jsx('div', { className: 'al-dd-sep' }),
        jsx('div', { className: 'al-dd-group', children: 'Exact profile subset' }),
        profileError ? jsx('div', { className: 'al-faint', style: { padding: '4px 6px' }, children: profileError }) : null,
        !profileList && !profileError ? jsx('div', { className: 'al-faint', style: { padding: '4px 6px' }, children: 'Loading eligible profiles…' }) : null,
        ...(profileList?.profiles ?? []).map(name => jsxs('label', { className: 'al-dd-check', children: [
          jsx('input', {
            type: 'checkbox', 'data-choose-profile': name, checked: selected.includes(name), disabled: pending,
            onChange: () => setSelected(cur => cur.includes(name) ? cur.filter(p => p !== name) : [...cur, name]),
          }),
          jsx('span', { children: name === active ? `${name} (active)` : name }),
        ] }, name)),
        jsxs('div', { className: 'al-dd-actions', children: [
          jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setOpen(false), children: 'Cancel' }),
          profileList ? jsx('button', {
            type: 'button', className: 'al-btn al-primary', 'data-apply-profiles': 'true',
            disabled: pending || !selected.length || selected.some(p => !profileList.profiles.includes(p)),
            onClick: () => { if (selected.length) apply(true, selected); },
            children: `Apply (${selected.length})`,
          }) : null,
        ] }),
      ] }) : null,
    ] }),
    jsx('button', {
      type: 'button', className: 'al-btn', 'data-share-usage': 'true', disabled: pending,
      title: 'Share this profile’s usage with other eligible profiles on this connected server',
      onClick: () => onSave({ share_usage: cfg.share_usage === false }),
      children: cfg.share_usage === false ? 'Private (off)' : 'Shared (on)',
    }),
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
        jsx('span', { className: 'al-dd-chev', 'aria-hidden': 'true', children: open ? '▴' : '▾' }),
      ],
    }),
    open ? jsxs('div', { className: 'al-dd-panel', role: 'listbox', 'aria-label': 'Filter analytics by subscription or account', 'data-analytics-account-menu': 'true', children: [
      jsxs('button', {
        type: 'button', role: 'option', 'aria-selected': !hasFilter,
        className: `al-dd-item${!hasFilter ? ' al-selected' : ''}`,
        'data-analytics-account-option': 'all',
        onClick: () => { setOpen(false); onSelectAll(); },
        children: [
          jsx('span', { children: 'All subscriptions & sources' }),
          !hasFilter ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
        ],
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
            selected ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
          ],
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
                jsx('span', { children: `${acc.provider_label || acc.provider} · ${acc.label || acc.id}` }),
                selected ? jsx('span', { 'aria-hidden': 'true', children: '✓' }) : null,
              ],
            }, val);
          })
          : jsx('div', { className: 'al-faint', style: { padding: '4px 8px' }, children: 'No individual accounts reported for this profile.' }),
    ] }) : null,
  ] });
}

function AnalyticsSettings({ configData, onSave, pending }) {
  const cfg = configData?.config ?? {};
  const allSources = configData?.all_sources ?? [];
  const [retention, setRetention] = useState(cfg.retention_days === 'unlimited' ? '0' : String(cfg.retention_days ?? 92));
  const [filterMode, setFilterMode] = useState(cfg.model_filter?.mode ?? 'all');
  const [filterList, setFilterList] = useState((cfg.model_filter?.models ?? []).join(', '));
  const [budgetDraft, setBudgetDraft] = useState(String(cfg.budget_usd ?? 0));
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
  const aliases = cfg.model_aliases ?? {};
  const pricing = cfg.custom_pricing ?? {};
  const parsedBudget = Number(budgetDraft);
  const budgetValid = budgetDraft.trim() !== '' && Number.isFinite(parsedBudget) && parsedBudget >= 0;

  return jsxs('div', { className: 'al-settings-grid', 'data-analytics-settings': 'true', children: [
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'Sources, Scope & Retention' }),
      !canSelect ? jsxs('div', { className: 'al-row', children: [
        jsx('span', { className: 'al-faint', children: 'Hermes profile scope:' }),
        jsx('button', {
          type: 'button', disabled: pending, className: `al-btn ${includeOtherProfiles ? 'al-selected' : ''}`,
          onClick: () => onSave({ include_other_profiles: !includeOtherProfiles }),
          children: includeOtherProfiles ? 'All eligible profiles (on)' : 'Active profile only (default)',
        }),
      ] }) : jsx('div', { className: 'al-faint', children: 'Consumption analytics on the connected server only. CLI usage logs may still be machine-wide; profile sharing does not change their collection or access.' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('span', { className: 'al-faint', children: 'Retention (days, 0 = unlimited):' }),
        jsx('input', { type: 'number', min: 0, max: 3650, className: 'al-input', style: { width: 84 }, value: retention, onChange: e => setRetention(e.target.value) }),
        jsx('button', { type: 'button', className: 'al-btn al-primary', disabled: pending, onClick: () => {
          const n = parseInt(retention, 10);
          onSave({ retention_days: !Number.isFinite(n) || n <= 0 ? 'unlimited' : n });
        }, children: 'Save retention' }),
      ] }),
      allSources.length ? jsxs('div', { children: [
        jsx('div', { className: 'al-faint', style: { marginBottom: 6 }, children: 'Enabled local sources:' }),
        jsxs('div', { className: 'al-row', children: allSources.map(src => {
          const isOn = enabled[src] !== false;
          return jsx('button', {
            type: 'button',
            disabled: pending,
            className: `al-btn ${isOn ? 'al-selected' : ''}`,
            onClick: () => onSave({ enabled_sources: { ...enabled, [src]: !isOn } }),
            children: src,
          }, src);
        }) }),
      ] }) : null,
      jsxs('div', { className: 'al-row', children: [
        jsx('span', { className: 'al-faint', children: 'Model filter:' }),
        jsx('select', { className: 'al-select', value: filterMode, onChange: e => setFilterMode(e.target.value), children: [
          jsx('option', { value: 'all', children: 'All models' }),
          jsx('option', { value: 'include', children: 'Include only' }),
          jsx('option', { value: 'exclude', children: 'Exclude' }),
        ] }),
        jsx('input', { className: 'al-input', style: { flex: 1, minWidth: 140 }, placeholder: 'gpt-5, claude-opus...', value: filterList, onChange: e => setFilterList(e.target.value) }),
        jsx('button', { type: 'button', className: 'al-btn al-primary', disabled: pending, onClick: () => onSave({
          model_filter_mode: filterMode,
          model_filter_list: filterList.split(',').map(s => s.trim()).filter(Boolean),
        }), children: 'Save filter' }),
      ] }),
    ] }),
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'In-App Budget Threshold (USD)' }),
      jsx('div', { className: 'al-faint', children: 'Alert threshold for the currently displayed report window. Set 0 to disable alerts.' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('span', { className: 'al-faint', children: 'USD:' }),
        jsx('input', {
          type: 'number', min: 0, step: 1, className: 'al-input', style: { width: 110 },
          'aria-label': 'Report budget threshold in USD (0 turns alerts off)',
          'data-budget-input': 'true', value: budgetDraft, disabled: pending,
          onChange: e => setBudgetDraft(e?.target?.value ?? ''),
        }),
        jsx('button', {
          type: 'button', className: 'al-btn al-primary', 'data-save-budget': 'true',
          disabled: pending || !budgetValid,
          onClick: () => { if (budgetValid) onSave({ budget_usd: parsedBudget }); },
          children: 'Save budget',
        }),
        Number(cfg.budget_usd ?? 0) > 0 ? jsx('button', {
          type: 'button', className: 'al-btn al-ghost', 'data-disable-budget': 'true',
          disabled: pending,
          onClick: () => { setBudgetDraft('0'); onSave({ budget_usd: 0 }); },
          children: 'Turn off',
        }) : null,
      ] }),
      jsx('div', { className: 'al-faint', children: Number(cfg.budget_usd ?? 0) > 0 ? `Current threshold: ${fmtUsd(cfg.budget_usd)} (displayed report)` : 'Budget alerts are off (0).' }),
    ] }),
    jsxs('div', { className: 'al-settings-box', children: [
      jsx('div', { style: { fontWeight: 600 }, children: 'Model Aliases & Custom USD/1M' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('input', { className: 'al-input', style: { flex: 1 }, placeholder: 'raw-model-id', value: aliasFrom, onChange: e => setAliasFrom(e.target.value) }),
        jsx('span', { className: 'al-faint', children: '→' }),
        jsx('input', { className: 'al-input', style: { flex: 1 }, placeholder: 'canonical-model', value: aliasTo, onChange: e => setAliasTo(e.target.value) }),
        jsx('button', { type: 'button', className: 'al-btn al-primary', disabled: pending || !aliasFrom.trim() || !aliasTo.trim(), onClick: () => {
          onSave({ model_aliases: { ...aliases, [aliasFrom.trim()]: aliasTo.trim() } });
          setAliasFrom(''); setAliasTo('');
        }, children: 'Add alias' }),
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('input', { className: 'al-input', style: { width: 130 }, placeholder: 'model-name', value: priceModel, onChange: e => setPriceModel(e.target.value) }),
        jsx('input', { className: 'al-input al-input-sm', placeholder: 'In', value: priceIn, onChange: e => setPriceIn(e.target.value) }),
        jsx('input', { className: 'al-input al-input-sm', placeholder: 'Cache', value: priceCached, onChange: e => setPriceCached(e.target.value) }),
        jsx('input', { className: 'al-input al-input-sm', placeholder: 'Write', value: priceWrite, onChange: e => setPriceWrite(e.target.value) }),
        jsx('input', { className: 'al-input al-input-sm', placeholder: 'Out', value: priceOut, onChange: e => setPriceOut(e.target.value) }),
        jsx('button', { type: 'button', className: 'al-btn al-primary', disabled: pending || !priceModel.trim(), onClick: () => {
          onSave({ custom_pricing: { ...pricing, [priceModel.trim()]: {
            input_per_m: parseFloat(priceIn) || 0,
            cached_input_per_m: parseFloat(priceCached) || 0,
            cache_write_per_m: parseFloat(priceWrite) || 0,
            output_per_m: parseFloat(priceOut) || 0,
          } } });
          setPriceModel('');
        }, children: 'Save price' }),
      ] }),
    ] }),
  ] });
}

function MarketAnalyticsInsights({ insights, totals, activeProfile }) {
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
      children: `Budget exceeded: displayed report spend (${fmtUsd(totals?.cost_usd)}) is over your ${fmtUsd(budgetUsd)} threshold.`,
    }) : null,
    budgetUsd > 0 && budgetAlert === 'warning' ? jsx('div', {
      role: 'status', className: 'al-banner al-warn', 'data-budget-alert': 'warning',
      children: `Approaching budget: displayed report spend (${fmtUsd(totals?.cost_usd)}) is nearing your ${fmtUsd(budgetUsd)} threshold.`,
    }) : null,
    jsxs('div', { className: 'al-kpi-grid', children: [
      jsxs('div', { className: 'al-kpi', 'data-insights-previous': 'true', children: [
        jsx('div', { className: 'al-kpi-k', children: 'Previous Period Comparison' }),
        jsx('div', { className: 'al-kpi-v', children: prev ? fmtDelta(totals?.cost_usd, prev.cost_usd, fmtUsd) : 'No baseline' }),
        jsx('div', { className: 'al-kpi-sub', children: prev
          ? `${prev.start_date} → ${prev.end_date}: ${fmtUsd(prev.cost_usd)} · ${fmtDelta(totals?.total_tokens, prev.total_tokens, fmtTokens)} tokens${prev.retention_clipped ? ' · retention clipped' : ''}`
          : 'No previous period data available for this window.' }),
      ] }),
      jsxs('div', { className: 'al-kpi', 'data-insights-forecast': 'true', children: [
        jsx('div', { className: 'al-kpi-k', children: '30-Day Pace Estimate' }),
        jsx('div', { className: 'al-kpi-v', children: forecast !== null ? fmtUsd(forecast) : '—' }),
        jsx('div', { className: 'al-kpi-sub', children: forecast !== null ? 'Projected 30-day API-equivalent run-rate' : 'Insufficient window data for 30d estimate' }),
      ] }),
      budgetUsd > 0 ? jsxs('div', { className: 'al-kpi', 'data-insights-budget': 'true', children: [
        jsxs('div', { className: 'al-row', style: { justifyContent: 'space-between', marginBottom: 4 }, children: [
          jsx('div', { className: 'al-kpi-k', style: { marginBottom: 0 }, children: 'Report Budget Threshold' }),
          jsx(Badge, { tone: budgetAlert === 'exceeded' ? 'red' : budgetAlert === 'warning' ? 'yellow' : 'green', children: budgetAlert === 'exceeded' ? 'Exceeded' : budgetAlert === 'warning' ? 'Warning' : 'OK' }),
        ] }),
        jsx('div', { className: 'al-kpi-v', children: fmtUsd(budgetUsd) }),
        jsx('div', { className: 'al-kpi-sub', children: `${fmtUsd(totals?.cost_usd)} of ${fmtUsd(budgetUsd)} in displayed report` }),
      ] }) : null,
    ] }),
    byProfile.length ? jsxs('div', { style: { marginBottom: 16 }, 'data-insights-by-profile': 'true', children: [
      jsxs('div', { className: 'al-section-head', children: [
        jsx('h2', { className: 'al-h2', children: 'Profile Comparison (Hermes only)' }),
        jsx('div', { className: 'al-faint', children: 'Hermes profile rows only; host-wide CLI logs are not attributed to profiles.' }),
      ] }),
      jsx('div', { className: 'al-table-wrap', children: jsxs('table', { className: 'al-table', children: [
        jsx('thead', { children: jsxs('tr', { children: [
          jsx('th', { children: 'Profile' }),
          jsx('th', { className: 'al-num', children: 'Tokens' }),
          jsx('th', { className: 'al-num', children: 'Est. Cost' }),
          jsx('th', { className: 'al-num', children: 'Share' }),
        ] }) }),
        jsx('tbody', { children: byProfile.map(row => {
          const share = totalProfileCost > 0 ? `${((Number(row.cost_usd || 0) / totalProfileCost) * 100).toFixed(1)}%` : '—';
          return jsxs('tr', { children: [
            jsxs('td', { children: [row.profile, row.profile === activeProfile ? jsx('span', { style: { marginLeft: 6 }, children: jsx(Badge, { tone: 'accent', children: 'Active' }) }) : null] }),
            jsx('td', { className: 'al-num', children: fmtTokens(row.total_tokens) }),
            jsx('td', { className: 'al-num', style: { fontWeight: 600 }, children: fmtUsd(row.cost_usd) }),
            jsx('td', { className: 'al-num', children: share }),
          ] }, row.profile);
        }) }),
      ] }) }),
    ] }) : null,
  ] });
}

function AnalyticsTab({ ctx, scope, exportGuard }) {
  const qc = useQueryClient();
  const [win, setWin] = useState('30d');
  const [customRange, setCustomRange] = useState(() => defaultCustomRange());
  const [metric, setMetric] = useState('cost');
  const [srcFilter, setSrcFilter] = useState('');
  const [provFilter, setProvFilter] = useState('');
  const [accountFilter, setAccountFilter] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [scopeBlocked, setScopeBlocked] = useState(false);
  const [summaryRevision, setSummaryRevision] = useState(0);
  const [configError, setConfigError] = useState('');
  const [exporting, setExporting] = useState('');
  const [exportState, setExportState] = useState(null);

  const tz = typeof Intl !== 'undefined' ? (Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC') : 'UTC';
  const isCustom = win === 'custom';
  const customInvalid = isCustom && (!validDate(customRange.startDate) || !validDate(customRange.endDate) || customRange.startDate > customRange.endDate);
  const rangeLabel = fmtWindowLabel(win, customRange.startDate, customRange.endDate);

  const configQ = useQuery({
    queryKey: ['accounts-limits', 'analytics-config', scope.key],
    queryFn: () => scopedRest(ctx, scope, '/analytics/config'),
    gcTime: 0, staleTime: 0, refetchOnMount: 'always',
    enabled: !scopeBlocked,
    retry: false,
  });

  const cfg = configQ.data?.config ?? {};
  const isActiveProfileOnly = cfg.include_other_profiles !== true && !cfg.selection_unavailable;
  const effectiveAccountFilter = isActiveProfileOnly ? accountFilter : null;
  const effectiveProvider = effectiveAccountFilter ? effectiveAccountFilter.provider : provFilter;
  const effectiveSource = effectiveAccountFilter ? 'hermes' : srcFilter;

  const accountsQ = useQuery({
    queryKey: ['accounts-limits', 'analytics-accounts', scope.key],
    enabled: isActiveProfileOnly && !scopeBlocked,
    gcTime: 0, staleTime: 0, refetchOnMount: 'always',
    retry: false,
    queryFn: async () => {
      const res = await scopedRest(ctx, scope, '/analytics/accounts');
      if (!res || !Array.isArray(res.accounts) || typeof res.active_profile !== 'string') {
        throw new Error('Invalid analytics accounts response');
      }
      const expected = configQ.data?.active_profile || scope.profile;
      if (expected && res.active_profile !== expected) throw new Error('Active profile mismatch');
      return {
        active_profile: res.active_profile,
        accounts: res.accounts.filter(a => a && typeof a.id === 'string' && a.id && typeof a.provider === 'string' && a.provider),
      };
    },
  });

  const summaryQ = useQuery({
    queryKey: ['accounts-limits', 'analytics', scope.key, summaryRevision, win, isCustom ? customRange.startDate : '', isCustom ? customRange.endDate : '', effectiveSource, effectiveProvider, effectiveAccountFilter?.id || '', tz],
    enabled: !customInvalid && !scopeBlocked,
    gcTime: 0, staleTime: 0, refetchOnMount: 'always',
    queryFn: () => {
      const qs = buildAnalyticsQuery({
        window: win, startDate: customRange.startDate, endDate: customRange.endDate,
        source: effectiveSource, provider: effectiveProvider, account: effectiveAccountFilter?.id || '', tz,
      });
      return scopedRest(ctx, scope, `/analytics/summary?${qs}`, { timeoutMs: 90000 });
    },
    retry: false,
  });

  const saveCfg = useMutation({
    mutationFn: body => {
      setScopeBlocked(true);
      setConfigError('');
      setExportState(null);
      qc.removeQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] });
      return scopedRest(ctx, scope, '/analytics/config', { method: 'POST', body });
    },
    onSuccess: () => {
      if (scope.key !== currentScope()) return;
      setSummaryRevision(n => n + 1);
      setScopeBlocked(false);
      qc.removeQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] });
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics-config', scope.key] });
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics-accounts', scope.key] });
      qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] });
    },
    onError: err => { if (scope.key === currentScope()) setConfigError(`Settings were not saved: ${err?.message ?? 'error'}. Retry or reload; old totals are hidden.`); },
  });

  const rawSummary = customInvalid || summaryQ.isError || summaryQ.isFetching ? {} : (summaryQ.data ?? {});
  const hasSummaryPayload = Boolean(summaryQ.data && !customInvalid && !summaryQ.isError && !summaryQ.isFetching);
  const attributionUnavailable = Boolean(effectiveAccountFilter && hasSummaryPayload && rawSummary.account_attribution !== 'observed');
  const exportAttributionBlocked = Boolean(effectiveAccountFilter && rawSummary?.account_attribution !== 'observed');
  const activeQueryKey = JSON.stringify([scope.key, summaryRevision, win, isCustom ? customRange.startDate : '', isCustom ? customRange.endDate : '', effectiveSource || 'all', effectiveProvider || 'all', effectiveAccountFilter?.id || 'all', tz]);
  if (exportGuard) exportGuard.key = activeQueryKey;
  const visibleExportState = exportState && exportState.queryKey === activeQueryKey ? exportState : null;

  const clearFilters = () => {
    setAccountFilter(null);
    setProvFilter('');
    setSrcFilter('');
    setExportState(null);
  };

  const runExport = async format => {
    if (exporting || customInvalid || scopeBlocked || exportAttributionBlocked || scope.key !== currentScope()) return;
    const capturedAction = typeof SDK.captureGatewayFileDownload === 'function' ? SDK.captureGatewayFileDownload() : null;
    const canCaptureDownload = typeof capturedAction === 'function';
    const requestQueryKey = activeQueryKey;
    const guard = exportGuard ?? { seq: 0, key: requestQueryKey };
    const reqSeq = ++guard.seq;
    const isFreshRequest = () => scope.key === currentScope() && guard.key === requestQueryKey && guard.seq === reqSeq;
    setExporting(format);
    setExportState(null);
    try {
      const qs = buildAnalyticsQuery({
        window: win, startDate: customRange.startDate, endDate: customRange.endDate,
        source: effectiveSource, provider: effectiveProvider, account: effectiveAccountFilter?.id || '', tz, format,
      });
      if (canCaptureDownload) {
        const res = await scopedRest(ctx, scope, `/analytics/export?${qs}`, { method: 'POST', body: {}, timeoutMs: 90000 });
        if (!isFreshRequest()) return;
        if (!res || typeof res.stored_path !== 'string' || !res.stored_path || typeof res.filename !== 'string' || !res.filename) {
          throw new Error('Invalid export response');
        }
        await capturedAction(res.stored_path, res.filename);
      } else {
        const res = await scopedRest(ctx, scope, `/analytics/export?${qs}`, { method: 'GET', timeoutMs: 90000 });
        if (!isFreshRequest()) return;
        if (!res || typeof res.filename !== 'string' || !res.filename || typeof res.mime !== 'string' || typeof res.base64 !== 'string') {
          throw new Error('Invalid export response');
        }
        setExportState({
          queryKey: requestQueryKey,
          format,
          filename: res.filename,
          mime: res.mime,
          preview: format === 'csv' ? decodeBase64Utf8(res.base64) : res.base64,
        });
      }
    } catch (err) {
      if (isFreshRequest()) {
        const code = err?.status ?? (/\b404\b/.test(err?.message) ? 404 : null);
        setExportState({
          queryKey: requestQueryKey,
          error: code === 404 ? 'Analytics export is not available on this connected server yet.' : 'Could not export analytics report. Retry after refreshing.',
        });
      }
    } finally {
      if (scope.key === currentScope() && guard.seq === reqSeq) setExporting('');
    }
  };

  if (scopeBlocked) return jsxs('div', { children: [
    jsxs('div', { role: configError ? 'alert' : 'status', className: `al-banner ${configError ? 'al-bad' : 'al-info'}`, children: [
      configError || 'Updating analytics scope on the connected server; previous totals are hidden.',
      configError ? jsx('button', { type: 'button', className: 'al-btn', style: { marginLeft: 10 }, onClick: () => { setSummaryRevision(n => n + 1); setScopeBlocked(false); setConfigError(''); qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics-config', scope.key] }); }, children: 'Reload analytics' }) : null,
    ] }),
    showSettings && configQ.data ? jsx(AnalyticsSettings, { configData: configQ.data, onSave: b => saveCfg.mutate(b), pending: saveCfg.isPending }) : null,
  ] });

  const data = attributionUnavailable ? {} : rawSummary;
  const profileLabel = rawSummary.config?.include_other_profiles === true
    ? (rawSummary.config.selected_profiles?.join(', ') || 'All sharing profiles') : scope.profile;
  const totals = data.totals ?? {};
  const buckets = data.buckets ?? [];
  const sources = data.by_source ?? data.sources ?? [];
  const providers = data.by_provider ?? [];
  const models = data.by_model ?? data.models ?? [];
  const analyticsAccounts = isActiveProfileOnly && !accountsQ.isError && Array.isArray(accountsQ.data?.accounts) ? accountsQ.data.accounts : [];
  const maxVal = Math.max(1e-9, ...buckets.map(b => metric === 'cost' ? Number(b.cost_usd || 0) : Number(b.total_tokens || 0)));
  const activeProfileName = configQ.data?.active_profile || scope.profile;

  return jsxs('div', { 'data-analytics-panel': 'true', children: [
    jsxs('div', { className: 'al-filter-bar', 'data-analytics-filter-bar': 'true', children: [
      jsxs('div', { className: 'al-row', style: { gap: 8 }, children: [
        !configQ.isError && configQ.data?.capabilities?.profile_selection === true ? jsx(ProfileScopeDropdown, {
          ctx, scope, configData: configQ.data, onSave: b => saveCfg.mutate(b), pending: saveCfg.isPending,
          onBeforeScopeChange: include => { if (include) setAccountFilter(null); setExportState(null); },
        }) : null,
        jsx(AnalyticsAccountDropdown, {
          accounts: analyticsAccounts,
          providers,
          isActiveProfileOnly,
          accountFilter: effectiveAccountFilter,
          providerFilter: effectiveProvider,
          busy: saveCfg.isPending,
          onSelectAll: clearFilters,
          onSelectProvider: pid => { setAccountFilter(null); setSrcFilter(''); setProvFilter(pid); setExportState(null); },
          onSelectAccount: acc => { setAccountFilter(acc); setProvFilter(acc.provider); setSrcFilter('hermes'); setExportState(null); },
        }),
        jsx('button', {
          type: 'button', className: `al-btn ${effectiveSource === 'hermes' && !effectiveAccountFilter ? 'al-selected' : ''}`,
          onClick: () => { setAccountFilter(null); setProvFilter(''); setSrcFilter('hermes'); setExportState(null); },
          children: 'Hermes only',
        }),
        (effectiveSource || effectiveProvider || effectiveAccountFilter) ? jsx('button', {
          type: 'button', className: 'al-btn al-ghost',
          onClick: clearFilters,
          children: 'All enabled sources',
        }) : null,
      ] }),
      rawSummary.config && !rawSummary.config.selection_unavailable ? jsx('span', { className: 'al-faint', children: `Hermes: ${profileLabel} · ${effectiveSource || 'All enabled sources'} · ${tz}` }) : jsx('span', { className: 'al-faint', children: 'Display filters for analytics only — routing does not change.' }),
    ] }),
    jsxs('div', { className: 'al-toolbar', children: [
      jsxs('div', { className: 'al-row', children: [
        jsxs('div', { className: 'al-seg', children: [
          jsx('button', { type: 'button', className: `al-btn ${metric === 'cost' ? 'al-selected' : ''}`, onClick: () => setMetric('cost'), children: 'Cost (USD)' }),
          jsx('button', { type: 'button', className: `al-btn ${metric === 'tokens' ? 'al-selected' : ''}`, onClick: () => setMetric('tokens'), children: 'Tokens' }),
        ] }),
        jsxs('div', { className: 'al-seg', children: WINDOWS.map(w => jsx('button', {
          type: 'button',
          className: `al-btn ${win === w ? 'al-selected' : ''}`,
          onClick: () => { setWin(w); setExportState(null); },
          children: w === 'ytd' ? 'YTD' : (w === 'custom' ? 'Custom' : w),
        }, w)) }),
      ] }),
      jsxs('div', { className: 'al-row', children: [
        jsx('button', { type: 'button', className: 'al-btn', 'data-analytics-export': 'csv', disabled: Boolean(exporting) || customInvalid || exportAttributionBlocked, onClick: () => runExport('csv'), children: exporting === 'csv' ? 'Exporting…' : 'Export CSV' }),
        jsx('button', { type: 'button', className: 'al-btn', 'data-analytics-export': 'xlsx', disabled: Boolean(exporting) || customInvalid || exportAttributionBlocked, onClick: () => runExport('xlsx'), children: exporting === 'xlsx' ? 'Exporting…' : 'Export Excel' }),
        jsx('button', { type: 'button', className: `al-btn ${showSettings ? 'al-selected' : ''}`, onClick: () => setShowSettings(s => !s), children: showSettings ? 'Hide settings' : 'Pricing & filters' }),
      ] }),
    ] }),
    isCustom ? jsxs('div', { className: 'al-row', style: { marginBottom: 12 }, children: [
      jsx('span', { className: 'al-faint', children: 'From:' }),
      jsx('input', { type: 'date', className: 'al-input', value: customRange.startDate, max: customRange.endDate || undefined,
        onChange: e => { setCustomRange(prev => ({ ...prev, startDate: e?.target?.value ?? '' })); setExportState(null); } }),
      jsx('span', { className: 'al-faint', children: 'To:' }),
      jsx('input', { type: 'date', className: 'al-input', value: customRange.endDate, min: customRange.startDate || undefined,
        onChange: e => { setCustomRange(prev => ({ ...prev, endDate: e?.target?.value ?? '' })); setExportState(null); } }),
      customInvalid ? jsx('span', { className: 'al-faint', role: 'alert', style: { color: 'var(--ui-red,#dc2626)' }, children: 'Enter valid dates with start on or before end.' }) : null,
    ] }) : null,
    visibleExportState?.error ? jsx('div', { role: 'alert', className: 'al-banner al-bad', 'data-export-error': 'true', children: visibleExportState.error }) : null,
    visibleExportState && !visibleExportState.error ? jsxs('div', { className: 'al-export-box', 'data-export-ready': 'true', children: [
      jsxs('div', { className: 'al-row', style: { justifyContent: 'space-between' }, children: [
        jsx('strong', { children: `Export ready: ${visibleExportState.filename} (${visibleExportState.mime})` }),
        jsxs('div', { className: 'al-row', children: [
          typeof ctx.os?.writeClipboard === 'function' ? jsx('button', {
            type: 'button', className: 'al-btn al-primary', 'data-export-copy': 'true',
            onClick: () => ctx.os.writeClipboard(visibleExportState.preview),
            children: 'Copy to clipboard',
          }) : null,
          jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setExportState(null), children: 'Dismiss' }),
        ] }),
      ] }),
      jsx('div', { className: 'al-faint', children: visibleExportState.format === 'csv' ? 'Select and copy the CSV report below.' : 'Select and copy the base64 Excel (.xlsx) payload below.' }),
      jsx('textarea', { className: 'al-textarea', readOnly: true, 'aria-label': `Exported ${visibleExportState.format} content`, 'data-export-preview': visibleExportState.format, value: visibleExportState.preview }),
    ] }) : null,
    rawSummary.config?.selection_unavailable ? jsx('div', { className: 'al-banner al-warn', children: 'A selected profile is unavailable. Choose a new scope in Profiles. No Hermes profile data is included.' }) : null,
    attributionUnavailable ? jsxs('div', { role: 'status', className: 'al-banner al-warn', 'data-account-attribution-unavailable': 'true', children: [
      jsx('div', { style: { fontWeight: 600, marginBottom: 6 }, children: `Per-account usage history is unavailable for ${effectiveAccountFilter.label || effectiveAccountFilter.id}.` }),
      jsx('div', { className: 'al-faint', style: { marginBottom: 8 }, children: 'Historical attribution is unknown (not $0). Provider-wide usage is not displayed as individual account usage.' }),
      jsxs('div', { className: 'al-row', children: [
        jsx('button', {
          type: 'button', className: 'al-btn al-primary', 'data-fallback-provider-view': 'true',
          onClick: () => { const p = effectiveAccountFilter.provider; setAccountFilter(null); setSrcFilter(''); setProvFilter(p); },
          children: `View ${effectiveAccountFilter.provider_label || effectiveAccountFilter.provider} (provider total)`,
        }),
        jsx('button', { type: 'button', className: 'al-btn', onClick: clearFilters, children: 'Show all subscriptions' }),
      ] }),
    ] }) : null,
    data.retention_clipped ? jsx('div', { className: 'al-banner al-info', children: `History may be incomplete: ${data.retention_days} days retained. Adjust retention under Pricing & filters.` }) : null,
    showSettings && configQ.isError ? jsx('div', { className: 'al-banner al-bad', children: 'Settings unavailable. Close settings and retry.' }) : null,
    showSettings && configQ.data && !configQ.isError && !configQ.isFetching ? jsx(AnalyticsSettings, { configData: configQ.data, onSave: b => saveCfg.mutate(b), pending: saveCfg.isPending }) : null,
    summaryQ.isError ? jsxs('div', { role: 'alert', className: 'al-banner al-bad', style: { display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 10, flexWrap: 'wrap' }, children: [
      jsx('span', { children: summaryQ.error?.status === 404 ? 'Analytics API unavailable on the connected server. Check the Market installation there.' : `Could not load this range: ${summaryQ.error?.message ?? 'error'}` }),
      jsx('button', { type: 'button', className: 'al-btn', onClick: () => qc.invalidateQueries({ queryKey: ['accounts-limits', 'analytics', scope.key] }), children: 'Retry' }),
    ] }) : attributionUnavailable ? null : !data.totals ? jsx('div', { className: 'al-faint', children: customInvalid ? 'Choose a valid date range.' : 'Loading usage…' }) : jsxs('div', { children: [
      jsxs('div', { className: 'al-kpi-grid', children: [
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: `API-Equivalent Spend (${rangeLabel})` }),
          jsx('div', { className: 'al-kpi-v', 'data-analytics-total-cost': 'true', children: fmtUsd(totals.cost_usd) }),
          jsx('div', { className: 'al-kpi-sub', children: `Status: ${totals.usage_status || 'ok'}` }),
        ] }),
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: 'Total Tokens' }),
          jsx('div', { className: 'al-kpi-v', title: totals.total_tokens?.toLocaleString(), children: fmtTokens(totals.total_tokens) }),
          jsx('div', { className: 'al-kpi-sub', children: `In ${fmtTokens(totals.input_tokens)} · Out ${fmtTokens(totals.output_tokens)}` }),
        ] }),
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: 'Prompt Cache Hit Rate' }),
          jsx('div', { className: 'al-kpi-v', children: fmtCachePct(totals.cache_hit_rate) }),
          jsx('div', { className: 'al-kpi-sub', children: `Cached ${fmtTokens(totals.cached_input_tokens)}` }),
        ] }),
        jsxs('div', { className: 'al-kpi', children: [
          jsx('div', { className: 'al-kpi-k', children: 'Recorded Turns' }),
          jsx('div', { className: 'al-kpi-v', children: String(totals.turns ?? 0) }),
          jsx('div', { className: 'al-kpi-sub', children: `Timezone: ${data.time_zone || data.timezone || tz}` }),
        ] }),
      ] }),
      data.insights ? jsx(MarketAnalyticsInsights, { insights: data.insights, totals, activeProfile: activeProfileName }) : null,
      jsxs('div', { className: 'al-chart-card', children: [
        jsxs('div', { className: 'al-section-head', style: { marginBottom: 6 }, children: [
          jsx('div', { style: { fontWeight: 600 }, children: `${metric === 'cost' ? 'Estimated API-Equivalent Spend' : 'Token Volume'} (${rangeLabel})` }),
          jsx('div', { className: 'al-faint', children: `Peak: ${metric === 'cost' ? fmtUsd(maxVal) : fmtTokens(maxVal)}` }),
        ] }),
        buckets.length ? jsxs('div', { children: [
          jsx('div', { className: 'al-chart', children: buckets.map((b, idx) => {
            const val = metric === 'cost' ? Number(b.cost_usd || 0) : Number(b.total_tokens || 0);
            const pct = val > 0 ? Math.max(3, Math.round((val / maxVal) * 100)) : 0;
            const tip = `${b.label || b.key}: ${fmtUsd(b.cost_usd)} · ${fmtTokens(b.total_tokens)} tokens`;
            return jsx('div', { className: 'al-chart-col', title: tip, children: jsx('div', { className: 'al-chart-bar', style: { height: `${pct}%`, opacity: val > 0 ? 0.88 : 0.14 } }) }, b.key || idx);
          }) }),
          jsxs('div', { className: 'al-chart-axis', children: [
            jsx('span', { children: buckets[0]?.label || buckets[0]?.key || '' }),
            buckets.length > 2 ? jsx('span', { children: buckets[Math.floor(buckets.length / 2)]?.label || '' }) : null,
            jsx('span', { children: buckets[buckets.length - 1]?.label || buckets[buckets.length - 1]?.key || '' }),
          ] }),
        ] }) : jsx('div', { className: 'al-faint', children: 'No usage buckets recorded in this window.' }),
      ] }),
      providers.length ? jsxs('div', { style: { marginBottom: 16 }, children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Hermes Subscriptions & Provider Plugins' }),
          effectiveProvider && !effectiveAccountFilter ? jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setProvFilter(''), children: 'Clear provider filter' }) : jsx('div', { className: 'al-faint', children: 'Click a provider card to filter charts & models.' }),
        ] }),
        jsx('div', { className: 'al-source-grid', children: providers.map(p => {
          const pid = p.id;
          const active = !effectiveAccountFilter && effectiveProvider === pid;
          return jsxs('button', {
            type: 'button',
            className: `al-source-card${active ? ' al-active' : ''}`,
            'data-provider-card': pid,
            onClick: () => { setAccountFilter(null); setSrcFilter(''); setProvFilter(active ? '' : pid); setExportState(null); },
            children: [
              jsx('div', { style: { fontWeight: 600, marginBottom: 4 }, children: p.label || pid }),
              jsx('div', { style: { fontWeight: 650, fontSize: 14 }, children: metric === 'cost' ? fmtUsd(p.cost_usd) : fmtTokens(p.total_tokens) }),
              jsx('div', { className: 'al-faint', children: `${p.turns ?? 0} turns · cache ${fmtCachePct(p.cache_hit_rate)}` }),
            ],
          }, pid);
        }) }),
      ] }) : null,
      sources.length ? jsxs('div', { style: { marginBottom: 16 }, children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Sources on connected server' }),
          effectiveSource && !effectiveAccountFilter ? jsx('button', { type: 'button', className: 'al-btn al-ghost', onClick: () => setSrcFilter(''), children: 'Clear filter' }) : jsx('div', { className: 'al-faint', children: 'Click a source card to filter.' }),
        ] }),
        jsx('div', { className: 'al-source-grid', children: sources.map(s => {
          const sid = s.id || s.key;
          const active = !effectiveAccountFilter && effectiveSource === sid;
          return jsxs('button', {
            type: 'button',
            className: `al-source-card${active ? ' al-active' : ''}`,
            'data-source-card': sid,
            onClick: () => { setAccountFilter(null); setProvFilter(''); setSrcFilter(active ? '' : sid); setExportState(null); },
            children: [
              jsx('div', { style: { fontWeight: 600, marginBottom: 4 }, children: s.label || sid }),
              jsx('div', { style: { fontWeight: 650, fontSize: 14 }, children: metric === 'cost' ? fmtUsd(s.cost_usd) : fmtTokens(s.total_tokens) }),
              jsx('div', { className: 'al-faint', children: `${s.turns ?? 0} turns · cache ${fmtCachePct(s.cache_hit_rate)}` }),
            ],
          }, sid);
        }) }),
      ] }) : null,
      jsxs('div', { children: [
        jsxs('div', { className: 'al-section-head', children: [
          jsx('h2', { className: 'al-h2', children: 'Per-Model Breakdown' }),
          jsx('div', { className: 'al-faint', children: `${models.length} model(s) in ${rangeLabel}` }),
        ] }),
        models.length ? jsx('div', { className: 'al-table-wrap', children: jsxs('table', { className: 'al-table', children: [
          jsx('thead', { children: jsxs('tr', { children: [
            jsx('th', { children: 'Model' }),
            jsx('th', { className: 'al-num', children: 'Cost' }),
            jsx('th', { className: 'al-num', children: 'Tokens' }),
            jsx('th', { className: 'al-num', children: 'Cache Hit' }),
            jsx('th', { className: 'al-num', children: 'Turns' }),
          ] }) }),
          jsx('tbody', { children: models.slice(0, 25).map((m, idx) => jsxs('tr', { children: [
            jsx('td', { children: m.model }),
            jsx('td', { className: 'al-num', style: { fontWeight: 600 }, children: fmtUsd(m.cost_usd) }),
            jsx('td', { className: 'al-num', children: fmtTokens(m.total_tokens) }),
            jsx('td', { className: 'al-num', children: fmtCachePct(m.cache_hit_rate) }),
            jsx('td', { className: 'al-num', children: String(m.turns ?? 0) }),
          ] }, m.model || idx)) }),
        ] }) }) : jsx('div', { className: 'al-faint', children: 'No model usage recorded in this window.' }),
      ] }),
    ] }),
  ] });
}

function AccountsLimitsPage({ ctx, exportGuard }) {
  const scope = useScope();
  const [tab, setTab] = useState('limits');

  return jsxs('main', { 'aria-label': 'Accounts & Limits', className: 'al-page', style: { overflow: 'auto', height: '100%' }, children: [
    jsx('style', { children: CSS }),
    jsxs('div', { className: 'al-top', children: [
      jsxs('div', { children: [
        jsx('h1', { className: 'al-h1', children: 'Accounts & Limits' }),
        jsx('div', { className: 'al-faint', children: `Connected server: ${scope.connection} · Active profile: ${scope.profile}. Limits are provider-wide; consumption analytics are scoped to this server.` }),
      ] }),
    ] }),
    jsxs('div', { className: 'al-tabs', role: 'tablist', 'aria-label': 'Accounts & Limits sections', children: [
      jsx('button', { type: 'button', role: 'tab', 'aria-selected': tab === 'limits', 'data-view-tab': 'limits', className: `al-tab ${tab === 'limits' ? 'al-active' : ''}`, onClick: () => setTab('limits'), children: 'Limits & Routing' }),
      jsx('button', { type: 'button', role: 'tab', 'aria-selected': tab === 'analytics', 'data-view-tab': 'analytics', className: `al-tab ${tab === 'analytics' ? 'al-active' : ''}`, onClick: () => setTab('analytics'), children: 'Cost & Tokens' }),
    ] }),
    tab === 'limits' ? jsx(LimitsTab, { ctx, scope }, scope.key) : jsx(AnalyticsTab, { ctx, scope, exportGuard }, scope.key),
    jsx('footer', { className: 'al-footer', children: 'Limits are provider-wide; weighted ratio preview is not enforced by Market routing. Consumption analytics are scoped to the connected server.' }),
  ] });
}

function StatusChip() {
  return jsx('button', {
    type: 'button',
    style: { color: 'var(--ui-text-secondary, var(--muted-foreground, inherit))', padding: '0 6px', background: 'transparent', border: 'none', cursor: 'pointer', font: 'inherit' },
    title: 'Open Accounts & Limits',
    onClick: () => host.navigate('/accounts-limits'),
    children: 'Accounts & Limits',
  });
}

export default {
  id: 'accounts-limits',
  name: 'Accounts & Limits',
  version: '5.2.0',
  defaultEnabled: false,
  register(ctx) {
    const exportGuard = { seq: 0, key: '' };
    ctx.registerMany([
      {
        area: ROUTES_AREA,
        id: 'accounts-limits:page',
        data: { path: '/accounts-limits' },
        render: () => jsx(AccountsLimitsPage, { ctx, exportGuard }),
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
        render: () => jsx(StatusChip, {}),
      },
    ]);
  },
};
