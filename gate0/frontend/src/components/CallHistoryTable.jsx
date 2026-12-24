import React, { useMemo, useState } from 'react';
import { 
  ChevronRight, 
  Clock, 
  MapPin, 
  CheckCircle2, 
  AlertCircle, 
  PhoneOutgoing,
  Database,
  ExternalLink,
  ShieldAlert,
  Calendar,
  RefreshCw,
  PhoneCall,
  MessageSquare,
  Square,
  SquareCheck,
  Trash2
} from 'lucide-react';
import { askAndDeleteCallLogs, getAdminRole } from '../utils';
import { API_CONFIG, getCallStateBadgeClass, getOutcomeBadgeClass } from '../utils/constants';
import { showPhoneNumber, isTodayDateStr, isCallToday, callDirections, clampShort, shortenDisposition } from '../utils';
import { SliderLoader } from './SliderLoader';
import { CallDirectionBadge } from './CallDirectionBadge';
import { WeatherVisualBadge } from './WeatherVisualBadge';

const localTodayKey = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

/** What the badge says: only a message that really went, and how (SMS, WhatsApp or email). */
function messageSentLabel(call) {
  const ch = String(call.message_sent || '').toLowerCase();
  if (Number(call.messages_sent || 0) > 0 && !ch) return 'SMS sent';
  if (ch.endsWith('email')) return 'Email sent';
  if (ch.includes('whatsapp')) return 'WhatsApp sent';
  if (ch.includes('sms')) return 'SMS sent';
  return 'Message sent';
}

function getDateKey(call, todayKey) {
  if (!call) return '';
  if (call.call_date && /^\d{4}-\d{2}-\d{2}/.test(call.call_date)) return call.call_date.slice(0, 10);
  if (call.date && /^\d{4}-\d{2}-\d{2}/.test(call.date)) return call.date.slice(0, 10);
  if (call.created_at && /^\d{4}-\d{2}-\d{2}/.test(call.created_at)) return call.created_at.slice(0, 10);
  if (call.call_timestamp && /^\d{4}-\d{2}-\d{2}/.test(call.call_timestamp)) return call.call_timestamp.slice(0, 10);
  if (call.is_today || isTodayDateStr(call.call_date) || isCallToday(call.call_date || call.created_at || call.call_timestamp)) {
    return todayKey;
  }
  return '';
}

function formatDateGroupHeading(dateKey, todayKey) {
  if (!dateKey) return 'Earlier Calls';
  if (dateKey === todayKey) return `Today — ${dateKey}`;
  const d = new Date();
  d.setDate(d.getDate() - 1);
  const yKey = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  if (dateKey === yKey) return `Yesterday — ${dateKey}`;
  return dateKey;
}

const REDUNDANT_DISPOSITIONS = new Set([
  'weather delivered',
  'completed',
  'delivered',
  'retrying',
  'retry scheduled',
  'unanswered',
  'farmer not reached',
  'no answer or rejected',
  'no answer / rejected',
  'failed',
  'skipped',
  'escalated',
  'callback requested',
  'callback scheduled',
  'callback done',
  'calling now',
]);

function getDistinctOutcome(call) {
  const outcome = String(call.outcome || '').trim();
  if (!outcome) return '';
  // a call still waiting (queued, retrying, on the phone) has no result yet: never show it as Unresolved
  const st = String(call.status || '').trim().toLowerCase();
  if (outcome === 'Unresolved' && ['in queue', 'queued', 'retrying', 'in call', 'scheduled', 'pending'].includes(st)) return '';
  if (call.call_state === 'S04' && outcome === 'Completed') return '';
  if (call.call_state === 'S11' && outcome === 'Human Escalation') return '';
  if (!call.call_state && String(call.status || '').trim().toLowerCase() === outcome.toLowerCase()) return '';
  return outcome;
}

