import React, { useMemo, useState } from 'react';
import { Clock, ChevronDown, ChevronUp, Radio, MapPin, BarChart3 } from 'lucide-react';
import { didFarmerPickUpAndTalk } from '../utils';

const pad2 = (n) => String(n).padStart(2, '0');
const dateKeyOf = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

function callDateKey(call) {
  const raw = String(call?.call_date || call?.date || call?.created_at || call?.call_timestamp || '').trim();
  const m = raw.match(/^(\d{4}-\d{2}-\d{2})/);
  if (m) return m[1];
  const parsed = raw ? new Date(raw) : null;
  if (parsed && !isNaN(parsed.getTime())) return dateKeyOf(parsed);
  return '';
}

function callHour(call) {
  const raw = String(call?.call_timestamp || call?.created_at || call?.displayDateTime || '').trim();
  const timeMatch = raw.match(/(\d{1,2}):(\d{2})(?:\s*(AM|PM))?/i);
  if (timeMatch) {
    let h = Number(timeMatch[1]);
    const meridiem = (timeMatch[3] || '').toUpperCase();
    if (meridiem === 'PM' && h < 12) h += 12;
    if (meridiem === 'AM' && h === 12) h = 0;
    if (h >= 0 && h <= 23) return h;
  }
  return 9;
}

function buildSparklinePath(values, width, height, padX = 2, padY = 3) {
  const safe = values.length > 0 ? values : [0, 0];
  const max = Math.max(...safe, 1);
  const usableW = width - padX * 2;
  const usableH = height - padY * 2;
  const pts = safe.map((v, i) => {
    const x = padX + (safe.length === 1 ? usableW / 2 : (i / (safe.length - 1)) * usableW);
    const y = padY + usableH * (1 - v / max);
    return { x, y };
  });
  let d = `M ${pts[0].x.toFixed(1)} ${pts[0].y.toFixed(1)}`;
  for (let i = 1; i < pts.length; i += 1) {
    const prev = pts[i - 1];
    const curr = pts[i];
    const cx = ((prev.x + curr.x) / 2).toFixed(1);
    d += ` C ${cx} ${prev.y.toFixed(1)}, ${cx} ${curr.y.toFixed(1)}, ${curr.x.toFixed(1)} ${curr.y.toFixed(1)}`;
  }
  return d;
}

const CARD_CLS =
  'rounded-2xl border border-slate-200/80 bg-white shadow-2xs ui-card-hover p-4 flex flex-col justify-between';

