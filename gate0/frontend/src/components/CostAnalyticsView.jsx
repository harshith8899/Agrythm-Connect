import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { RefreshCw, AlertTriangle, Info, PieChart, Table, BarChart3, X, Wallet } from 'lucide-react';
import { getUsage, saveUsageRate, saveSarvamBalance, didFarmerPickUpAndTalk } from '../utils';
import { RealTimeCostChart } from './RealTimeCostChart';
import { DonutAnalyticsGrid } from './DonutAnalyticsGrid';
import { BentoOverview } from './BentoOverview';
import { CostBentoSection } from './CostBentoSection';

const rupees = (n) => `₹${Number(n || 0).toFixed(2)}`;

const pad2 = (n) => String(n).padStart(2, '0');
const localDateKey = (d) => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;

function getCallDateKey(call) {
  if (!call) return '';
  const raw = call.call_date || call.date || call.Date || call.call_timestamp || call.created_at || '';
  const str = String(raw).trim();
  if (!str) return '';
  const m = str.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (m) return `${m[1]}-${m[2]}-${m[3]}`;
  const m2 = str.match(/^(\d{1,2})[/-](\d{1,2})[/-](\d{4})/);
  if (m2) return `${m2[3]}-${m2[2].padStart(2, '0')}-${m2[1].padStart(2, '0')}`;
  const parsed = new Date(str);
  if (!isNaN(parsed.getTime())) return localDateKey(parsed);
  return '';
}

function getFarmerIdentifier(call) {
  if (!call) return '';
  return String(
    call.farmer_id ||
    call.phone_number ||
    call.phone ||
    call.farmer_name ||
    call.Farmer_Name ||
    call.name ||
    call.call_id ||
    ''
  ).trim();
}

/**
 * Helper to compute exact attempt count, connected status, and billed minutes (Rules 5A & 6A)
 * - Sums all attempts in attempts_log when available
 * - Uses Math.ceil(sec / 60) ONLY when sec > 0 (0s calls = 0 billed minutes)
 */
function getCallAttemptMetrics(call) {
  if (!call) return { attemptCount: 0, billedMins: 0, isConnected: false };
  const attempts = Array.isArray(call.attempts_log) && call.attempts_log.length > 0 ? call.attempts_log : null;
  if (attempts) {
    let billedMins = 0;
    let anyConnected = false;
    attempts.forEach((att) => {
      const sec = Number(att.duration_seconds ?? att.duration_sec ?? att.duration_s ?? att.duration ?? 0);
      if (sec > 0) {
        billedMins += Math.ceil(sec / 60);
        anyConnected = true;
      } else if (['answered', 'completed', 'delivered', 'connected', 'weather delivered'].includes(String(att.status || '').toLowerCase())) {
        anyConnected = true;
      }
    });
    return {
      attemptCount: attempts.length,
      billedMins,
      isConnected: anyConnected || didFarmerPickUpAndTalk(call),
    };
  }

  const sec = Number(call.duration_sec ?? call.duration_seconds ?? call.duration_s ?? call.duration ?? 0);
  const isConnected =
    didFarmerPickUpAndTalk(call) ||
    ['completed', 'delivered', 'connected', 'answered', 'weather delivered'].includes(
      String(call.call_status || call.status || call.disposition || '').toLowerCase()
    ) ||
    sec > 0;

  return {
    attemptCount: Math.max(1, Number(call.retry_count || 0) + 1),
    billedMins: sec > 0 ? Math.ceil(sec / 60) : 0,
    isConnected,
  };
}

function generateSimulatedUsage(callLogs = [], rate = 3.5, messageRate = 0.2) {
  const dayMap = {};
  const today = new Date();

  for (let i = 13; i >= 0; i--) {
    const d = new Date(today);
    d.setDate(d.getDate() - i);
    const key = localDateKey(d);
    dayMap[key] = {
      date: key,
      calls: 0,
      total_attempts: 0,
      connected: 0,
      billed_minutes: 0,
      voice_amount: 0,
      messages_sent: 0,
      message_amount: 0,
      amount: 0,
      targetedSet: new Set(),
      reachedSet: new Set(),
      farmerAttemptsMap: new Map(),
      farmers_targeted: 0,
      farmers_reached: 0,
      retries: 0,
    };
  }

  // Include test calls (Rule 4)
  (callLogs || []).forEach((call) => {
    const dateKey = getCallDateKey(call);
    if (!dateKey) return;

    if (!dayMap[dateKey]) {
      dayMap[dateKey] = {
        date: dateKey,
        calls: 0,
        total_attempts: 0,
        connected: 0,
        billed_minutes: 0,
        voice_amount: 0,
        messages_sent: 0,
        message_amount: 0,
        amount: 0,
        targetedSet: new Set(),
        reachedSet: new Set(),
        farmerAttemptsMap: new Map(),
        farmers_targeted: 0,
        farmers_reached: 0,
        retries: 0,
      };
    }

    const day = dayMap[dateKey];
    const { attemptCount, billedMins, isConnected } = getCallAttemptMetrics(call);

    day.total_attempts += attemptCount;
    day.calls += attemptCount;
    day.billed_minutes += billedMins;

    const msgs = Number(call.messages_sent ?? call.sms_count ?? 0);
    day.messages_sent += msgs;

    const farmerId = getFarmerIdentifier(call) || `call-${day.total_attempts}`;
    day.targetedSet.add(farmerId);
    day.farmerAttemptsMap.set(farmerId, (day.farmerAttemptsMap.get(farmerId) || 0) + attemptCount);

    if (isConnected) {
      day.connected += 1;
      day.reachedSet.add(farmerId);
    }
  });

  Object.values(dayMap).forEach((day) => {
    day.farmers_targeted = day.targetedSet.size > 0 ? day.targetedSet.size : (day.calls > 0 ? 1 : 0);
    day.farmers_reached = Math.min(day.reachedSet.size, day.farmers_targeted);

    // Rule 7: Same-day retries counted per farmer on that specific day
    let dayRetries = 0;
    day.farmerAttemptsMap.forEach((cnt) => {
      if (cnt > 1) dayRetries += cnt - 1;
    });
    day.retries = dayRetries;

    day.voice_amount = Math.round(day.billed_minutes * rate * 100) / 100;
    day.message_amount = Math.round(day.messages_sent * messageRate * 100) / 100;
    day.amount = Math.round((day.voice_amount + day.message_amount) * 100) / 100;

    delete day.targetedSet;
    delete day.reachedSet;
    delete day.farmerAttemptsMap;
  });

  const sortedDescending = Object.values(dayMap).sort((a, b) => b.date.localeCompare(a.date));
  const days = sortedDescending.slice(0, 14);

  const todayStr = localDateKey(today);
  const todayTotals = dayMap[todayStr] || {
    calls: 0,
    total_attempts: 0,
    connected: 0,
    billed_minutes: 0,
    voice_amount: 0,
    messages_sent: 0,
    message_amount: 0,
    amount: 0,
    farmers_targeted: 0,
    farmers_reached: 0,
    retries: 0,
  };

  const weekStart = new Date(today);
  weekStart.setDate(weekStart.getDate() - 6);
  const weekStartKey = localDateKey(weekStart);
  const weekCalls = days.filter((d) => d.date >= weekStartKey);

  const weekLogs = (callLogs || []).filter((c) => {
    const k = getCallDateKey(c);
    return k && k >= weekStartKey && k <= todayStr;
  });
  const weekTargetedSet = new Set(weekLogs.map(getFarmerIdentifier).filter(Boolean));
  const weekReachedSet = new Set(
    weekLogs.filter((c) => getCallAttemptMetrics(c).isConnected).map(getFarmerIdentifier).filter(Boolean)
  );

  const windowLogs = (callLogs || []).filter((c) => {
    const k = getCallDateKey(c);
    const d14 = new Date(today);
    d14.setDate(d14.getDate() - 13);
    return k && k >= localDateKey(d14) && k <= todayStr;
  });
  const windowTargetedSet = new Set(windowLogs.map(getFarmerIdentifier).filter(Boolean));
  const windowReachedSet = new Set(
    windowLogs.filter((c) => getCallAttemptMetrics(c).isConnected).map(getFarmerIdentifier).filter(Boolean)
  );

  const weekTotalAttempts = weekCalls.reduce((s, d) => s + (d.total_attempts || d.calls), 0);
  const weekTargeted = weekTargetedSet.size || (weekTotalAttempts > 0 ? 1 : 0);
  const weekReached = Math.min(weekReachedSet.size, weekTargeted);

  const weekTotals = {
    calls: weekCalls.reduce((s, d) => s + d.calls, 0),
    total_attempts: weekTotalAttempts,
    connected: weekCalls.reduce((s, d) => s + d.connected, 0),
    farmers_targeted: weekTargeted,
    farmers_reached: weekReached,
    retries: weekCalls.reduce((s, d) => s + (d.retries || 0), 0),
    billed_minutes: weekCalls.reduce((s, d) => s + d.billed_minutes, 0),
    voice_amount: Math.round(weekCalls.reduce((s, d) => s + (d.voice_amount || 0), 0) * 100) / 100,
    messages_sent: weekCalls.reduce((s, d) => s + (d.messages_sent || 0), 0),
    message_amount: Math.round(weekCalls.reduce((s, d) => s + (d.message_amount || 0), 0) * 100) / 100,
    amount: Math.round(weekCalls.reduce((s, d) => s + d.amount, 0) * 100) / 100,
  };

  const windowTotalAttempts = days.reduce((s, d) => s + (d.total_attempts || d.calls), 0);
  const windowTargeted = windowTargetedSet.size || (windowTotalAttempts > 0 ? 1 : 0);
  const windowReached = Math.min(windowReachedSet.size, windowTargeted);

  const windowTotals = {
    calls: days.reduce((s, d) => s + d.calls, 0),
    total_attempts: windowTotalAttempts,
    connected: days.reduce((s, d) => s + d.connected, 0),
    farmers_targeted: windowTargeted,
    farmers_reached: windowReached,
    retries: days.reduce((s, d) => s + (d.retries || 0), 0),
    billed_minutes: days.reduce((s, d) => s + d.billed_minutes, 0),
    voice_amount: Math.round(days.reduce((s, d) => s + (d.voice_amount || 0), 0) * 100) / 100,
    messages_sent: days.reduce((s, d) => s + (d.messages_sent || 0), 0),
    message_amount: Math.round(days.reduce((s, d) => s + (d.message_amount || 0), 0) * 100) / 100,
    number_rental: 59.0,
    amount: Math.round((days.reduce((s, d) => s + d.amount, 0) + 59.0) * 100) / 100,
  };

  return {
    configured: false,
    isSimulated: true,
    error: '',
    exhausted: false,
    today: todayTotals,
    week: weekTotals,
    window: windowTotals,
    window_days: 14,
    days,
    rate,
    messageRate,
    currency: 'INR',
    note: 'Simulated usage calculated from local farmer call history records at the configured rate.',
  };
}