function getSecondaryReason(call, isToday, isPastMissedCb, hasCallback) {
  if (isPastMissedCb) return { kind: 'error', text: 'Missed callback', full: 'Missed callback window' };
  if (hasCallback) {
    const cb = call.scheduled_callback_time || call.callback_requested_text || 'Callback pending';
    return { kind: 'callback', text: clampShort(cb, 24), full: cb };
  }
  if (call.next_attempt_at && isToday) {
    // why the last try failed comes first (no answer, line busy...), then when the next one is (field test, 18 Dec 2026)
    const why = (String(call.disposition || '').match(/^Not (?:reached|finished) \((.+?)\):/) || [])[1] || '';
    const said = why ? `${clampShort(why[0].toUpperCase() + why.slice(1), 24)}. ` : '';
    return { kind: 'retry', text: `${said}Retry: ${call.next_attempt_at}`, full: why ? call.disposition : `Next retry: ${call.next_attempt_at}` };
  }
  if (call.fallback_error) {
    return { kind: 'error', text: shortenDisposition(call.fallback_error), full: call.fallback_error };
  }
  if ((call.call_state === 'S08' || call.status === 'Failed') && call.note) {
    return { kind: 'error', text: shortenDisposition(call.note), full: call.note };
  }
  const shortDisp = shortenDisposition(call.disposition);
  if (!shortDisp) return null;
  const norm = shortDisp.toLowerCase();
  if (REDUNDANT_DISPOSITIONS.has(norm)) return null;
  if (norm === String(call.call_state_name || '').toLowerCase()) return null;
  if (norm === String(call.status || '').toLowerCase()) return null;
  return { kind: 'info', text: shortDisp, full: call.disposition || shortDisp };
}