export const BentoOverview = ({
  callLogs = [],
  farmers = [],
  summaryMetrics = {},
  autoDispatcher = {},
  onSelectCall,
  onFilterDistrict,
}) => {
  const [hoverCell, setHoverCell] = useState(null);
  const [mobileExpanded, setMobileExpanded] = useState(true);

  // Last 7 calendar days skeleton (shared by districts + heatmap)
  const last7Days = useMemo(() => {
    const today = new Date();
    const days = [];
    for (let i = 6; i >= 0; i -= 1) {
      const d = new Date(today);
      d.setDate(d.getDate() - i);
      days.push({
        key: dateKeyOf(d),
        short: d.toLocaleDateString('en-IN', { weekday: 'short' }).slice(0, 2),
        label: d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
      });
    }
    return days;
  }, []);

  // 1. Live / Recent Farmer Nodes Ring
  const orbitItems = useMemo(() => {
    const active = (callLogs || []).filter((c) => ['In Call', 'In Queue', 'Calling'].includes(c.status));
    const source = active.length > 0 ? active : (callLogs || []).slice(0, 8);
    const seen = new Set();
    const picked = [];
    source.forEach((c) => {
      const name = String(c.farmer_name || c.farmer_id || 'Farmer').trim();
      if (!name || seen.has(name)) return;
      seen.add(name);
      picked.push({
        id: c.call_id || name,
        name,
        initial: name.charAt(0).toUpperCase(),
        live: ['In Call', 'In Queue', 'Calling'].includes(c.status),
        status: c.status || 'Recent',
        call: c,
      });
    });
    if (picked.length === 0) {
      (farmers || []).slice(0, 5).forEach((f) => {
        const name = String(f.farmer_name || 'Farmer').trim();
        picked.push({
          id: f.farmer_id || name,
          name,
          initial: name.charAt(0).toUpperCase(),
          live: false,
          status: f.village || 'Ready',
          call: null,
        });
      });
    }
    return picked.slice(0, 6);
  }, [callLogs, farmers]);

  // 2. Top Districts / Villages with 7-day call volume sparkline
  const districtSites = useMemo(() => {
    const byDist = new Map();
    const keyIdx = new Map(last7Days.map((d, i) => [d.key, i]));

    (callLogs || []).forEach((c) => {
      const name = String(c.district || c.village || 'Mandya').trim();
      if (!byDist.has(name)) {
        byDist.set(name, { name, total: 0, ok: 0, spend: 0, bins: Array(7).fill(0) });
      }
      const entry = byDist.get(name);
      entry.total += 1;
      if (didFarmerPickUpAndTalk(c) || ['Completed', 'Callback Done'].includes(c.status)) entry.ok += 1;
      const sec = Number(c.duration_sec ?? c.duration_seconds ?? c.duration ?? 0);
      entry.spend += sec > 0 ? Math.ceil(sec / 60) * 3.5 : 0;
      const idx = keyIdx.get(callDateKey(c));
      if (idx !== undefined) entry.bins[idx] += 1;
    });

    return Array.from(byDist.values())
      .sort((a, b) => b.total - a.total)
      .slice(0, 4)
      .map((d) => ({
        ...d,
        pct: d.total > 0 ? Math.round((d.ok / d.total) * 100) : 0,
        spend: Math.round(d.spend),
      }));
  }, [callLogs, last7Days]);

  // 3. Busiest Call Hours Heatmap (last 7 days x 5 time blocks)
  const heatmapData = useMemo(() => {
    const blocks = [
      { label: '6a', min: 0, max: 9 },
      { label: '9a', min: 9, max: 12 },
      { label: '12p', min: 12, max: 15 },
      { label: '3p', min: 15, max: 18 },
      { label: '6p+', min: 18, max: 24 },
    ];
    const keyIdx = new Map(last7Days.map((d, i) => [d.key, i]));
    const grid = last7Days.map((d) => ({
      day: d.short,
      label: d.label,
      cells: blocks.map((b) => ({ block: b.label, count: 0 })),
    }));

    (callLogs || []).forEach((c) => {
      const dIdx = keyIdx.get(callDateKey(c));
      if (dIdx === undefined) return;
      const hr = callHour(c);
      const bIdx = blocks.findIndex((b) => hr >= b.min && hr < b.max);
      if (bIdx >= 0) grid[dIdx].cells[bIdx].count += 1;
    });

    const maxCount = Math.max(1, ...grid.flatMap((g) => g.cells.map((c) => c.count)));
    return { blocks, grid, maxCount };
  }, [callLogs, last7Days]);

  const inFlightCount = summaryMetrics.inProgressCount || 0;

  return (
    <section className="space-y-2 sm:space-y-3" aria-label="Operational Insights">
      {/* Compact mobile toggle header */}
      <div className="sm:hidden flex items-center justify-between px-1">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-slate-500">
          <BarChart3 className="w-3.5 h-3.5 text-teal-600" />
          <span>Regional &amp; Live Activity</span>
        </span>
        <button
          type="button"
          onClick={() => setMobileExpanded((v) => !v)}
          className="inline-flex items-center gap-1 text-[11px] font-semibold text-teal-700 cursor-pointer"
        >
          <span>{mobileExpanded ? 'Hide' : 'Show'}</span>
          {mobileExpanded ? <ChevronUp className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
        </button>
      </div>

      {mobileExpanded && (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 sm:gap-3.5">
          {/* 1. Active Farmers Ring */}
          <div className={CARD_CLS}>
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 inline-flex items-center gap-1.5">
                <Radio className="w-3.5 h-3.5 text-teal-600" />
                Active Farmers
              </span>
              <span
                className={`inline-flex items-center gap-1 text-[10px] font-bold px-2 py-0.5 rounded-lg ${
                  autoDispatcher?.live || inFlightCount > 0
                    ? 'bg-emerald-50 text-emerald-700 border border-emerald-200/70'
                    : 'bg-slate-100 text-slate-600 border border-slate-200/70'
                }`}
              >
                <span
                  className={`w-1.5 h-1.5 rounded-full ${
                    inFlightCount > 0 || autoDispatcher?.live ? 'bg-emerald-500 animate-pulse' : 'bg-slate-400'
                  }`}
                />
                {inFlightCount > 0 ? `${inFlightCount} Active` : autoDispatcher?.live ? 'Sarvam Live' : 'Simulated'}
              </span>
            </div>

            <div className="relative h-40 flex items-center justify-center my-2 overflow-hidden">
              <div className="w-32 h-32 rounded-full border border-dashed border-teal-500/35 flex items-center justify-center relative">
                <div className="absolute inset-0 animate-orbit-slow">
                  {orbitItems.map((item, idx) => {
                    const angle = (idx / Math.max(orbitItems.length, 1)) * 2 * Math.PI - Math.PI / 2;
                    const r = 64;
                    const x = 64 + r * Math.cos(angle);
                    const y = 64 + r * Math.sin(angle);
                    return (
                      <button
                        key={item.id}
                        type="button"
                        title={`${item.name} (${item.status})`}
                        onClick={() => item.call && onSelectCall?.(item.call)}
                        style={{ left: `${x}px`, top: `${y}px`, transform: 'translate(-50%, -50%)' }}
                        className="absolute group cursor-pointer"
                      >
                        <span
                          className={`animate-orbit-counter w-7 h-7 rounded-xl flex items-center justify-center text-[11px] font-bold shadow-xs border transition-transform group-hover:scale-110 ${
                            item.live
                              ? 'bg-teal-600 text-white border-teal-400'
                              : 'bg-white text-trust-navy border-slate-200'
                          }`}
                        >
                          {item.initial}
                        </span>
                      </button>
                    );
                  })}
                </div>

                <div className="w-16 h-16 rounded-full bg-teal-50 border border-teal-200/80 flex flex-col items-center justify-center text-center">
                  <span className="text-lg font-black text-trust-navy font-mono leading-none">
                    {inFlightCount > 0 ? inFlightCount : summaryMetrics.completedFarmersCount ?? 0}
                  </span>
                  <span className="text-[9px] font-semibold text-teal-700 uppercase mt-0.5">
                    {inFlightCount > 0 ? 'In Call' : 'Reached'}
                  </span>
                </div>
              </div>
            </div>

            <div className="text-[11px] text-slate-400 text-center truncate">
              {orbitItems.length > 0 ? `Tap a farmer badge to view transcript (${orbitItems.length})` : 'Waiting for calls'}
            </div>
          </div>

          {/* 2. District Reach & 7-Day Activity */}
          <div className={CARD_CLS}>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 inline-flex items-center gap-1.5">
                <MapPin className="w-3.5 h-3.5 text-teal-600" />
                District Reach
              </span>
              <span className="text-[10px] text-slate-400 font-mono">Last 7d · Click to filter</span>
            </div>

            <div className="space-y-2 flex-1">
              {districtSites.length === 0 ? (
                <p className="text-xs text-slate-400 py-8 text-center">No district call data yet</p>
              ) : (
                districtSites.map((site) => {
                  const path = buildSparklinePath(site.bins, 64, 22);
                  return (
                      <button
                        key={site.name}
                        type="button"
                        onClick={() => onFilterDistrict?.(site.name)}
                        className="group w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl bg-slate-50/90 hover:bg-slate-100 border border-slate-100 hover:border-slate-200 transition-all duration-150 hover:translate-x-0.5 text-left cursor-pointer"
                      >
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-semibold text-slate-900 truncate">{site.name}</div>
                        <div className="text-[10px] text-slate-500 font-mono">
                          {site.pct}% reached · ₹{site.spend}
                        </div>
                      </div>
                      <svg viewBox="0 0 64 22" className="w-16 h-5 shrink-0">
                        <path d={path} fill="none" stroke="#0D9488" strokeWidth="1.8" strokeLinecap="round" />
                      </svg>
                    </button>
                  );
                })
              )}
            </div>
          </div>

          {/* 3. Busiest Call Hours Heatmap */}
          <div className={CARD_CLS}>
            <div className="flex items-center justify-between mb-2">
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500 inline-flex items-center gap-1.5">
                <Clock className="w-3.5 h-3.5 text-teal-600" />
                Busy Hours
              </span>
              <span className="text-[10px] text-slate-500 font-mono">
                {hoverCell ? `${hoverCell.day} ${hoverCell.block}: ${hoverCell.count} calls` : 'Last 7d'}
              </span>
            </div>

            <div className="space-y-1.5 my-auto">
              <div className="grid grid-cols-6 gap-1 text-[9px] font-mono text-slate-400 text-center">
                <span />
                {heatmapData.blocks.map((b) => (
                  <span key={b.label}>{b.label}</span>
                ))}
              </div>
              {heatmapData.grid.map((row) => (
                <div key={row.day + row.label} className="grid grid-cols-6 gap-1 items-center">
                  <span className="text-[9px] font-mono text-slate-500">{row.day}</span>
                  {row.cells.map((cell) => {
                    const intensity = cell.count / heatmapData.maxCount;
                    const cls =
                      cell.count === 0
                        ? 'bg-slate-100'
                        : intensity > 0.7
                        ? 'bg-teal-600'
                        : intensity > 0.4
                        ? 'bg-teal-500/70'
                        : 'bg-teal-500/30';
                    return (
                      <button
                        key={cell.block}
                        type="button"
                        title={`${row.label} ${cell.block}: ${cell.count} calls`}
                        onMouseEnter={() => setHoverCell({ day: row.day, block: cell.block, count: cell.count })}
                        onMouseLeave={() => setHoverCell(null)}
                        onClick={() => setHoverCell({ day: row.day, block: cell.block, count: cell.count })}
                        className={`h-4 rounded-sm transition-transform hover:scale-105 cursor-pointer ${cls}`}
                        aria-label={`${row.label} ${cell.block}: ${cell.count} calls`}
                      />
                    );
                  })}
                </div>
              ))}
            </div>

            <div className="text-[11px] text-slate-400 text-right mt-2">
              Darker green = more calls placed
            </div>
          </div>
        </div>
      )}
    </section>
  );
};

export default BentoOverview;
