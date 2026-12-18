import React, { useMemo, useState } from 'react';
import {
  SlidersHorizontal,
  Search,
  Wallet,
  PhoneCall,
  MessageSquare,
  Users,
  IndianRupee,
  ArrowUpRight,
} from 'lucide-react';

const rupees = (n) => `₹${Number(n || 0).toFixed(2)}`;

function formatShortDay(dateStr) {
  if (!dateStr) return '';
  const d = new Date(`${dateStr}T00:00:00`);
  if (isNaN(d.getTime())) return String(dateStr).slice(5);
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short' });
}

function callCostInfo(call, voiceRate, smsRate) {
  const attempts = Array.isArray(call?.attempts_log) && call.attempts_log.length > 0 ? call.attempts_log : null;
  let billedMins = 0;
  if (attempts) {
    attempts.forEach((att) => {
      const sec = Number(att.duration_seconds ?? att.duration_sec ?? att.duration_s ?? att.duration ?? 0);
      if (sec > 0) billedMins += Math.ceil(sec / 60);
    });
  } else {
    const sec = Number(call?.duration_sec ?? call?.duration_seconds ?? call?.duration_s ?? call?.duration ?? 0);
    if (sec > 0) billedMins = Math.ceil(sec / 60);
  }
  const msgs = Number(call?.messages_sent ?? call?.sms_count ?? 0);
  const total = Math.round((billedMins * voiceRate + msgs * smsRate) * 100) / 100;
  return { billedMins, msgs, total };
}

function activityDot(status = '') {
  const st = String(status).toLowerCase();
  if (['completed', 'callback done', 'delivered'].includes(st)) {
    return { cls: 'text-emerald-700', dot: 'bg-emerald-500', label: status };
  }
  if (['retrying', 'callback scheduled', 'callback requested', 'in call', 'in queue', 'calling'].includes(st)) {
    return { cls: 'text-amber-700', dot: 'bg-amber-500', label: status };
  }
  return { cls: 'text-rose-700', dot: 'bg-rose-500', label: status || 'Unresolved' };
}