function formatDayLabel(dateStr) {
  if (!dateStr) return '';
  const parts = dateStr.split('-');
  if (parts.length === 3) {
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const month = months[parseInt(parts[1], 10) - 1] || parts[1];
    const day = parseInt(parts[2], 10);
    return `${day} ${month}`;
  }
  return dateStr;
}

function formatFullDate(dateStr) {
  if (!dateStr) return '';
  const parts = dateStr.split('-');
  if (parts.length === 3) {
    const d = new Date(parseInt(parts[0], 10), parseInt(parts[1], 10) - 1, parseInt(parts[2], 10));
    if (!isNaN(d.getTime())) {
      return d.toLocaleDateString('en-IN', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
    }
  }
  return dateStr;
}

export const InteractiveUsageChart = ({
  days = [],
  rate = 3.5,
  messageRate = 0.2,
  isSimulated = false,
  callLogs = [],
  timeframe = 'today',
  onTimeframeChange,
  customDate = '',
  onCustomDateChange,
  authoritativeStats = null,
}) => {
  const [chartView, setChartView] = useState('breakdown');
  const [dailyMetric, setDailyMetric] = useState('reach');
  const [hoveredIdx, setHoveredIdx] = useState(null);

  const callsByDate = useMemo(() => {
    const map = new Map();
    (callLogs || []).forEach((c) => {
      const k = getCallDateKey(c);
      if (!k) return;
      if (!map.has(k)) {
        map.set(k, {
          targeted: new Set(),
          reached: new Set(),
          farmerAttempts: new Map(),
          totalCalls: 0,
          billedMinutes: 0,
          messagesSent: 0,
        });
      }
      const entry = map.get(k);
      const { attemptCount, billedMins, isConnected } = getCallAttemptMetrics(c);
      entry.totalCalls += attemptCount;
      entry.billedMinutes += billedMins;
      entry.messagesSent += Number(c.messages_sent ?? c.sms_count ?? 0);

      const fid = getFarmerIdentifier(c) || `call-${entry.totalCalls}`;
      entry.targeted.add(fid);
      entry.farmerAttempts.set(fid, (entry.farmerAttempts.get(fid) || 0) + attemptCount);

      if (isConnected) {
        entry.reached.add(fid);
      }
    });
    return map;
  }, [callLogs]);

  const chronologicalDays = useMemo(() => {
    if (!days || !days.length) return [];
    return [...days]
      .sort((a, b) => a.date.localeCompare(b.date))
      .map((d) => {
        const logData = callsByDate.get(d.date);
        let targeted = d.farmers_targeted;
        let reached = d.farmers_reached;
        let retries = d.retries;

        if (logData && logData.targeted.size > 0) {
          targeted = logData.targeted.size;
          reached = logData.reached.size;
          let dayRetries = 0;
          logData.farmerAttempts.forEach((cnt) => {
            if (cnt > 1) dayRetries += cnt - 1;
          });
          retries = dayRetries;
        } else if (targeted === undefined || targeted === null) {
          targeted = d.calls > 0 ? 1 : 0;
          reached = d.connected > 0 ? Math.min(d.connected, targeted) : 0;
          retries = Math.max(0, (d.total_attempts || d.calls || 0) - targeted);
        }

        reached = Math.min(Number(reached || 0), Number(targeted || 0));
        const totalAttempts = d.total_attempts || d.calls || (logData ? logData.totalCalls : 0);
        const msgs = Number(d.messages_sent ?? (logData ? logData.messagesSent : 0));
        const billedMinutes = d.billed_minutes !== undefined && d.billed_minutes > 0
          ? d.billed_minutes
          : (logData ? logData.billedMinutes : (d.billed_minutes || 0));

        const voiceSpend = d.voice_amount !== undefined && d.voice_amount > 0
          ? d.voice_amount
          : Math.round(billedMinutes * rate * 100) / 100;
        const smsSpend = d.message_amount !== undefined ? d.message_amount : Math.round(msgs * messageRate * 100) / 100;
        const totalAmount = !isSimulated && d.amount !== undefined && d.amount > 0
          ? Math.round((d.amount + (d.message_amount === undefined ? smsSpend : 0)) * 100) / 100
          : Math.round((voiceSpend + smsSpend) * 100) / 100;

        return {
          ...d,
          total_attempts: totalAttempts,
          billed_minutes: billedMinutes,
          farmers_targeted: targeted,
          farmers_reached: reached,
          retries: retries ?? 0,
          messages_sent: msgs,
          voice_amount: voiceSpend,
          message_amount: smsSpend,
          amount: totalAmount,
        };
      });
  }, [days, callsByDate, rate, messageRate, isSimulated]);

  const hasTableMessages = useMemo(() => {
    return chronologicalDays.some((d) => Number(d.messages_sent || 0) > 0);
  }, [chronologicalDays]);

  const tableDays = useMemo(() => {
    return [...chronologicalDays].reverse();
  }, [chronologicalDays]);

  const n = chronologicalDays.length;
  const svgWidth = 660;
  const svgHeight = 220;
  const padLeft = 40;
  const padRight = 16;
  const padTop = 26;
  const padBottom = 34;
  const chartW = svgWidth - padLeft - padRight;
  const chartH = svgHeight - padTop - padBottom;

  const maxFarmers = useMemo(() => {
    return Math.max(...chronologicalDays.map((d) => d.farmers_targeted ?? (d.calls > 0 ? 1 : 0)), 4);
  }, [chronologicalDays]);
  const yMaxFarmers = Math.ceil(maxFarmers * 1.15);

  const maxAmount = useMemo(() => {
    return Math.max(...chronologicalDays.map((d) => d.amount || 0), 10);
  }, [chronologicalDays]);
  const yMaxAmount = Math.ceil(maxAmount * 1.2);

  const avgAmount = useMemo(() => {
    if (!chronologicalDays.length) return 0;
    const sum = chronologicalDays.reduce((acc, d) => acc + Number(d.amount || 0), 0);
    return sum / chronologicalDays.length;
  }, [chronologicalDays]);
  const avgY = padTop + chartH - (avgAmount / (yMaxAmount || 1)) * chartH;

  const slotW = chartW / (n || 1);

  const costPoints = chronologicalDays.map((d, i) => {
    const x = padLeft + i * slotW + slotW / 2;
    const y = padTop + chartH - ((d.amount || 0) / (yMaxAmount || 1)) * chartH;
    return { x, y, day: d, i };
  });

  const areaPath =
    costPoints.length > 0
      ? `M ${costPoints[0].x} ${padTop + chartH} L ${costPoints.map((p) => `${p.x} ${p.y}`).join(' L ')} L ${costPoints[costPoints.length - 1].x} ${padTop + chartH} Z`
      : '';

  const linePath = costPoints.length > 0 ? `M ${costPoints.map((p) => `${p.x} ${p.y}`).join(' L ')}` : '';
  const hoveredDay = hoveredIdx !== null ? chronologicalDays[hoveredIdx] : null;

  return (
    <div className="bg-white border border-slate-200/80 rounded-2xl p-4 sm:p-5 space-y-4 shadow-2xs">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-slate-100">
        <div className="flex flex-wrap items-center gap-2">
          {chartView === 'realtime' && (
            <span className="relative flex h-2.5 w-2.5">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-2.5 w-2.5 bg-emerald-500"></span>
            </span>
          )}
          <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
            {chartView === 'breakdown'
              ? 'Cost & Call Breakdown'
              : chartView === 'realtime'
              ? 'Intraday Activity (₹)'
              : chartView === 'daily'
              ? dailyMetric === 'reach'
                ? 'Daily Farmer Reach & Coverage'
                : 'Daily Spend Trend (₹)'
              : 'Daily Telemetry Table'}
          </h3>
          {chartView !== 'realtime' && chartView !== 'breakdown' && (
            <span className="text-[11px] font-medium text-slate-400">(last {n} days)</span>
          )}
          {isSimulated && (
            <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold bg-amber-50 text-amber-700 border border-amber-200">
              Simulated Data
            </span>
          )}
        </div>

        <div className="grid grid-cols-4 sm:inline-flex w-full sm:w-auto p-1 rounded-xl bg-slate-200/70 sm:bg-slate-100 sm:border sm:border-slate-200/60 self-start sm:self-auto gap-1">
          <button
            type="button"
            onClick={() => {
              setChartView('breakdown');
              setHoveredIdx(null);
            }}
            className={`h-8 sm:h-9 px-2 sm:px-3.5 rounded-lg sm:rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1 sm:gap-1.5 text-[11px] sm:text-xs font-semibold transition-all cursor-pointer ${ chartView === 'breakdown' ? 'bg-white text-trust-navy shadow-2xs sm:border sm:border-slate-200/50' : 'text-slate-600 sm:text-slate-500 hover:text-slate-800' }`}
          >
            <PieChart className="hidden sm:inline w-3.5 h-3.5 text-trust-green" />
            Breakdown
          </button>
          <button
            type="button"
            onClick={() => {
              setChartView('realtime');
              setHoveredIdx(null);
            }}
            className={`h-8 sm:h-9 px-2 sm:px-3.5 rounded-lg sm:rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1 sm:gap-1.5 text-[11px] sm:text-xs font-semibold transition-all cursor-pointer ${ chartView === 'realtime' ? 'bg-white text-trust-navy shadow-2xs sm:border sm:border-slate-200/50' : 'text-slate-600 sm:text-slate-500 hover:text-slate-800' }`}
          >
            <span className="hidden sm:inline-flex relative h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
              <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
            </span>
            <span className="sm:hidden">Intraday</span>
            <span className="hidden sm:inline">Intraday Activity</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setChartView('daily');
              setHoveredIdx(null);
            }}
            className={`h-8 sm:h-9 px-2 sm:px-3.5 rounded-lg sm:rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1 sm:gap-1.5 text-[11px] sm:text-xs font-semibold transition-all cursor-pointer ${ chartView === 'daily' ? 'bg-white text-trust-navy shadow-2xs sm:border sm:border-slate-200/50' : 'text-slate-600 sm:text-slate-500 hover:text-slate-800' }`}
          >
            <BarChart3 className="hidden sm:inline w-3.5 h-3.5 text-slate-600" />
            <span className="sm:hidden">Trends</span>
            <span className="hidden sm:inline">Daily Trends</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setChartView('table');
              setHoveredIdx(null);
            }}
            className={`h-8 sm:h-9 px-2 sm:px-3.5 rounded-lg sm:rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1 sm:gap-1.5 text-[11px] sm:text-xs font-semibold transition-all cursor-pointer ${ chartView === 'table' ? 'bg-white text-trust-navy shadow-2xs sm:border sm:border-slate-200/50' : 'text-slate-600 sm:text-slate-500 hover:text-slate-800' }`}
          >
            <Table className="hidden sm:inline w-3.5 h-3.5" />
            <span className="sm:hidden">Table</span>
            <span className="hidden sm:inline">Daily Table</span>
          </button>
        </div>
      </div>

      {chartView === 'breakdown' && (
        <DonutAnalyticsGrid
          callLogs={callLogs}
          rate={rate}
          messageRate={messageRate}
          embedded={true}
          dayFilter={timeframe}
          onDayFilterChange={onTimeframeChange}
          customDate={customDate}
          onCustomDateChange={onCustomDateChange}
          authoritativeSpend={authoritativeStats?.operationalSpend}
          authoritativeVoiceSpend={authoritativeStats?.voiceSpend}
          authoritativeBilledMins={authoritativeStats?.totalBilledMins}
          authoritativeAttempts={authoritativeStats?.dialAttempts}
        />
      )}

      {chartView === 'realtime' && (
        <RealTimeCostChart
          callLogs={callLogs}
          rate={rate}
          messageRate={messageRate}
          isLive={true}
          embedded={true}
        />
      )}

      {chartView === 'table' && (
        <div>
          {n === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400 bg-slate-50 rounded-xl border border-slate-100">
              No daily call records found in this window.
            </div>
          ) : (
            <>
              {/* Mobile Cards */}
              <div className="md:hidden space-y-2.5">
                {tableDays.map((day) => {
                  const targeted = day.farmers_targeted ?? (day.calls > 0 ? 1 : 0);
                  const reached = Math.min(day.farmers_reached ?? 0, targeted);
                  const reachPct = targeted > 0 ? Math.round((reached / targeted) * 100) : 0;
                  const msgs = Number(day.messages_sent || 0);
                  return (
                    <div key={`m-${day.date}`} className="p-3.5 rounded-xl border border-slate-200/80 bg-slate-50/60 space-y-2 text-xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-slate-900">{formatDayLabel(day.date)}</span>
                        <span className="font-mono font-bold text-slate-900">{rupees(day.amount)}</span>
                      </div>
                      <div className="grid grid-cols-3 gap-2 text-[11px] bg-white rounded-lg p-2 border border-slate-100">
                        <div>
                          <div className="text-slate-400">Reach</div>
                          <div className="font-mono font-bold text-trust-green">{reached}/{targeted} ({reachPct}%)</div>
                        </div>
                        <div>
                          <div className="text-slate-400">Attempts</div>
                          <div className="font-mono font-semibold text-slate-700">
                            {day.total_attempts || day.calls}
                            {day.retries > 0 && <span className="text-amber-600"> (+{day.retries})</span>}
                          </div>
                        </div>
                        <div>
                          <div className="text-slate-400">Minutes</div>
                          <div className="font-mono font-semibold text-slate-700">{day.billed_minutes}m</div>
                        </div>
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-600">
                        <span>Voice: <b className="font-mono">{rupees(day.voice_amount)}</b></span>
                        {hasTableMessages && (
                          <span className="text-sky-700">
                            SMS: <b className="font-mono">{msgs > 0 ? `${msgs} (${rupees(day.message_amount)})` : '—'}</b>
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>

              {/* Desktop Table */}
              <div className="hidden md:block overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left text-[10px] uppercase tracking-wider text-slate-400 border-b border-slate-100">
                      <th className="py-2.5 pr-4">Date</th>
                      <th className="py-2.5 pr-4">Farmers Targeted</th>
                      <th className="py-2.5 pr-4">Farmers Reached</th>
                      <th className="py-2.5 pr-4">Farmer Reach %</th>
                      <th className="py-2.5 pr-4">Dial Attempts (Same-Day Retries)</th>
                      {hasTableMessages && <th className="py-2.5 pr-4">Messages Sent</th>}
                      <th className="py-2.5 pr-4">Billed Minutes</th>
                      <th className="py-2.5 pr-4">Voice AI Spend</th>
                      {hasTableMessages && <th className="py-2.5 pr-4">SMS Spend</th>}
                      <th className="py-2.5">Total Spend</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {tableDays.map((day) => {
                      const targeted = day.farmers_targeted ?? (day.calls > 0 ? 1 : 0);
                      const reached = Math.min(day.farmers_reached ?? 0, targeted);
                      const reachPct = targeted > 0 ? Math.round((reached / targeted) * 100) : 0;
                      const msgs = Number(day.messages_sent || 0);
                      const voiceSpend = day.voice_amount;
                      const smsSpend = day.message_amount;
                      return (
                        <tr key={day.date} className="hover:bg-slate-50/70 transition-colors">
                          <td className="py-2.5 pr-4 font-medium text-slate-700">{formatDayLabel(day.date)}</td>
                          <td className="py-2.5 pr-4 font-mono font-medium text-slate-800">{targeted}</td>
                          <td className="py-2.5 pr-4 font-mono text-trust-green font-semibold">{reached}</td>
                          <td className="py-2.5 pr-4 font-mono text-slate-700 font-bold">{reachPct}%</td>
                          <td className="py-2.5 pr-4 font-mono text-slate-500">
                            {day.total_attempts || day.calls}
                            {day.retries > 0 && (
                              <span className="text-[10px] text-amber-600 font-semibold ml-1">({day.retries} retries)</span>
                            )}
                          </td>
                          {hasTableMessages && (
                            <td className="py-2.5 pr-4 font-mono text-sky-700 font-medium">
                              {msgs > 0 ? `${msgs} sent` : '—'}
                            </td>
                          )}
                          <td className="py-2.5 pr-4 font-mono">{day.billed_minutes}m</td>
                          <td className="py-2.5 pr-4 font-mono font-medium text-slate-700">{rupees(voiceSpend)}</td>
                          {hasTableMessages && (
                            <td className="py-2.5 pr-4 font-mono font-medium text-sky-800">
                              {msgs > 0 ? rupees(smsSpend) : '—'}
                            </td>
                          )}
                          <td className="py-2.5 font-mono font-bold text-slate-900">{rupees(day.amount)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {chartView === 'daily' && (
        <>
          {n === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400 bg-slate-50 rounded-xl border border-slate-100">
              No daily call telemetry available to chart.
            </div>
          ) : (
            <div className="space-y-2.5">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                <span className="text-[11px] text-slate-500 font-medium">
                  {dailyMetric === 'reach'
                    ? 'Unique farmer coverage vs. reached rate (same-day retries do not penalize reach %)'
                    : 'Chronological AI spend and daily average burn'}
                </span>
                <div className="inline-flex items-center gap-0.5 p-0.5 rounded-lg bg-slate-100 border border-slate-200/60 text-[11px] self-start sm:self-auto">
                  <button
                    type="button"
                    onClick={() => setDailyMetric('reach')}
                    className={`px-3 py-1 rounded-md font-medium transition-colors cursor-pointer ${
                      dailyMetric === 'reach'
                        ? 'bg-white text-trust-navy shadow-2xs font-semibold'
                        : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    Farmer Reach
                  </button>
                  <button
                    type="button"
                    onClick={() => setDailyMetric('spend')}
                    className={`px-3 py-1 rounded-md font-medium transition-colors cursor-pointer ${
                      dailyMetric === 'spend'
                        ? 'bg-white text-trust-navy shadow-2xs font-semibold'
                        : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    Spend (₹)
                  </button>
                </div>
              </div>

              <div className="relative w-full">
                {hoveredDay && (
                  <div
                    className="sm:hidden mb-2 p-3 rounded-xl bg-slate-900 text-white text-xs space-y-1 shadow-md"
                    role="status"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">{formatFullDate(hoveredDay.date)}</span>
                      <span className="font-mono text-emerald-400 font-bold">{rupees(hoveredDay.amount)}</span>
                    </div>
                    <div className="flex items-center justify-between text-[11px] text-slate-300">
                      <span>Reached: {hoveredDay.farmers_reached ?? 0}/{hoveredDay.farmers_targeted ?? 0}</span>
                      <span>Billed: {hoveredDay.billed_minutes || 0}m</span>
                    </div>
                  </div>
                )}
                {hoveredDay && (
                  <div
                    className="hidden sm:block absolute top-1 z-20 pointer-events-none"
                    style={{
                      left: `${((padLeft + hoveredIdx * slotW + slotW / 2) / svgWidth) * 100}%`,
                      transform:
                        (padLeft + hoveredIdx * slotW + slotW / 2) / svgWidth < 0.25
                          ? 'translateX(0%)'
                          : (padLeft + hoveredIdx * slotW + slotW / 2) / svgWidth > 0.75
                          ? 'translateX(-100%)'
                          : 'translateX(-50%)',
                    }}
                  >
                    <div className="bg-slate-900/95 text-white rounded-xl shadow-xl px-3.5 py-2.5 border border-slate-700 min-w-[200px] space-y-1.5 text-xs backdrop-blur-xs">
                      <div className="flex items-center justify-between gap-3 border-b border-slate-800 pb-1">
                        <span className="font-semibold text-slate-200">{formatFullDate(hoveredDay.date)}</span>
                        <span className="font-mono text-emerald-400 font-bold">{rupees(hoveredDay.amount)}</span>
                      </div>
                      <div className="space-y-1 text-[11px]">
                        <div className="flex items-center justify-between">
                          <span className="flex items-center gap-1.5 text-slate-300">
                            <span className="w-2.5 h-2.5 rounded-xs bg-trust-navy inline-block border border-slate-500" />
                            Farmers Targeted:
                          </span>
                          <span className="font-bold text-white">
                            {hoveredDay.farmers_targeted ?? 0} {hoveredDay.farmers_targeted === 1 ? 'farmer' : 'farmers'}
                          </span>
                        </div>
                        <div className="flex items-center justify-between">
                          <span className="flex items-center gap-1.5 text-slate-300">
                            <span className="w-2.5 h-2.5 rounded-xs bg-trust-green inline-block" />
                            Farmers Reached:
                          </span>
                          <span className="font-bold text-emerald-400">
                            {hoveredDay.farmers_reached ?? 0}
                            {' '}
                            ({(hoveredDay.farmers_targeted || 0) > 0
                              ? `${Math.round(((hoveredDay.farmers_reached ?? 0) / hoveredDay.farmers_targeted) * 100)}%`
                              : '0%'})
                          </span>
                        </div>
                        <div className="flex items-center justify-between pt-1 border-t border-slate-800 text-[10px] text-slate-400">
                          <span>
                            Dial Attempts: {hoveredDay.total_attempts || hoveredDay.calls || 0}
                            {(hoveredDay.retries || 0) > 0 && ` (${hoveredDay.retries} retries)`}
                          </span>
                          <span>Billed: {hoveredDay.billed_minutes || 0}m</span>
                        </div>
                        {Number(hoveredDay.messages_sent || 0) > 0 && (
                          <div className="flex items-center justify-between text-[10px] text-sky-400">
                            <span>Advisory Messages:</span>
                            <span className="font-bold">
                              {hoveredDay.messages_sent} sent ({rupees(hoveredDay.message_amount)})
                            </span>
                          </div>
                        )}
                      </div>
                    </div>
                  </div>
                )}

                <svg
                  viewBox={`0 0 ${svgWidth} ${svgHeight}`}
                  className="w-full h-auto overflow-visible select-none"
                  style={{ maxHeight: '240px' }}
                >
                  <defs>
                    <linearGradient id="costGradientMerged" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="0%" stopColor="#1E6F43" stopOpacity="0.28" />
                      <stop offset="100%" stopColor="#1E6F43" stopOpacity="0.0" />
                    </linearGradient>
                  </defs>

                  {[0, 0.5, 1].map((pct) => {
                    const yVal = padTop + chartH * (1 - pct);
                    const farmerLabel = Math.round(yMaxFarmers * pct);
                    const costLabel = Math.round(yMaxAmount * pct);
                    return (
                      <g key={`grid-line-${pct}`}>
                        <line x1={padLeft} y1={yVal} x2={padLeft + chartW} y2={yVal} stroke="#F1F5F9" strokeWidth="1" />
                        <text x={padLeft - 8} y={yVal + 3} textAnchor="end" fill="#94A3B8" fontSize="9" fontWeight="500">
                          {dailyMetric === 'spend' ? `₹${costLabel}` : farmerLabel}
                        </text>
                      </g>
                    );
                  })}

                  <line x1={padLeft} y1={padTop + chartH} x2={padLeft + chartW} y2={padTop + chartH} stroke="#CBD5E1" strokeWidth="1" />

                  {dailyMetric === 'reach' && (
                    <>
                      {chronologicalDays.map((d, i) => {
                        const xSlot = padLeft + i * slotW;
                        const xCenter = xSlot + slotW / 2;
                        const barW = Math.max(3, Math.min(13, (slotW - 8) / 2));
                        const targetedCount = d.farmers_targeted ?? (d.calls > 0 ? 1 : 0);
                        const reachedCount = Math.min(d.farmers_reached ?? 0, targetedCount);
                        const totalH = targetedCount > 0 ? Math.max(3, (targetedCount / yMaxFarmers) * chartH) : 0;
                        const connH = reachedCount > 0 ? Math.max(3, (reachedCount / yMaxFarmers) * chartH) : 0;
                        const yTotal = padTop + chartH - totalH;
                        const yConn = padTop + chartH - connH;
                        const isHovered = hoveredIdx === i;

                        return (
                          <g key={`bar-${d.date}`}>
                            {isHovered && (
                              <rect x={xSlot + 2} y={padTop} width={slotW - 4} height={chartH} fill="#0F2444" opacity="0.04" rx="4" />
                            )}
                            {totalH > 0 && (
                              <rect x={xCenter - barW - 1} y={yTotal} width={barW} height={totalH} fill={isHovered ? '#0B1B33' : '#0F2444'} rx="2" />
                            )}
                            {connH > 0 && (
                              <rect x={xCenter + 1} y={yConn} width={barW} height={connH} fill={isHovered ? '#165734' : '#1E6F43'} rx="2" />
                            )}
                          </g>
                        );
                      })}
                    </>
                  )}

                  {dailyMetric === 'spend' && (
                    <>
                      {areaPath && <path d={areaPath} fill="url(#costGradientMerged)" />}
                      {linePath && (
                        <path d={linePath} fill="none" stroke="#1E6F43" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
                      )}
                      {costPoints.map((p) => {
                        const isHovered = hoveredIdx === p.i;
                        return (
                          <circle
                            key={`dot-${p.day.date}`}
                            cx={p.x}
                            cy={p.y}
                            r={isHovered ? 5 : 3}
                            fill={isHovered ? '#165734' : '#1E6F43'}
                            stroke="#FFFFFF"
                            strokeWidth={isHovered ? 2.5 : 1.5}
                          />
                        );
                      })}
                      {avgAmount > 0 && (
                        <g>
                          <line x1={padLeft} y1={avgY} x2={padLeft + chartW} y2={avgY} stroke="#94A3B8" strokeWidth="1.2" strokeDasharray="4 4" />
                          <text x={padLeft + chartW} y={Math.max(padTop + 10, avgY - 5)} textAnchor="end" fill="#64748B" fontSize="9" fontWeight="600">
                            Avg: {rupees(avgAmount)}/day
                          </text>
                        </g>
                      )}
                    </>
                  )}

                  {chronologicalDays.map((d, i) => {
                    const xSlot = padLeft + i * slotW;
                    const xCenter = xSlot + slotW / 2;
                    const isHovered = hoveredIdx === i;
                    return (
                      <text
                        key={`lbl-${d.date}`}
                        x={xCenter}
                        y={padTop + chartH + 18}
                        textAnchor="middle"
                        fill={isHovered ? '#0F2444' : '#64748B'}
                        fontWeight={isHovered ? '700' : '500'}
                        fontSize="9"
                      >
                        {formatDayLabel(d.date)}
                      </text>
                    );
                  })}

                  {chronologicalDays.map((d, i) => {
                    const xSlot = padLeft + i * slotW;
                    return (
                      <rect
                        key={`hit-${d.date}`}
                        x={xSlot}
                        y={padTop}
                        width={slotW}
                        height={chartH + padBottom}
                        fill="transparent"
                        className="cursor-pointer"
                        onMouseEnter={() => setHoveredIdx(i)}
                        onMouseLeave={() => setHoveredIdx(null)}
                        onTouchStart={() => setHoveredIdx(i)}
                      />
                    );
                  })}
                </svg>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-slate-500 pt-2 border-t border-slate-100">
                {dailyMetric === 'reach' ? (
                  <div className="flex items-center gap-4">
                    <div className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-trust-navy inline-block shadow-2xs" />
                      <span className="text-slate-700 font-medium">Farmers Targeted ({maxFarmers} peak)</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-trust-green inline-block shadow-2xs" />
                      <span className="text-slate-700 font-medium">Farmers Reached (Unique)</span>
                    </div>
                  </div>
                ) : (
                  <div className="flex items-center gap-4">
                    <div className="flex items-center gap-1.5">
                      <span className="w-3 h-3 rounded-xs bg-trust-green inline-block shadow-2xs" />
                      <span className="text-slate-700 font-medium">Daily Spend (₹{maxAmount.toFixed(0)} peak)</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="w-4 h-0.5 border-t-2 border-dashed border-slate-400 inline-block" />
                      <span className="text-slate-600 font-medium">Average ({rupees(avgAmount)}/day)</span>
                    </div>
                  </div>
                )}
                <div className="text-[11px] text-slate-400">
                  Unique farmer reach eliminates retry skew · Hover any day to inspect retries & spend
                </div>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};

export const CostAnalyticsView = ({
  isBackendOnline = true,
  callLogs = [],
  farmers = [],
  summaryMetrics = {},
  autoDispatcher = {},
  onSelectCall,
  onFilterDistrict,
}) => {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [rateInput, setRateInput] = useState('');
  const [smsRateInput, setSmsRateInput] = useState(() => {
    try {
      return localStorage.getItem('gate0_sms_rate') || '0.20';
    } catch {
      return '0.20';
    }
  });
  const [rateMessage, setRateMessage] = useState(null);
  const [balanceInput, setBalanceInput] = useState('');
  const [balanceMessage, setBalanceMessage] = useState(null);
  const [selectedTimeframe, setSelectedTimeframe] = useState('today');
  const [customDate, setCustomDate] = useState('');
  const [editorMode, setEditorMode] = useState(null); // null | 'balance' | 'rates'

  useEffect(() => {
    if (!editorMode) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') setEditorMode(null);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [editorMode]);

  const load = useCallback(async (refresh = false) => {
    setLoading(true);
    try {
      const use = await getUsage(refresh);
      setUsage(use);
      setRateInput((prev) => (prev === '' ? String(use.rate) : prev));
      setError('');
    } catch (err) {
      setError(err.message || 'Could not reach the backend');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(false);
    const timer = setInterval(() => { if (!document.hidden) load(false); }, 60000);
    return () => clearInterval(timer);
  }, [load]);

  const handleSaveRate = async (e) => {
    if (e) e.preventDefault();
    setRateMessage(null);
    try {
      const updated = await saveUsageRate(Number(rateInput));
      setUsage(updated);
      setRateInput(String(updated.rate));
      try {
        localStorage.setItem('gate0_sms_rate', smsRateInput);
      } catch {
        // ignore
      }
      setRateMessage({ ok: true, text: 'Rates saved.' });
      setEditorMode(null);
    } catch (err) {
      setRateMessage({ ok: false, text: err.message });
    }
  };

  const handleSaveBalance = async (e) => {
    if (e) e.preventDefault();
    setBalanceMessage(null);
    try {
      const updated = await saveSarvamBalance(Number(balanceInput));
      setUsage(updated);
      setBalanceInput('');
      setBalanceMessage({ ok: true, text: 'Balance saved.' });
      setEditorMode(null);
    } catch (err) {
      setBalanceMessage({ ok: false, text: err.message });
    }
  };

  const activeUsage = useMemo(() => {
    const rate = Number(rateInput) || (usage && usage.rate) || 3.5;
    const smsRate = Number(smsRateInput) || 0.20;
    const sim = generateSimulatedUsage(callLogs, rate, smsRate);

    if (usage && usage.configured) {
      // Rule 8C: Hybrid merge — Sarvam authoritative voice usage + local SMS telemetry
      const mergePeriod = (backendObj, simObj) => {
        const b = backendObj || {};
        const voiceAmt = b.amount !== undefined ? b.amount : simObj.voice_amount;
        const msgCount = simObj.messages_sent || 0;
        const msgAmt = Math.round(msgCount * smsRate * 100) / 100;

        const calls = b.calls ?? simObj.calls;
        const billedMins = b.billed_minutes ?? simObj.billed_minutes;

        // Ground farmer reach in distinct unique farmers:
        const targeted = simObj.farmers_targeted > 0
          ? simObj.farmers_targeted
          : (b.farmers_targeted || (calls > 0 ? 1 : 0));
        const reached = Math.min(
          simObj.farmers_reached !== undefined ? simObj.farmers_reached : (b.farmers_reached || 0),
          targeted
        );

        return {
          ...simObj,
          ...b,
          calls,
          total_attempts: calls,
          billed_minutes: billedMins,
          voice_amount: voiceAmt,
          messages_sent: msgCount,
          message_amount: msgAmt,
          amount: Math.round((voiceAmt + msgAmt) * 100) / 100,
          farmers_targeted: targeted,
          farmers_reached: reached,
          retries: Math.max(0, calls - targeted),
        };
      };

      const simDayByDate = new Map((sim.days || []).map((d) => [d.date, d]));
      const mergedDays = (usage.days || []).map((bd) => {
        const sd = simDayByDate.get(bd.date) || {
          calls: 0,
          total_attempts: 0,
          billed_minutes: 0,
          voice_amount: 0,
          messages_sent: 0,
          message_amount: 0,
          farmers_targeted: 0,
          farmers_reached: 0,
          retries: 0,
        };
        return mergePeriod(bd, sd);
      });

      return {
        ...usage,
        isSimulated: false,
        today: mergePeriod(usage.today, sim.today),
        week: mergePeriod(usage.week, sim.week),
        window: mergePeriod(usage.window, sim.window),
        days: mergedDays.length > 0 ? mergedDays : sim.days,
      };
    }

    if (!usage && !error) return null;
    return sim;
  }, [usage, error, callLogs, rateInput, smsRateInput]);

  const hasAnyMessages = useMemo(() => {
    return (callLogs || []).some((c) => Number(c.messages_sent ?? c.sms_count ?? 0) > 0);
  }, [callLogs]);

  const dynamicTimeframeStats = useMemo(() => {
    const today = new Date();
    const todayStr = localDateKey(today);
    const yesterday = new Date(today);
    yesterday.setDate(yesterday.getDate() - 1);
    const yesterdayStr = localDateKey(yesterday);
    const d7 = new Date(today);
    d7.setDate(d7.getDate() - 6);
    const d7Str = localDateKey(d7);
    const d14 = new Date(today);
    d14.setDate(d14.getDate() - 13);
    const d14Str = localDateKey(d14);

    // Rule 4: Include test calls
    const validCalls = callLogs || [];

    const periodCalls = validCalls.filter((c) => {
      const callDate = getCallDateKey(c);
      if (!callDate) return false;
      if (selectedTimeframe === 'today') return callDate === todayStr;
      if (selectedTimeframe === 'yesterday') return callDate === yesterdayStr;
      if (selectedTimeframe === '7d') return callDate >= d7Str && callDate <= todayStr;
      if (selectedTimeframe === '14d') return callDate >= d14Str && callDate <= todayStr;
      if (selectedTimeframe === 'custom' && customDate) return callDate === customDate;
      return true;
    });

    const targetedSet = new Set();
    const reachedSet = new Set();
    const farmerDayAttempts = new Map();
    let localDialAttempts = 0;
    let localBilledMins = 0;
    let totalMessages = 0;

    periodCalls.forEach((c) => {
      const dateKey = getCallDateKey(c);
      const farmerId = getFarmerIdentifier(c) || `call-${targetedSet.size + 1}`;
      targetedSet.add(farmerId);

      const { attemptCount, billedMins, isConnected } = getCallAttemptMetrics(c);
      localDialAttempts += attemptCount;
      localBilledMins += billedMins;

      const dayFarmerKey = `${dateKey}::${farmerId}`;
      farmerDayAttempts.set(dayFarmerKey, (farmerDayAttempts.get(dayFarmerKey) || 0) + attemptCount);

      totalMessages += Number(c.messages_sent ?? c.sms_count ?? 0);

      if (isConnected) {
        reachedSet.add(farmerId);
      }
    });

    // Rule 7: Count retries per farmer per day
    let sameDayRetries = 0;
    farmerDayAttempts.forEach((cnt) => {
      if (cnt > 1) sameDayRetries += cnt - 1;
    });

    const isConfiguredBackend = Boolean(usage && usage.configured);
    let backendPeriodData = null;

    if (isConfiguredBackend && activeUsage) {
      if (selectedTimeframe === 'today') backendPeriodData = activeUsage.today;
      else if (selectedTimeframe === 'yesterday') backendPeriodData = (activeUsage.days || []).find((d) => d.date === yesterdayStr);
      else if (selectedTimeframe === '7d') backendPeriodData = activeUsage.week;
      else if (selectedTimeframe === '14d') backendPeriodData = activeUsage.window;
      else if (selectedTimeframe === 'custom' && customDate) backendPeriodData = (activeUsage.days || []).find((d) => d.date === customDate);
    }

    const voiceRate = Number(rateInput || (usage && usage.rate) || 3.5);
    const smsRate = Number(smsRateInput || 0.2);

    const dialAttempts = backendPeriodData ? (backendPeriodData.calls ?? localDialAttempts) : localDialAttempts;
    let targetedCount = targetedSet.size;
    let reachedCount = reachedSet.size;

    if (backendPeriodData && backendPeriodData.farmers_targeted) {
      targetedCount = backendPeriodData.farmers_targeted;
      reachedCount = Math.min(backendPeriodData.farmers_reached ?? 0, targetedCount);
    } else {
      if (targetedCount === 0 && dialAttempts > 0) {
        targetedCount = 1;
      }
      reachedCount = Math.min(reachedCount, targetedCount);
    }

    const reachPct = targetedCount > 0 ? (reachedCount / targetedCount) * 100 : 0;

    const totalBilledMins = backendPeriodData ? (backendPeriodData.billed_minutes ?? localBilledMins) : localBilledMins;
    const voiceSpend = backendPeriodData && backendPeriodData.amount !== undefined
      ? backendPeriodData.amount
      : Math.round(totalBilledMins * voiceRate * 100) / 100;
    const messageSpend = Math.round(totalMessages * smsRate * 100) / 100;
    const is14d = selectedTimeframe === '14d';
    const numberRental = is14d ? 59.0 : 0;
    const operationalSpend = Math.round((voiceSpend + messageSpend + numberRental) * 100) / 100;

    let timeframeLabel = 'Last 14 Days';
    if (selectedTimeframe === 'today') timeframeLabel = 'Today';
    else if (selectedTimeframe === 'yesterday') timeframeLabel = 'Yesterday';
    else if (selectedTimeframe === '7d') timeframeLabel = 'Last 7 Days';
    else if (selectedTimeframe === '14d') timeframeLabel = 'Last 14 Days';
    else if (selectedTimeframe === 'custom' && customDate) timeframeLabel = `Date: ${customDate}`;

    return {
      periodCalls,
      targetedCount,
      reachedCount,
      reachPct,
      dialAttempts,
      retries: sameDayRetries,
      totalBilledMins,
      totalMessages,
      voiceSpend,
      messageSpend,
      numberRental,
      operationalSpend,
      timeframeLabel,
    };
  }, [callLogs, selectedTimeframe, customDate, rateInput, smsRateInput, usage]);

  const effectiveBalance = useMemo(() => {
    const bal = usage?.balance;
    if (bal && bal.remaining !== null && bal.spent !== null) {
      return bal;
    }
    const checkpoint = bal ? Number(bal.checkpoint || 0) : null;
    const checkpointAt = bal?.checkpoint_at ? new Date(bal.checkpoint_at).getTime() : null;
    if (checkpoint !== null && checkpointAt) {
      let spentSince = 0;
      (callLogs || []).forEach((c) => {
        const rawDate = c.call_date || c.date || c.call_timestamp || c.created_at;
        if (!rawDate) return;
        const t = new Date(rawDate).getTime();
        if (t >= checkpointAt) {
          const sec = Number(c.duration_seconds ?? c.duration_sec ?? c.duration ?? 0);
          const mins = sec > 0 ? Math.ceil(sec / 60) : 0;
          const pulses = sec > 0 ? Math.ceil(sec / 30) : 0;
          spentSince += mins * (Number(rateInput) || 3.5) + pulses * 0.20;
        }
      });
      spentSince = Math.round(spentSince * 100) / 100;
      return {
        checkpoint,
        checkpoint_at: bal.checkpoint_at,
        spent: spentSince,
        remaining: Math.max(0, Math.round((checkpoint - spentSince) * 100) / 100),
        low: (checkpoint - spentSince) <= 100,
      };
    }
    return bal || null;
  }, [usage?.balance, callLogs, rateInput]);

  const noCalls = activeUsage && activeUsage.window && (activeUsage.days || []).length === 0;

  return (
    <div className="space-y-2 sm:space-y-4">
      <div className="flex flex-wrap rounded-2xl border border-slate-200/80 bg-white p-3.5 sm:p-5 items-center justify-between gap-2.5 sm:gap-3 shadow-2xs">
        <div className="min-w-0">
          <span className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">Telephony &amp; AI Expenditure</span>
          <h2 className="text-base sm:text-xl font-bold text-slate-900">
            Cost and Analytics
          </h2>
          <p className="hidden sm:block text-xs text-slate-500 mt-0.5">
            Live Sarvam airtime, messaging expenditure, and credit balance telemetry.
          </p>
        </div>
        <button
          onClick={() => load(true)}
          disabled={loading || !isBackendOnline}
          className="ui-press h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 bg-trust-navy text-white text-xs font-semibold hover:bg-slate-800 cursor-pointer disabled:opacity-50 shrink-0"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          <span>Refresh</span>
        </button>
      </div>

      {usage && usage.exhausted && (
        <div className="flex items-start gap-2 p-3.5 rounded-2xl bg-rose-50 border border-rose-200 text-rose-800 text-xs shadow-2xs">
          <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>
            Sarvam reported that credits are exhausted in the last 7 days. Add credits on Sarvam Settings &gt; Billing to resume live calling.
          </span>
        </div>
      )}

      {activeUsage?.isSimulated && (
        <div className="flex items-center gap-2 p-3.5 rounded-2xl bg-amber-50/70 border border-amber-200/80 text-amber-800 text-xs shadow-2xs">
          <Info className="w-4 h-4 shrink-0 text-amber-600" />
          <span>
            Telemetry simulated from local farmer call records in this database (Sarvam live credentials not configured on backend).
          </span>
        </div>
      )}

      {activeUsage && activeUsage.window && (
        <>
          <CostBentoSection
            activeUsage={activeUsage}
            dynamicTimeframeStats={dynamicTimeframeStats}
            effectiveBalance={effectiveBalance}
            callLogs={callLogs}
            rateInput={rateInput}
            smsRateInput={smsRateInput}
            hasAnyMessages={hasAnyMessages}
            selectedTimeframe={selectedTimeframe}
            customDate={customDate}
            onSelectTimeframe={(tf) => {
              setSelectedTimeframe(tf);
              setCustomDate('');
            }}
            onOpenBalanceEditor={() => {
              setBalanceMessage(null);
              setEditorMode('balance');
              setTimeout(() => document.getElementById('balance')?.focus(), 50);
            }}
            onOpenRateEditor={() => {
              setRateMessage(null);
              setEditorMode('rates');
              setTimeout(() => document.getElementById('rate')?.focus(), 50);
            }}
            onSelectCall={onSelectCall}
          />

          {editorMode && (
            <div
              role="dialog"
              aria-modal="true"
              aria-labelledby="cost-editor-title"
              onClick={(e) => {
                if (e.target === e.currentTarget) setEditorMode(null);
              }}
              className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-[1px] flex items-center justify-center p-4"
            >
              <div className="ui-modal-pop w-full max-w-md rounded-2xl bg-white border border-slate-200 shadow-xl p-5 space-y-4">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <div className="w-9 h-9 rounded-xl bg-teal-50 border border-teal-200/80 flex items-center justify-center shrink-0">
                      <Wallet className="w-4 h-4 text-teal-700" />
                    </div>
                    <div>
                      <h3 id="cost-editor-title" className="text-sm font-bold text-slate-900">
                        {editorMode === 'balance' ? 'Set Sarvam Balance' : 'Edit Unit Rates'}
                      </h3>
                      <p className="text-[11px] text-slate-500 mt-0.5">
                        {editorMode === 'balance'
                          ? 'Copy Credits Left from Sarvam (Settings > Billing).'
                          : 'Configure per-unit voice and messaging rates (DID rental is ₹59.00/mo).'}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => setEditorMode(null)}
                    aria-label="Close popup"
                    className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>

                {editorMode === 'balance' ? (
                  <form onSubmit={handleSaveBalance} className="space-y-4 text-xs">
                    <div>
                      <label htmlFor="balance" className="block font-semibold text-slate-700 mb-1.5">
                        Credits Left on Sarvam (₹)
                      </label>
                      <input
                        id="balance"
                        type="number"
                        min="0"
                        step="1"
                        value={balanceInput}
                        onChange={(e) => setBalanceInput(e.target.value)}
                        placeholder={
                          effectiveBalance?.remaining != null
                            ? `Current: ₹${Math.round(effectiveBalance.remaining)}`
                            : 'e.g. 5000'
                        }
                        className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm font-semibold text-slate-900 focus:bg-white focus:ring-2 focus:ring-trust-navy/20 focus:border-trust-navy focus:outline-hidden"
                      />
                      <p className="text-[11px] text-slate-400 mt-1.5">
                        New calls recorded after saving are deducted automatically from this checkpoint.
                      </p>
                    </div>

                    {balanceMessage && !balanceMessage.ok && (
                      <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-medium">
                        {balanceMessage.text}
                      </div>
                    )}

                    <div className="flex items-center justify-end gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setEditorMode(null)}
                        className="h-9 px-3.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        disabled={balanceInput === ''}
                        className="h-9 px-4 rounded-xl bg-trust-navy hover:bg-slate-800 text-white text-xs font-semibold transition-colors cursor-pointer disabled:opacity-50"
                      >
                        Save
                      </button>
                    </div>
                  </form>
                ) : (
                  <form onSubmit={handleSaveRate} className="space-y-4 text-xs">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      <div>
                        <label htmlFor="rate" className="block font-semibold text-slate-700 mb-1.5">
                          Voice Rate (₹/min)
                        </label>
                        <input
                          id="rate"
                          type="number"
                          min="0"
                          step="0.05"
                          value={rateInput}
                          onChange={(e) => setRateInput(e.target.value)}
                          className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm font-semibold text-slate-900 focus:bg-white focus:ring-2 focus:ring-trust-navy/20 focus:border-trust-navy focus:outline-hidden"
                        />
                      </div>

                      {hasAnyMessages && (
                        <div>
                          <label htmlFor="smsRate" className="block font-semibold text-slate-700 mb-1.5">
                            SMS Rate (₹/msg)
                          </label>
                          <input
                            id="smsRate"
                            type="number"
                            min="0"
                            step="0.01"
                            value={smsRateInput}
                            onChange={(e) => setSmsRateInput(e.target.value)}
                            className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-xl text-sm font-semibold text-slate-900 focus:bg-white focus:ring-2 focus:ring-trust-navy/20 focus:border-trust-navy focus:outline-hidden"
                          />
                        </div>
                      )}
                    </div>

                    {rateMessage && !rateMessage.ok && (
                      <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-medium">
                        {rateMessage.text}
                      </div>
                    )}

                    <div className="flex items-center justify-end gap-2 pt-1">
                      <button
                        type="button"
                        onClick={() => setEditorMode(null)}
                        className="h-9 px-3.5 rounded-xl border border-slate-200 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
                      >
                        Cancel
                      </button>
                      <button
                        type="submit"
                        className="h-9 px-4 rounded-xl bg-trust-navy hover:bg-slate-800 text-white text-xs font-semibold transition-colors cursor-pointer"
                      >
                        Save
                      </button>
                    </div>
                  </form>
                )}
              </div>
            </div>
          )}

          <BentoOverview
            callLogs={callLogs}
            farmers={farmers}
            summaryMetrics={summaryMetrics}
            autoDispatcher={autoDispatcher}
            onSelectCall={onSelectCall}
            onFilterDistrict={onFilterDistrict}
          />

          {noCalls ? (
            <div className="p-8 text-center text-xs text-slate-500 bg-white rounded-2xl border border-slate-200/80 shadow-2xs">
              No calls recorded in the last {activeUsage.window_days || 14} days.
            </div>
          ) : (
            <InteractiveUsageChart
              days={activeUsage.days || []}
              rate={Number(activeUsage.rate || 3.5)}
              messageRate={Number(smsRateInput || 0.2)}
              isSimulated={Boolean(activeUsage.isSimulated)}
              callLogs={callLogs}
              timeframe={selectedTimeframe}
              onTimeframeChange={setSelectedTimeframe}
              customDate={customDate}
              onCustomDateChange={setCustomDate}
              authoritativeStats={dynamicTimeframeStats}
            />
          )}
        </>
      )}
    </div>
  );
};

export default CostAnalyticsView;