export const CallHistoryTable = ({ 
  callLogs, 
  onSelectCall, 
  selectedCallId, 
  onResetFilters, 
  isFiltered,
  isBackendOnline = true,
  loading = false,
  refreshing = false,
  lastSynced = null,
  missed = 0,
  onRefresh,
  onCallBack,
}) => {
  // choosing logs to delete: a click on a call then ticks it instead of opening it (user, 18 Dec 2026)
  const [choosing, setChoosing] = useState(false);
  const [chosen, setChosen] = useState(() => new Set());
  const [deleteState, setDeleteState] = useState({ busy: false, message: '' });
  const canDelete = (getAdminRole() || 'ops_manager') === 'ops_manager';
  const shownIds = useMemo(() => (callLogs || []).map((c) => c.call_id), [callLogs]);
  const chosenIds = shownIds.filter((id) => chosen.has(id));   // only what is on the screen now is ever deleted
  const stopChoosing = () => { setChoosing(false); setChosen(new Set()); setDeleteState({ busy: false, message: '' }); };
  const openOrTick = (call) => {
    if (!choosing) return onSelectCall(call);
    return setChosen((prev) => {
      const next = new Set(prev);
      if (!next.delete(call.call_id)) next.add(call.call_id);
      return next;
    });
  };
  const deleteChosen = async () => {
    setDeleteState({ busy: true, message: '' });
    try {
      const out = await askAndDeleteCallLogs(chosenIds);
      if (out?.deleted) onRefresh?.();
      if (out && !out.message) stopChoosing();
      else setDeleteState({ busy: false, message: out?.message || '' });
    } catch (e) {
      setDeleteState({ busy: false, message: e.message || 'Could not delete' });
    }
  };
  const tick = (call) => (chosen.has(call.call_id)
    ? <SquareCheck className="w-4 h-4 text-trust-navy shrink-0" aria-label="Chosen" />
    : <Square className="w-4 h-4 text-slate-400 shrink-0" aria-label="Not chosen" />);

  // Group call logs separately by date: current date first, then older dates descending
  const todayKey = localTodayKey();
  const dateSections = useMemo(() => {
    const byDate = new Map();
    (callLogs || []).forEach((c) => {
      const k = getDateKey(c, todayKey);
      if (!byDate.has(k)) byDate.set(k, []);
      byDate.get(k).push(c);
    });
    return Array.from(byDate.entries())
      .sort(([da], [db]) => {
        if (da === todayKey && db !== todayKey) return -1;
        if (db === todayKey && da !== todayKey) return 1;
        if (!da && db) return 1;
        if (!db && da) return -1;
        return db.localeCompare(da);
      })
      .map(([dateKey, items]) => ({
        dateKey,
        isTodayGroup: dateKey === todayKey,
        heading: formatDateGroupHeading(dateKey, todayKey),
        calls: [...items].sort((a, b) =>
          String(b.created_at || b.call_timestamp || '').localeCompare(String(a.created_at || a.call_timestamp || ''))
        ),
      }));
  }, [callLogs, todayKey]);

  // Compute outgoing and incoming counts dynamically from current scoped call logs
  const { outgoingCount, incomingCount } = useMemo(() => {
    let outCount = 0;
    let inCount = 0;
    (callLogs || []).forEach((c) => {
      const d = callDirections(c);
      if (d.incoming) inCount += 1;
      if (d.outgoing) outCount += 1;
    });
    return { outgoingCount: outCount, incomingCount: inCount };
  }, [callLogs]);
  const getStatusBadge = (status, disposition, skipReason) => {
    const s = String(status || '').toLowerCase();
    switch (s) {
      case 'completed':
      case 'answered':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 whitespace-nowrap shrink-0">
            <CheckCircle2 className="w-3 h-3 text-emerald-600 shrink-0" />
            <span>Completed</span>
          </span>
        );
      case 'callback scheduled':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-50 text-blue-700 border border-blue-200 whitespace-nowrap shrink-0">
            <Clock className="w-3 h-3 text-blue-600 shrink-0" />
            <span>Callback Scheduled</span>
          </span>
        );
      case 'callback requested':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-sky-50 text-sky-700 border border-sky-200 whitespace-nowrap shrink-0">
            <Clock className="w-3 h-3 text-sky-600 shrink-0" />
            <span>Callback Requested</span>
          </span>
        );
      case 'not confirmed':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200 whitespace-nowrap shrink-0">
            <AlertCircle className="w-3 h-3 text-amber-600 shrink-0" />
            <span>Not Confirmed</span>
          </span>
        );
      case 'callback missed':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 whitespace-nowrap shrink-0">
            <Clock className="w-3 h-3 text-rose-600 shrink-0" />
            <span>Callback Missed</span>
          </span>
        );
      case 'callback done':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700 border border-slate-200 whitespace-nowrap shrink-0">
            <CheckCircle2 className="w-3 h-3 text-slate-500 shrink-0" />
            <span>Callback Done</span>
          </span>
        );
      case 'declined':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-600 border border-slate-200 whitespace-nowrap shrink-0">
            <AlertCircle className="w-3 h-3 text-slate-500 shrink-0" />
            <span>Declined</span>
          </span>
        );
      case 'unanswered':
      case 'busy':
      case 'no_answer':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200 whitespace-nowrap shrink-0">
            <PhoneOutgoing className="w-3 h-3 text-amber-600 shrink-0" />
            <span>Unanswered</span>
          </span>
        );
      case 'retrying':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-700 border border-amber-200 whitespace-nowrap shrink-0">
            <RefreshCw className="w-3 h-3 text-amber-600 animate-spin shrink-0" />
            <span>Retrying</span>
          </span>
        );
      case 'escalated':
      case 'requires escalation':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-purple-50 text-purple-700 border border-purple-200 whitespace-nowrap shrink-0">
            <ShieldAlert className="w-3 h-3 text-purple-600 shrink-0" />
            <span>Escalated</span>
          </span>
        );
      case 'failed':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 whitespace-nowrap shrink-0">
            <AlertCircle className="w-3 h-3 text-rose-600 shrink-0" />
            <span>Failed</span>
          </span>
        );
      case 'in call':
        if (/Call ended/.test(disposition || '')) {      // off the phone, the result is being read
          return (
            <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700 border border-slate-200">
              <Clock className="w-3 h-3 text-slate-500" />
              <span>Call Ended</span>
            </span>
          );
        }
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-50 text-blue-700 border border-blue-200">
            <span className="relative flex h-2 w-2">
              <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75" style={{ transformBox: 'fill-box', transformOrigin: 'center' }} />
              <span className="relative inline-flex rounded-full h-2 w-2 bg-blue-600" />
            </span>
            <span>In Call</span>
          </span>
        );
      case 'in queue':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700 border border-slate-200">
            <Clock className="w-3 h-3 text-slate-500" />
            <span>In Queue</span>
          </span>
        );
      case 'calling':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-blue-50 text-blue-700 border border-blue-200">
            <PhoneCall className="w-3 h-3 text-blue-600 animate-pulse" />
            <span>Calling</span>
          </span>
        );
      case 'skipped':
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-700 border border-slate-200">
            <AlertCircle className="w-3 h-3 text-slate-500" />
            <span>Skipped {skipReason ? `(${skipReason})` : ''}</span>
          </span>
        );
      default:
        return (
          <span className="inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-slate-100 text-slate-800 border border-slate-200">
            {status || 'Scheduled'}
          </span>
        );
    }
  };

  const formatDuration = (seconds) => {
    if (!seconds && seconds !== 0) return '0s';
    const num = parseInt(seconds, 10);
    if (isNaN(num)) return String(seconds);
    const mins = Math.floor(num / 60);
    const secs = num % 60;
    if (mins === 0) return `${secs}s`;
    return `${mins}m ${secs}s`;
  };

  if (loading) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-2xs">
        <div className="p-4 sm:p-5 border-b border-slate-100 space-y-3">
          <div>
            <span className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">Call history</span>
            <h3 className="text-base font-bold text-slate-900">Loading calls…</h3>
          </div>
          <SliderLoader />
        </div>
        <div className="divide-y divide-slate-100" aria-busy="true">
          {[0, 1, 2, 3, 4].map((n) => (
            <div key={n} className="p-4 flex items-center gap-4 animate-pulse">
              <div className="h-9 w-9 rounded-xl bg-slate-200 shrink-0" />
              <div className="flex-1 space-y-2">
                <div className="h-3 rounded bg-slate-200 w-1/3" />
                <div className="h-2.5 rounded bg-slate-100 w-2/3" />
              </div>
              <div className="hidden sm:block h-5 w-20 rounded-full bg-slate-200" />
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (!callLogs || callLogs.length === 0) {
    if (!isBackendOnline) {
      return (
        <div className="bg-rose-50/40 rounded-2xl border-2 border-dashed border-rose-200 p-12 text-center space-y-4">
          <div className="w-14 h-14 rounded-2xl bg-rose-100 border border-rose-200 flex items-center justify-center text-rose-600 mx-auto">
            <AlertCircle className="w-7 h-7" />
          </div>
          <div>
            <h3 className="text-base font-bold text-rose-900">Backend API Offline</h3>
            <p className="text-xs text-rose-700 max-w-md mx-auto mt-1 leading-relaxed">
              Unable to reach <code className="bg-rose-100 px-1 py-0.5 rounded font-mono font-bold text-rose-950">{API_CONFIG.callLogsApiUrl}</code>.
              Run <code className="bg-rose-100 px-1.5 py-0.5 rounded font-mono font-bold text-rose-950">npm run backend</code> in your terminal to start the orchestrator and load call logs.
            </p>
          </div>
          {onRefresh && (
            <button
              onClick={onRefresh}
              className="h-9 px-3.5 rounded-xl justify-center whitespace-nowrap bg-rose-600 text-white text-xs font-semibold hover:bg-rose-700 transition-colors shadow-xs cursor-pointer inline-flex items-center gap-1.5"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              <span>Retry Connection</span>
            </button>
          )}
        </div>
      );
    }

    return (
      <div className="bg-white rounded-2xl border border-slate-200/80 p-12 text-center space-y-4">
        <div className="w-14 h-14 rounded-2xl bg-slate-50 border border-slate-200 flex items-center justify-center text-slate-400 mx-auto">
          {isFiltered ? <PhoneOutgoing className="w-7 h-7" /> : <Database className="w-7 h-7 text-trust-navy" />}
        </div>
        <div>
          <h3 className="text-base font-bold text-slate-900">
            {isFiltered ? 'No Matching Call Records' : 'No calls for this day yet'}
          </h3>
          <p className="text-xs text-slate-500 max-w-md mx-auto mt-1 leading-relaxed">
            {isFiltered 
              ? 'No voice call logs match the selected search or filter criteria. Try adjusting your filters.'
              : 'Nothing has been called yet. The daily send places the calls, or use Send now in the header. Pick "All Dates" to see earlier days.'}
          </p>
        </div>
        {isFiltered ? (
          onResetFilters && (
            <button
              onClick={onResetFilters}
              className="h-9 px-3.5 rounded-xl inline-flex items-center justify-center whitespace-nowrap bg-trust-navy text-white text-xs font-semibold hover:bg-slate-800 transition-colors cursor-pointer"
            >
              Reset Filters
            </button>
          )
        ) : (
          <div className="pt-2">
            <a
              href={API_CONFIG.callLogsApiUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold transition-colors"
            >
              <span>View live API (/api/calls)</span>
              <ExternalLink className="w-3.5 h-3.5" />
            </a>
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="bg-white rounded-2xl border border-slate-200/80 overflow-hidden shadow-2xs">
      {refreshing && <SliderLoader />}
      <div className="p-4 sm:p-5 border-b border-slate-100 flex flex-col sm:flex-row sm:items-center justify-between gap-2">
        <div>
          <span className="text-[11px] font-bold tracking-wider text-slate-500 uppercase">
            Call history
          </span>
          <h3 className="text-base font-bold text-slate-900">
            Incoming & outgoing weather calls
          </h3>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span
            title={`${outgoingCount} Outgoing Call${outgoingCount === 1 ? '' : 's'}`}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-50 border border-slate-200/80 text-[11px] font-semibold text-slate-700 shadow-2xs"
          >
            <CallDirectionBadge direction="outbound" compact />
            <span>Outgoing</span>
            <span className="ml-0.5 px-1.5 py-0.2 rounded bg-slate-200/70 text-slate-800 font-mono text-[10px] font-bold tabular-nums">
              {outgoingCount}
            </span>
          </span>
          <span
            title={`${incomingCount} Incoming Call${incomingCount === 1 ? '' : 's'}`}
            className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-50/70 border border-emerald-200/80 text-[11px] font-semibold text-emerald-800 shadow-2xs"
          >
            <CallDirectionBadge direction="inbound" compact />
            <span>Incoming</span>
            <span className="ml-0.5 px-1.5 py-0.2 rounded bg-emerald-100 text-emerald-900 font-mono text-[10px] font-bold tabular-nums">
              {incomingCount}
            </span>
          </span>
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              disabled={refreshing}
              title="Load the latest calls"
              aria-label="Refresh call logs"
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white border border-slate-200/80 text-[11px] font-semibold text-slate-700 shadow-2xs hover:bg-slate-50 disabled:opacity-60 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin' : ''}`} />
              <span>{refreshing ? 'Refreshing…' : 'Refresh'}</span>
            </button>
          )}
          {onRefresh && !refreshing && (missed > 0 || lastSynced) && (
            <span role="status" className={`whitespace-nowrap text-[11px] font-medium tabular-nums ${missed ? 'text-amber-700' : 'text-slate-500'}`}>
              {missed ? 'No answer from the server, trying again' : `Updated ${lastSynced.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', second: '2-digit' })}`}
            </span>
          )}
          {canDelete && !choosing && (
            <button
              type="button"
              onClick={() => setChoosing(true)}
              title="Choose call logs to delete"
              className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-white border border-rose-200 text-[11px] font-semibold text-rose-700 shadow-2xs hover:bg-rose-50 cursor-pointer"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete logs</span>
            </button>
          )}
        </div>
      </div>
      {choosing && (
        <div className="px-4 sm:px-5 py-3 bg-rose-50/60 border-b border-rose-100 flex flex-wrap items-center gap-2 text-xs">
          <span className="font-semibold text-slate-800">
            {chosenIds.length ? `${chosenIds.length} chosen` : 'Click the calls to delete'}
          </span>
          <button
            type="button"
            onClick={() => setChosen(chosenIds.length === shownIds.length ? new Set() : new Set(shownIds))}
            className="px-2.5 py-1 rounded-lg bg-white border border-slate-200 font-semibold text-slate-700 hover:bg-slate-50 cursor-pointer"
          >
            {chosenIds.length === shownIds.length ? 'Choose none' : `Choose all ${shownIds.length} shown`}
          </button>
          <button
            type="button"
            onClick={deleteChosen}
            disabled={!chosenIds.length || deleteState.busy}
            className="px-2.5 py-1 rounded-lg bg-rose-700 font-semibold text-white hover:bg-rose-800 disabled:opacity-40 cursor-pointer"
          >
            {deleteState.busy ? 'Deleting...' : `Delete${chosenIds.length ? ` ${chosenIds.length}` : ''}`}
          </button>
          <button type="button" onClick={stopChoosing} className="px-2.5 py-1 rounded-lg font-semibold text-slate-600 hover:bg-white cursor-pointer">
            Cancel
          </button>
          {deleteState.message && <span className="font-semibold text-rose-700" role="alert">{deleteState.message}</span>}
        </div>
      )}

      {/* Mobile Cards (Separated by date: Today first, older dates below) */}
      <div className="md:hidden">
        {dateSections.map((section) => (
          <div key={`mob-${section.dateKey || 'unknown'}`}>
            {/* no date heading row: the date is on each call (user, 13 Dec 2026) */}
            <div className="divide-y divide-slate-100">
              {section.calls.map((call) => {
                const isToday = call.is_today ?? (isTodayDateStr(call.call_date) || isCallToday(call.call_date || call.created_at || call.call_timestamp));
                const isPendingCb = isToday && (call.status === 'Callback Scheduled' || call.callback_status === 'pending');
                const hasCallback = isPendingCb || (isToday && Boolean(call.scheduled_callback_time));
                const isPastMissedCb = !isToday && (call.status === 'Callback Scheduled' || call.callback_status === 'missed' || call.callback_status === 'pending');
                const attemptNumber = call.attempts_log?.length || (call.retry_count ? call.retry_count + 1 : 1);
                const attemptLabel = call.is_test ? 'Test call' : `Attempt ${attemptNumber}/${call.max_attempts || 3}`;
                const distinctOutcome = getDistinctOutcome(call);
                const secondaryReason = getSecondaryReason(call, isToday, isPastMissedCb, hasCallback);
                const showSmsSent = Number(call.messages_sent || 0) > 0 || Boolean(call.message_sent);
                const sentLabel = messageSentLabel(call);
                return (
                  <button
                    key={call.call_id}
                    type="button"
                    onClick={() => openOrTick(call)}
                    className={`w-full text-left p-4 space-y-2.5 cursor-pointer ${selectedCallId === call.call_id ? 'bg-blue-50/70' : 'active:bg-slate-50'}`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {choosing && tick(call)}
                        <CallDirectionBadge call={call} compact />
                        <div className="min-w-0">
                          <div className="font-bold text-sm text-slate-900 truncate" title={call.farmer_name}>{call.farmer_name}</div>
                          <div className="text-[11px] text-slate-500 font-mono">{showPhoneNumber(call.phone_number || call.phone)}</div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {call.call_state ? (
                          <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold border ${getCallStateBadgeClass(call.call_state)}`}>
                            {call.call_state_display || (call.call_state_name ? `${call.call_state} — ${call.call_state_name}` : call.call_state)}
                          </span>
                        ) : (
                          getStatusBadge(
                            isPastMissedCb ? 'Callback Missed' : call.status,
                            isPastMissedCb ? 'Callback not placed in time' : call.disposition,
                            call.skip_reason
                          )
                        )}
                        {showSmsSent && (
                          <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded-full text-[10px] font-bold bg-sky-50 text-sky-700 border border-sky-200 shrink-0">
                            <MessageSquare className="w-2.5 h-2.5 text-sky-600 shrink-0" />
                            <span>{sentLabel}</span>
                          </span>
                        )}
                        {call.is_test && (
                          <span className="px-1.5 py-0.5 rounded text-[10px] font-bold bg-violet-50 text-violet-700 border border-violet-200">TEST</span>
                        )}
                      </div>
                    </div>

                    <WeatherVisualBadge call={call} compact />

                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500">
                      <span className="inline-flex items-center gap-1"><Clock className="w-3 h-3" />{call.displayDateTime || call.call_timestamp || 'Just now'}</span>
                      <span className="inline-flex items-center gap-1"><MapPin className="w-3 h-3" />{[call.village, call.district].filter(Boolean).join(', ') || 'N/A'}</span>
                      {call.language && <span>{call.language}</span>}
                      <span className="font-mono font-semibold text-slate-700">{attemptLabel}</span>
                      <span className="font-mono">{formatDuration(call.duration_seconds || call.duration_sec)}</span>
                    </div>

                    {(distinctOutcome || secondaryReason) && (
                      <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px]">
                        {distinctOutcome && (
                          <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold border ${getOutcomeBadgeClass(distinctOutcome)}`}>
                            {distinctOutcome}
                          </span>
                        )}
                        {secondaryReason && (
                          secondaryReason.kind === 'callback' ? (
                            <span className="inline-flex items-center gap-1 text-amber-900 font-semibold max-w-[200px] truncate" title={secondaryReason.full}>
                              <Calendar className="w-3 h-3 text-amber-600 shrink-0" />
                              <span className="truncate">{secondaryReason.text}</span>
                            </span>
                          ) : secondaryReason.kind === 'retry' ? (
                            <span className="text-amber-700 font-semibold max-w-[200px] truncate" title={secondaryReason.full}>{secondaryReason.text}</span>
                          ) : secondaryReason.kind === 'error' ? (
                            <span className="text-rose-700 font-semibold max-w-[200px] truncate" title={secondaryReason.full}>{secondaryReason.text}</span>
                          ) : (
                            <span className="text-slate-500 font-medium max-w-[200px] truncate" title={secondaryReason.full}>{secondaryReason.text}</span>
                          )
                        )}
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </div>

      {/* Desktop Table */}
      <div className="hidden md:block overflow-x-auto overflow-y-auto max-h-[calc(100vh-9rem)]">
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 sticky top-0 z-10 text-[11px] font-bold tracking-wider text-slate-500 uppercase border-b border-slate-200/80">
            <tr>
              <th className="px-2.5 py-3 whitespace-nowrap min-w-[115px]">Call & Time</th>
              <th className="px-2.5 py-3 whitespace-nowrap min-w-[130px]">Farmer & Contact</th>
              <th className="px-2.5 py-3 whitespace-nowrap min-w-[95px]">Village / District</th>
              <th className="px-2 py-3 whitespace-nowrap text-center min-w-[68px]">Language</th>
              <th className="px-2.5 py-3 whitespace-nowrap min-w-[165px]">Weather</th>
              <th className="px-2 py-3 whitespace-nowrap text-center min-w-[78px]">Attempts</th>
              <th className="px-2 py-3 whitespace-nowrap text-center min-w-[64px]">Duration</th>
              <th className="px-2.5 py-3 whitespace-nowrap min-w-[215px]">Call State &amp; Details</th>
              <th className="px-2.5 py-3 whitespace-nowrap text-right min-w-[100px]">Action</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {dateSections.map((section) => (
              <React.Fragment key={`desk-${section.dateKey || 'unknown'}`}>
                {section.calls.map((call) => {
                  const isSelected = selectedCallId === call.call_id;
                  const isToday = call.is_today ?? (isTodayDateStr(call.call_date) || isCallToday(call.call_date || call.created_at || call.call_timestamp));
                  const isPendingCb = isToday && (call.status === 'Callback Scheduled' || call.callback_status === 'pending');
                  const hasCallback = isPendingCb || (isToday && Boolean(call.scheduled_callback_time));
                  const isPastMissedCb = !isToday && (call.status === 'Callback Scheduled' || call.callback_status === 'missed' || call.callback_status === 'pending');
                  const attemptNumber = call.attempts_log?.length || (call.retry_count ? call.retry_count + 1 : 1);
                  const attemptLabel = call.is_test ? 'Test call' : `Attempt ${attemptNumber}/${call.max_attempts || 3}`;

                  return (
                    <tr
                      key={call.call_id}
                      onClick={() => openOrTick(call)}
                      className={`cursor-pointer transition-all h-[62px] ${
                        isSelected ? 'bg-blue-50/70 hover:bg-blue-50' : 'hover:bg-slate-50/70'
                      }`}
                    >
                      {/* Direction Arrow Badge (Arrow Only) + Call ID & Timestamp */}
                      <td className="px-2.5 py-2.5 whitespace-nowrap align-middle">
                        <div className="flex items-center gap-1.5">
                          {choosing && tick(call)}
                          <CallDirectionBadge call={call} compact />
                          <span className="font-bold text-slate-900 font-mono text-[11px]">{call.call_id}</span>
                        </div>
                        <div className="text-[10px] text-slate-500 flex items-center gap-1 mt-0.5">
                          <Clock className="w-3 h-3 text-slate-400 shrink-0" />
                          <span>{call.displayDateTime || call.call_timestamp || 'Just now'}</span>
                        </div>
                      </td>

                      {/* Farmer Details */}
                      <td className="px-2.5 py-2.5 whitespace-nowrap align-middle">
                        <div className="font-bold text-slate-900">{call.farmer_name}</div>
                        <div className="text-[10px] text-slate-500 font-mono mt-0.5">
                          {showPhoneNumber(call.phone_number || call.phone)}
                        </div>
                      </td>

                      {/* Village, then its district: never a made-up one (every farmer without a district showed Mandya, 18 Dec 2026) */}
                      <td className="px-2.5 py-2.5 whitespace-nowrap align-middle">
                        <div className="font-medium text-slate-800">{call.village || 'N/A'}</div>
                        <div className="text-[10px] text-slate-500 flex items-center gap-1 mt-0.5">
                          <MapPin className="w-2.5 h-2.5 text-slate-400 shrink-0" />
                          <span>{call.district || 'District not set'}</span>
                        </div>
                      </td>

                      {/* Primary Language (Neutral uniform color) */}
                      <td className="px-2 py-2.5 whitespace-nowrap text-center align-middle">
                        <span className="inline-flex items-center justify-center px-2 py-0.5 rounded-full font-bold text-[10px] bg-slate-100 text-slate-700 border border-slate-200">
                          {call.primary_language || 'Hindi'}
                        </span>
                      </td>

                      {/* Pictorial 4-Parameter Weather */}
                      <td className="px-2.5 py-2.5 whitespace-nowrap align-middle min-w-[165px]">
                        <WeatherVisualBadge call={call} compact />
                      </td>

                      {/* Dedicated Attempts Column */}
                      <td className="px-2 py-2.5 whitespace-nowrap text-center align-middle">
                        <span className={`inline-flex items-center justify-center font-mono text-[11px] font-bold px-2 py-0.5 rounded-md ${
                          attemptNumber > 1 ? 'bg-amber-50 text-amber-800 border border-amber-200' : 'bg-slate-100 text-slate-700'
                        }`}>
                          {attemptLabel}
                        </span>
                      </td>

                      {/* Dedicated Duration Column */}
                      <td className="px-2 py-2.5 whitespace-nowrap text-center align-middle text-slate-600 font-mono text-[11px] font-medium">
                        {formatDuration(call.duration_seconds || call.duration_sec)}
                      </td>

                      {/* Unified Call State (ACK-76) or legacy Status fallback, plus concise details */}
                      <td className="px-2.5 py-2.5 whitespace-nowrap align-middle min-w-[215px]">
                        {(() => {
                          const distinctOutcome = getDistinctOutcome(call);
                          const secondaryReason = getSecondaryReason(call, isToday, isPastMissedCb, hasCallback);
                          const showSmsSent = Number(call.messages_sent || 0) > 0 || Boolean(call.message_sent);
                          const sentLabel = messageSentLabel(call);
                          const hasSecondary = Boolean(distinctOutcome || secondaryReason);
                          return (
                            <div>
                              <div className="flex items-center justify-between gap-2 flex-nowrap">
                                <div className="flex items-center gap-1.5 flex-nowrap">
                                  {call.call_state ? (
                                    <span
                                      className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-bold border whitespace-nowrap shrink-0 ${getCallStateBadgeClass(call.call_state)}`}
                                      title={call.state_updated_at ? `Updated ${call.state_updated_at}` : 'Current call state'}
                                    >
                                      {call.call_state_display || (call.call_state_name ? `${call.call_state} — ${call.call_state_name}` : call.call_state)}
                                    </span>
                                  ) : (
                                    getStatusBadge(
                                      isPastMissedCb ? 'Callback Missed' : call.status,
                                      isPastMissedCb ? 'Callback not placed in time' : call.disposition,
                                      call.skip_reason
                                    )
                                  )}
                                  {call.is_test && (
                                    <span className="px-1.5 py-0.5 rounded text-[9px] font-bold bg-violet-50 text-violet-700 border border-violet-200 whitespace-nowrap shrink-0">
                                      TEST
                                    </span>
                                  )}
                                </div>
                                {showSmsSent && (
                                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-sky-50 text-sky-700 border border-sky-200 whitespace-nowrap shrink-0 ml-auto" title={`${sentLabel} to the farmer`}>
                                    <MessageSquare className="w-2.5 h-2.5 text-sky-600 shrink-0" />
                                    <span>{sentLabel}</span>
                                  </span>
                                )}
                              </div>

                              {hasSecondary && (
                                <div className="mt-1.5 flex flex-col items-start gap-1 text-[10px]">
                                  {distinctOutcome && (
                                    <span
                                      className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-bold border ${getOutcomeBadgeClass(distinctOutcome)}`}
                                      title="ACK-75 conversation outcome"
                                    >
                                      {distinctOutcome}
                                    </span>
                                  )}
                                  {secondaryReason && (
                                    <div className="flex items-center gap-2 flex-nowrap">
                                      {secondaryReason.kind === 'callback' ? (
                                        <span className="inline-flex items-center gap-1 text-amber-800 font-semibold max-w-[200px] truncate" title={secondaryReason.full}>
                                          <Calendar className="w-2.5 h-2.5 text-amber-600 shrink-0" />
                                          <span className="truncate">{secondaryReason.text}</span>
                                        </span>
                                      ) : secondaryReason.kind === 'retry' ? (
                                        <span className="text-amber-700 font-semibold max-w-[200px] truncate" title={secondaryReason.full}>{secondaryReason.text}</span>
                                      ) : secondaryReason.kind === 'error' ? (
                                        <span className="text-rose-700 font-medium max-w-[200px] truncate" title={secondaryReason.full}>{secondaryReason.text}</span>
                                      ) : (
                                        <span className="text-slate-500 font-medium max-w-[200px] truncate" title={secondaryReason.full}>{secondaryReason.text}</span>
                                      )}
                                    </div>
                                  )}
                                </div>
                              )}
                            </div>
                          );
                        })()}
                      </td>

                      {/* Action / Inspect & Call Back */}
                      <td className="px-2.5 py-2.5 whitespace-nowrap text-right align-middle min-w-[100px]">
                        <div className="flex items-center justify-end gap-1.5">
                          {isPendingCb && onCallBack && (
                            <button
                              type="button"
                              onClick={(e) => {
                                e.stopPropagation();
                                onCallBack(call);
                              }}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-bold text-white bg-trust-green hover:bg-emerald-700 shadow-2xs transition-colors cursor-pointer shrink-0"
                              title="Call back now to fulfill this requested callback"
                            >
                              <PhoneCall className="w-3 h-3" />
                              <span>Call Back</span>
                            </button>
                          )}
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              onSelectCall(call);
                            }}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold text-trust-navy bg-slate-100 hover:bg-trust-navy hover:text-white transition-colors cursor-pointer shrink-0"
                          >
                            <span>Inspect</span>
                            <ChevronRight className="w-3 h-3" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </React.Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

export default CallHistoryTable;