export const CostBentoSection = ({
  activeUsage,
  dynamicTimeframeStats,
  effectiveBalance,
  callLogs = [],
  rateInput,
  smsRateInput,
  hasAnyMessages,
  selectedTimeframe,
  customDate,
  onSelectTimeframe,
  onOpenBalanceEditor,
  onOpenRateEditor,
  onSelectCall,
}) => {
  const [activitySearch, setActivitySearch] = useState('');
  const [activityFilter, setActivityFilter] = useState('all'); // 'all' | 'completed' | 'retry' | 'billed'
  const [showAllActivities, setShowAllActivities] = useState(false);
  const [hoverDayIdx, setHoverDayIdx] = useState(null);

  const voiceRate = Number(rateInput || activeUsage?.rate || 3.5);
  const smsRate = Number(smsRateInput || 0.2);

  // 7-day stacked spend series from real activeUsage.days
  const spendBars = useMemo(() => {
    const days = (activeUsage?.days || []).slice(-7);
    return days.map((d) => {
      const voice = Number(d.voice_amount ?? d.amount ?? 0);
      const sms = Number(d.message_amount ?? 0);
      return {
        date: d.date,
        label: formatShortDay(d.date),
        short: formatShortDay(d.date).split(' ')[0],
        voice,
        sms,
        total: voice + sms,
        calls: d.calls || 0,
      };
    });
  }, [activeUsage?.days]);

  const maxSpendBar = Math.max(1, ...spendBars.map((b) => b.total));

  // Monthly spending limit breakdown from real checkpoint & period stats
  const limitStats = useMemo(() => {
    const checkpoint = Number(effectiveBalance?.checkpoint || 0);
    if (!checkpoint) return { hasCheckpoint: false };

    const spent = Math.max(0, Number(effectiveBalance?.spent || 0));
    const voice = Math.min(spent, Number(dynamicTimeframeStats?.voiceSpend || 0));
    const sms = Math.min(Math.max(0, spent - voice), Number(dynamicTimeframeStats?.messageSpend || 0));
    const other = Math.max(0, spent - voice - sms);

    return {
      hasCheckpoint: true,
      checkpoint,
      spent,
      voicePct: Math.min(100, (voice / checkpoint) * 100),
      smsPct: Math.min(100, (sms / checkpoint) * 100),
      otherPct: Math.min(100, (other / checkpoint) * 100),
      voice,
      sms,
      other,
    };
  }, [effectiveBalance, dynamicTimeframeStats]);

  // Real Recent Billed Activities from callLogs
  const filteredActivities = useMemo(() => {
    const q = activitySearch.trim().toLowerCase();
    return (callLogs || [])
      .map((call) => ({ call, cost: callCostInfo(call, voiceRate, smsRate) }))
      .filter(({ call, cost }) => {
        if (activityFilter === 'completed' && !['completed', 'callback done'].includes(String(call.status || '').toLowerCase())) {
          return false;
        }
        if (activityFilter === 'retry' && !['retrying', 'unanswered', 'busy', 'failed', 'callback missed', 'escalated'].includes(String(call.status || '').toLowerCase())) {
          return false;
        }
        if (activityFilter === 'billed' && cost.total <= 0) {
          return false;
        }
        if (!q) return true;
        return [call.call_id, call.farmer_name, call.call_type, call.status, call.district]
          .filter(Boolean)
          .some((v) => String(v).toLowerCase().includes(q));
      });
  }, [callLogs, voiceRate, smsRate, activitySearch, activityFilter]);

  const visibleActivities = showAllActivities ? filteredActivities.slice(0, 25) : filteredActivities.slice(0, 6);

  const periodWallets = [
    {
      id: 'today',
      label: 'Today',
      amount: activeUsage?.today?.amount ?? 0,
      meta: `${activeUsage?.today?.calls ?? 0} calls`,
    },
    {
      id: '7d',
      label: '7 Days',
      amount: activeUsage?.week?.amount ?? 0,
      meta: `${activeUsage?.week?.calls ?? 0} calls`,
    },
    {
      id: '14d',
      label: '14 Days',
      amount: activeUsage?.window?.amount ?? 0,
      meta: `${activeUsage?.window?.calls ?? 0} calls`,
    },
  ];

  const cardSurface = 'rounded-2xl border border-slate-200/80 bg-white shadow-2xs ui-card-hover p-3.5 sm:p-4';

  return (
    <div className="space-y-2.5 sm:space-y-3">
      {/* Row 1: Balance + 2x2 Matrix + Stacked Hatched Spend */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 sm:gap-3">
        {/* 1. Balance & Period Wallets */}
        <div className={`${cardSurface} lg:col-span-4 flex flex-col justify-between gap-3`}>
          <div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-500">
                {effectiveBalance?.remaining != null ? 'Sarvam Balance' : 'Operational Spend'}
              </span>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-slate-100 border border-slate-200/80 text-[10px] font-bold text-trust-navy">
                INR · {activeUsage?.isSimulated ? 'Local' : 'Live'}
              </span>
            </div>

            <div className="text-2xl sm:text-3xl font-black tracking-tight text-trust-navy font-mono tabular-nums mt-1.5">
              {effectiveBalance?.remaining != null
                ? rupees(effectiveBalance.remaining)
                : rupees(dynamicTimeframeStats?.operationalSpend)}
            </div>
            <p className="text-[11px] text-slate-500 mt-0.5">
              {effectiveBalance?.remaining != null
                ? `Remaining of ${rupees(effectiveBalance.checkpoint)} checkpoint`
                : `${dynamicTimeframeStats?.timeframeLabel || 'Last 14 Days'} total spend`}
            </p>
          </div>

          <div>
            <button
              type="button"
              onClick={onOpenBalanceEditor}
              className="ui-press w-full h-9 px-3 rounded-xl bg-trust-navy hover:bg-slate-800 text-white text-xs font-semibold inline-flex items-center justify-center gap-1.5 cursor-pointer shadow-2xs"
            >
              <Wallet className="w-3.5 h-3.5 text-emerald-300" />
              <span>{effectiveBalance?.remaining != null ? 'Update Balance' : 'Set Balance'}</span>
            </button>
          </div>

          <div className="pt-2 border-t border-slate-100 space-y-2">
            <div className="flex items-center justify-between text-[11px]">
              <span className="font-semibold text-slate-700">Periods</span>
              <span className="text-slate-400">Tap to switch view</span>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              {periodWallets.map((w) => {
                const isActive = selectedTimeframe === w.id && !customDate;
                return (
                  <button
                    key={w.id}
                    type="button"
                    onClick={() => onSelectTimeframe(w.id)}
                    className={`ui-press text-left p-2 rounded-xl border cursor-pointer ${
                      isActive
                        ? 'bg-emerald-50/75 border-teal-500 ring-1 ring-teal-500/25'
                        : 'bg-slate-50/75 border-slate-200/70 hover:bg-slate-100/90 hover:border-slate-300/80'
                    }`}
                  >
                    <div className="text-[10px] font-bold text-slate-500 uppercase">{w.label}</div>
                    <div className="text-xs sm:text-sm font-bold text-trust-navy font-mono tabular-nums mt-0.5 truncate">
                      {rupees(w.amount)}
                    </div>
                    <div className={`text-[10px] font-semibold mt-0.5 ${isActive ? 'text-teal-700' : 'text-slate-400'}`}>
                      {isActive ? 'Active' : w.meta}
                    </div>
                  </button>
                );
              })}
            </div>
          </div>
        </div>

        {/* 2. 2x2 Metrics Matrix */}
        <div className="lg:col-span-4 grid grid-cols-2 gap-2.5 sm:gap-3">
          {/* Highlighted Gradient Card */}
          <div className="ui-card-hover rounded-2xl p-3.5 sm:p-4 bg-gradient-to-br from-teal-500 via-emerald-500 to-trust-green text-white shadow-sm flex flex-col justify-between">
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-white/90">Total Spend</span>
              <span className="w-7 h-7 rounded-xl bg-white/20 flex items-center justify-center shrink-0">
                <IndianRupee className="w-3.5 h-3.5 text-white" />
              </span>
            </div>
            <div className="text-xl sm:text-2xl font-black font-mono tabular-nums my-2">
              {rupees(dynamicTimeframeStats?.operationalSpend)}
            </div>
            <div className="inline-flex items-center gap-1 text-[10px] font-semibold bg-white/20 px-2 py-0.5 rounded-lg self-start">
              <ArrowUpRight className="w-3 h-3" />
              <span>{dynamicTimeframeStats?.timeframeLabel || 'Window'}</span>
            </div>
          </div>

          <div className={`${cardSurface} flex flex-col justify-between`}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-500">Voice Airtime</span>
              <span className="w-7 h-7 rounded-xl bg-slate-100 text-teal-600 flex items-center justify-center shrink-0">
                <PhoneCall className="w-3.5 h-3.5" />
              </span>
            </div>
            <div className="text-xl sm:text-2xl font-black text-trust-navy font-mono tabular-nums my-2">
              {rupees(dynamicTimeframeStats?.voiceSpend)}
            </div>
            <div className="text-[11px] font-medium text-slate-500">
              {dynamicTimeframeStats?.totalBilledMins || 0} mins billed
            </div>
          </div>

          <div className={`${cardSurface} flex flex-col justify-between`}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-500">Messages</span>
              <span className="w-7 h-7 rounded-xl bg-slate-100 text-sky-600 flex items-center justify-center shrink-0">
                <MessageSquare className="w-3.5 h-3.5" />
              </span>
            </div>
            <div className="text-xl sm:text-2xl font-black text-trust-navy font-mono tabular-nums my-2">
              {rupees(dynamicTimeframeStats?.messageSpend)}
            </div>
            <div className="text-[11px] font-medium text-slate-500">
              {dynamicTimeframeStats?.totalMessages || 0} sent
            </div>
          </div>

          <div className={`${cardSurface} flex flex-col justify-between`}>
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-500">Farmer Reach</span>
              <span className="w-7 h-7 rounded-xl bg-slate-100 text-emerald-600 flex items-center justify-center shrink-0">
                <Users className="w-3.5 h-3.5" />
              </span>
            </div>
            <div className="text-xl sm:text-2xl font-black text-trust-navy font-mono tabular-nums my-2">
              {(dynamicTimeframeStats?.reachPct ?? 0).toFixed(0)}%
            </div>
            <div className="text-[11px] font-medium text-slate-500">
              {dynamicTimeframeStats?.reachedCount || 0} of {dynamicTimeframeStats?.targetedCount || 0} farmers
            </div>
          </div>
        </div>

        {/* 3. Stacked Hatched Spend Chart */}
        <div className={`${cardSurface} lg:col-span-4 flex flex-col justify-between`}>
          <div className="flex items-start justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-trust-navy">Daily Spend</h3>
              <p className="text-[11px] text-slate-400">
                {hoverDayIdx != null && spendBars[hoverDayIdx]
                  ? `${spendBars[hoverDayIdx].label}: Voice ${rupees(spendBars[hoverDayIdx].voice)}${spendBars[hoverDayIdx].sms > 0 ? ` · SMS ${rupees(spendBars[hoverDayIdx].sms)}` : ''}`
                  : 'Last 7 days voice & message spend'}
              </p>
            </div>
            <div className="flex items-center gap-2 text-[10px] text-slate-500 shrink-0">
              <span className="inline-flex items-center gap-1">
                <span className="w-2 h-2 rounded-xs bg-teal-500" /> Voice
              </span>
              {hasAnyMessages && (
                <span className="inline-flex items-center gap-1">
                  <span className="w-2 h-2 rounded-xs bg-slate-300 border border-slate-400" /> SMS
                </span>
              )}
            </div>
          </div>

          <div className="mt-3">
            <svg viewBox="0 0 210 118" className="w-full h-36 overflow-visible" aria-label="7 day stacked spend chart">
              <defs>
                <pattern id="cost-spend-hatch" width="6" height="6" patternTransform="rotate(45 0 0)" patternUnits="userSpaceOnUse">
                  <rect width="6" height="6" fill="rgba(20,184,166,0.16)" />
                  <line x1="0" y1="0" x2="0" y2="6" stroke="#0D9488" strokeWidth="2" />
                </pattern>
              </defs>
              {spendBars.length === 0 ? (
                <text x="105" y="60" textAnchor="middle" className="fill-slate-400 text-[10px]">
                  No daily spend records yet
                </text>
              ) : (
                spendBars.map((bar, idx) => {
                  const slot = 210 / spendBars.length;
                  const x = idx * slot + (slot - 16) / 2;
                  const hVoice = bar.voice > 0 ? Math.max(4, Math.round((bar.voice / maxSpendBar) * 86)) : 0;
                  const hSms = bar.sms > 0 ? Math.max(3, Math.round((bar.sms / maxSpendBar) * 86)) : 0;
                  return (
                    <g
                      key={bar.date || idx}
                      onMouseEnter={() => setHoverDayIdx(idx)}
                      onMouseLeave={() => setHoverDayIdx(null)}
                      onClick={() => setHoverDayIdx((cur) => (cur === idx ? null : idx))}
                      className="cursor-pointer"
                    >
                      <rect x={idx * slot} y={0} width={slot} height={102} fill="transparent" />
                      {hSms > 0 && (
                        <rect
                          x={x}
                          y={94 - hVoice - hSms}
                          width={16}
                          height={hSms}
                          rx="4"
                          fill="#CBD5E1"
                        />
                      )}
                      {hVoice > 0 && (
                        <rect
                          x={x}
                          y={94 - hVoice}
                          width={16}
                          height={hVoice}
                          rx="4"
                          fill="url(#cost-spend-hatch)"
                          stroke="#0D9488"
                          strokeWidth={hoverDayIdx === idx ? '1.5' : '0.8'}
                        />
                      )}
                      {hVoice === 0 && hSms === 0 && (
                        <rect x={x} y={90} width={16} height={4} rx="2" className="fill-slate-200" />
                      )}
                      <text x={x + 8} y={110} textAnchor="middle" className="fill-slate-400 text-[9px] font-mono">
                        {bar.short}
                      </text>
                    </g>
                  );
                })
              )}
            </svg>
          </div>
        </div>
      </div>

      {/* Row 2: Monthly Spending Limit + Recent Activities */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 sm:gap-3">
        {/* 4. Monthly Spending Limit & Rate Card */}
        <div className="lg:col-span-4 space-y-2.5 sm:space-y-3">
          <div className={cardSurface}>
            <div className="flex items-center justify-between gap-2 mb-2.5">
              <h3 className="text-xs sm:text-sm font-bold text-trust-navy">Monthly Spending Limit</h3>
              {!limitStats.hasCheckpoint && (
                <button
                  type="button"
                  onClick={onOpenBalanceEditor}
                  className="text-[11px] font-bold text-teal-700 hover:underline cursor-pointer"
                >
                  Set balance
                </button>
              )}
            </div>

            {limitStats.hasCheckpoint ? (
              <div className="space-y-2">
                <div
                  className="h-3.5 w-full rounded-full overflow-hidden border border-slate-200/80 flex"
                  style={{
                    backgroundImage:
                      'repeating-linear-gradient(135deg, #F1F5F9 0px, #F1F5F9 4px, #E2E8F0 4px, #E2E8F0 8px)',
                  }}
                  aria-label="Credit spending progress"
                >
                  {limitStats.voicePct > 0 && (
                    <div style={{ width: `${limitStats.voicePct}%` }} className="h-full bg-teal-500" title={`Voice: ${rupees(limitStats.voice)}`} />
                  )}
                  {limitStats.smsPct > 0 && (
                    <div style={{ width: `${limitStats.smsPct}%` }} className="h-full bg-sky-500" title={`Messages: ${rupees(limitStats.sms)}`} />
                  )}
                  {limitStats.otherPct > 0 && (
                    <div style={{ width: `${limitStats.otherPct}%` }} className="h-full bg-amber-400" title={`Other: ${rupees(limitStats.other)}`} />
                  )}
                </div>

                <div className="flex items-baseline justify-between text-xs font-mono">
                  <span className="font-bold text-trust-navy">
                    {rupees(limitStats.spent)} <span className="font-sans font-normal text-slate-400">spent out of</span>
                  </span>
                  <span className="font-bold text-slate-700">{rupees(limitStats.checkpoint)}</span>
                </div>

                <div className="flex flex-wrap items-center gap-3 pt-1 text-[10px] text-slate-500">
                  <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-teal-500" /> Voice</span>
                  <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-sky-500" /> Messages</span>
                  <span className="inline-flex items-center gap-1"><span className="w-2 h-2 rounded-full bg-amber-400" /> Other</span>
                </div>
              </div>
            ) : (
              <div className="space-y-2">
                <div
                  className="h-3.5 w-full rounded-full border border-slate-200/80"
                  style={{
                    backgroundImage:
                      'repeating-linear-gradient(135deg, #F8FAFC 0px, #F8FAFC 4px, #E2E8F0 4px, #E2E8F0 8px)',
                  }}
                />
                <p className="text-[11px] text-slate-500">
                  Save your Sarvam Credits Left checkpoint to track spending against limit.
                </p>
              </div>
            )}
          </div>

          <div className={cardSurface}>
            <div className="flex items-center justify-between gap-2 mb-2">
              <span className="text-xs sm:text-sm font-bold text-trust-navy">Billing Rates</span>
              <button
                type="button"
                onClick={onOpenRateEditor}
                className="text-[11px] font-semibold text-teal-700 hover:underline cursor-pointer"
              >
                Edit rates
              </button>
            </div>
            <div className="grid grid-cols-3 gap-1.5 text-center">
              <div className="p-2 rounded-xl bg-slate-50 border border-slate-200/60">
                <div className="text-[10px] text-slate-400 font-semibold">Voice</div>
                <div className="text-xs font-bold text-trust-navy font-mono mt-0.5">₹{voiceRate.toFixed(2)}/m</div>
              </div>
              <div className="p-2 rounded-xl bg-slate-50 border border-slate-200/60">
                <div className="text-[10px] text-slate-400 font-semibold">SMS</div>
                <div className="text-xs font-bold text-trust-navy font-mono mt-0.5">₹{smsRate.toFixed(2)}</div>
              </div>
              <div className="p-2 rounded-xl bg-slate-50 border border-slate-200/60">
                <div className="text-[10px] text-slate-400 font-semibold">Rental</div>
                <div className="text-xs font-bold text-trust-navy font-mono mt-0.5">₹59/mo</div>
              </div>
            </div>
          </div>
        </div>

        {/* 5. Recent Billed Activities Table */}
        <div className={`${cardSurface} lg:col-span-8 flex flex-col`}>
          <div className="flex flex-wrap items-center justify-between gap-2 pb-3 border-b border-slate-100">
            <h3 className="text-sm font-bold text-trust-navy">Recent Activities</h3>
            <div className="flex items-center gap-1.5 flex-1 sm:flex-none justify-end">
              <div className="relative flex-1 sm:w-44 min-w-[120px]">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={activitySearch}
                  onChange={(e) => setActivitySearch(e.target.value)}
                  placeholder="Search call or farmer..."
                  className="w-full h-8 pl-8 pr-2 rounded-xl bg-slate-50 border border-slate-200/80 text-xs text-trust-navy placeholder-slate-400 focus:outline-hidden focus:bg-white focus:border-teal-500"
                />
              </div>
              <div className="inline-flex items-center gap-1 px-2 h-8 rounded-xl bg-slate-50 border border-slate-200/80 text-xs">
                <SlidersHorizontal className="w-3 h-3 text-slate-400 shrink-0" />
                <select
                  aria-label="Filter recent activities"
                  value={activityFilter}
                  onChange={(e) => setActivityFilter(e.target.value)}
                  className="bg-transparent text-xs font-semibold text-trust-navy focus:outline-hidden cursor-pointer"
                >
                  <option value="all">All</option>
                  <option value="completed">Completed</option>
                  <option value="retry">Retry / Issue</option>
                  <option value="billed">Billed &gt; ₹0</option>
                </select>
              </div>
            </div>
          </div>

          {visibleActivities.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-400">
              No matching call activities found.
            </div>
          ) : (
            <>
              {/* Mobile Compact Cards */}
              <div className="md:hidden divide-y divide-slate-100">
                {visibleActivities.map(({ call, cost }) => {
                  const st = activityDot(call.status);
                  return (
                    <button
                      key={`mob-act-${call.call_id}`}
                      type="button"
                      onClick={() => onSelectCall?.(call)}
                      className="w-full py-2.5 flex items-center justify-between gap-2 text-left cursor-pointer active:bg-slate-50"
                    >
                      <div className="min-w-0">
                        <div className="text-xs font-semibold text-trust-navy truncate">
                          {call.farmer_name || call.call_id}
                        </div>
                        <div className="text-[10px] text-slate-400 truncate mt-0.5">
                          {call.call_type || 'Weather Call'} · {call.displayDateTime || call.call_timestamp || '—'}
                        </div>
                      </div>
                      <div className="text-right shrink-0">
                        <div className="text-xs font-bold font-mono text-trust-navy">{rupees(cost.total)}</div>
                        <div className={`text-[10px] font-semibold inline-flex items-center gap-1 ${st.cls}`}>
                          <span className={`w-1.5 h-1.5 rounded-full ${st.dot}`} />
                          {st.label}
                        </div>
                      </div>
                    </button>
                  );
                })}
              </div>

              {/* Desktop Table */}
              <div className="hidden md:block overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-[11px] font-semibold text-slate-400 border-b border-slate-100">
                    <tr>
                      <th className="py-2.5 pr-3">Call ID</th>
                      <th className="py-2.5 px-2">Farmer &amp; Activity</th>
                      <th className="py-2.5 px-2">Cost</th>
                      <th className="py-2.5 px-2">Status</th>
                      <th className="py-2.5 pl-2 text-right">Date</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {visibleActivities.map(({ call, cost }) => {
                      const st = activityDot(call.status);
                      return (
                        <tr
                          key={call.call_id}
                          onClick={() => onSelectCall?.(call)}
                          className="hover:bg-slate-50/80 transition-colors cursor-pointer"
                        >
                          <td className="py-2.5 pr-3 font-mono text-[11px] text-slate-500 whitespace-nowrap">
                            {call.call_id}
                          </td>
                          <td className="py-2.5 px-2 font-semibold text-trust-navy">
                            {call.farmer_name || 'Farmer'}
                            <span className="ml-1.5 text-[10px] font-normal text-slate-400">
                              {call.call_type || 'Weather'}
                            </span>
                          </td>
                          <td className="py-2.5 px-2 font-mono font-bold text-trust-navy whitespace-nowrap">
                            {rupees(cost.total)}
                            {cost.billedMins > 0 && (
                              <span className="ml-1 text-[10px] font-normal text-slate-400">({cost.billedMins}m)</span>
                            )}
                          </td>
                          <td className="py-2.5 px-2 whitespace-nowrap">
                            <span className={`inline-flex items-center gap-1.5 font-semibold text-[11px] ${st.cls}`}>
                              <span className={`w-1.5 h-1.5 rounded-full ${st.dot}`} />
                              {st.label}
                            </span>
                          </td>
                          <td className="py-2.5 pl-2 text-right text-[11px] text-slate-400 whitespace-nowrap">
                            {call.displayDateTime || call.call_timestamp || '—'}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {filteredActivities.length > 6 && (
                <div className="pt-2 mt-1 border-t border-slate-100 text-center">
                  <button
                    type="button"
                    onClick={() => setShowAllActivities((s) => !s)}
                    className="text-[11px] font-semibold text-teal-700 hover:underline cursor-pointer"
                  >
                    {showAllActivities ? 'Show fewer activities' : `View all ${filteredActivities.length} activities`}
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};
