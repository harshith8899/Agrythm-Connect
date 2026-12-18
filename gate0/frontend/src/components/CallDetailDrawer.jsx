import React, { useState, useMemo } from 'react';
import { 
  X, 
  Phone, 
  PhoneCall,
  Languages,
  MapPin, 
  MessageSquare,
  Clock,
  Calendar,
  User,
  Bot,
  Info,
  UserCheck,
  ShieldCheck,
  History,
  AlertTriangle,
  Volume2,
  Download
} from 'lucide-react';
import CallPacketPanel from './CallPacketPanel';
import CancelQueuedCall from './CancelQueuedCall';

import {
  showPhoneNumber,
  getCallTranslation,
  getCallRecording,
  hasIndicScript,
  isTodayDateStr,
  isCallToday,
  shortenDisposition,
  getAdminUser,
  getAdminRole,
  getCaseDetail,
  getEligibleOwners,
  assignCase,
  resolveCase,
  closeCase,
  reopenCase,
  approveStopRequest,
  cancelCallbackCase,
  resumeFarmerCalls,
  getCallStateBadgeClass,
  getOutcomeBadgeClass,
} from '../utils';
import { CallDirectionBadge } from './CallDirectionBadge';
import { WeatherVisualBadge } from './WeatherVisualBadge';

const INDIC_FONTS = "'Noto Sans Kannada', 'Noto Sans Telugu', 'Noto Sans Devanagari', 'Nirmala UI', 'Mangal', Inter, system-ui, sans-serif";
const localTodayIso = () => {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};

const AttemptRowWithHover = ({ attempt, isCurrent, onSelect }) => {
  const [showTooltip, setShowTooltip] = useState(false);

  const durationStr = (() => {
    const s = parseInt(attempt.duration_seconds || attempt.duration_sec, 10);
    if (isNaN(s) || s <= 0) return '0s';
    const mins = Math.floor(s / 60);
    const secs = s % 60;
    return mins > 0 ? `${mins}m ${secs}s` : `${secs}s`;
  })();

  const weatherText = attempt.weather_temp
    ? `${attempt.weather_temp}°C · Rain: ${attempt.weather_rainfall ?? 0}% · Wind: ${attempt.weather_windspeed ?? 0}km/h`
    : (attempt.temperature ? `${attempt.temperature}` : 'No weather data');

  return (
    <div
      className={`relative p-3 rounded-xl border transition-all ${
        isCurrent
          ? 'bg-blue-50/70 border-blue-200 ring-1 ring-blue-300/40 shadow-2xs'
          : 'bg-slate-50/60 border-slate-200/80 hover:bg-white hover:border-slate-300 hover:shadow-2xs'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2.5 min-w-0 flex-1">
          <CallDirectionBadge direction={attempt.direction} callId={attempt.call_id} compact />
          <div className="min-w-0 flex-1">
            <div className="flex items-center gap-2 flex-wrap">
              <span className="font-mono font-bold text-xs text-slate-900">
                {attempt.call_id}
              </span>
              {attempt.call_type && (
                <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-white text-slate-700 border border-slate-200">
                  {attempt.call_type}
                </span>
              )}
              <span className="text-[10px] text-slate-500 font-mono">
                {attempt.created_at ? attempt.created_at.slice(0, 16).replace('T', ' ') : (attempt.call_date || '')}
              </span>
            </div>
            <div className="flex items-center gap-2 mt-0.5 text-[11px] text-slate-500 flex-wrap">
              <span className={`font-semibold shrink-0 ${
                attempt.status === 'Completed' || attempt.status === 'Answered'
                  ? 'text-emerald-700'
                  : (attempt.status === 'Retrying' || attempt.status === 'Unanswered' ? 'text-amber-700' : 'text-slate-700')
              }`}>
                {attempt.status}
              </span>
              {attempt.disposition && (
                <>
                  <span className="shrink-0">•</span>
                  <span className="text-slate-600 font-medium max-w-[210px] truncate" title={attempt.disposition}>
                    {shortenDisposition(attempt.disposition)}
                  </span>
                </>
              )}
              <span className="shrink-0">•</span>
              <span className="font-mono shrink-0">{durationStr}</span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          {isCurrent ? (
            <span className="px-2.5 py-1 rounded-lg text-[11px] font-bold bg-blue-100 text-blue-800 border border-blue-200">
              Active
            </span>
          ) : (
            <>
              <button
                type="button"
                onClick={onSelect}
                className="px-2.5 py-1 rounded-lg text-[11px] font-semibold text-trust-navy bg-white border border-slate-200 hover:bg-trust-navy hover:text-white transition-colors cursor-pointer shadow-2xs"
              >
                Inspect
              </button>

              {/* Hover Button for Note preview (only on other attempts with notes) */}
              {(attempt.summary || attempt.note) && (
                <div 
                  className="relative"
                  onMouseEnter={() => setShowTooltip(true)}
                  onMouseLeave={() => setShowTooltip(false)}
                >
                  <button
                    type="button"
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-semibold text-slate-600 bg-white border border-slate-200/90 hover:text-trust-navy hover:border-slate-300 hover:bg-slate-50 shadow-2xs transition-colors cursor-pointer"
                    title="Hover to preview attempt note"
                  >
                    <Info className="w-3.5 h-3.5 text-trust-navy" />
                    <span>Note</span>
                  </button>

                  {/* Hover Floating Popover with strictly the note (no redundant parameters) */}
                  {showTooltip && (
                    <div className="absolute right-0 bottom-full mb-2 z-50 w-72 p-3 rounded-xl bg-slate-900/95 backdrop-blur-md text-white shadow-xl text-xs space-y-1.5 pointer-events-none animate-in fade-in zoom-in-95 duration-150 border border-slate-800">
                      <div className="flex items-center justify-between text-[10px] text-slate-400 border-b border-slate-800 pb-1">
                        <span className="font-semibold uppercase tracking-wider">Attempt Note</span>
                        <span className="font-mono">{attempt.call_id}</span>
                      </div>
                      <p className="text-[11px] text-slate-200 leading-relaxed font-normal">
                        {attempt.summary || attempt.note}
                      </p>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
};

const CallDetailDrawerContent = ({ call, onClose, onCallBack, onRefreshData, allCalls = [], onSelectCall }) => {
  const [callingBack, setCallingBack] = useState(false);
  const [callNote, setCallNote] = useState(null);
  const [transcriptMode, setTranscriptMode] = useState('original');       // 'original' or 'translated'
  const [translation, setTranslation] = useState({ key: '', turns: null, error: '' });   // the English of one call's turns
  const [recording, setRecording] = useState({ key: '', loading: true, available: false, blobUrl: '', reason: '', error: '' });

  // The English is asked from the server when "Translate to English" is chosen. The key names the call and its length, so
  // another call, or new turns on this one, is never shown with an old answer.
  const translationKey = `${call?.call_id || ''}:${call?.transcript?.length || 0}`;
  React.useEffect(() => {
    if (transcriptMode !== 'translated' || !call?.call_id) return undefined;
    let stopped = false;
    getCallTranslation(call.call_id)
      .then((r) => { if (!stopped) setTranslation({ key: translationKey, turns: r?.turns || [], error: r?.error || '' }); })
      .catch((err) => { if (!stopped) setTranslation({ key: translationKey, turns: null, error: err.message || 'Could not translate' }); });
    return () => { stopped = true; };
  }, [transcriptMode, call?.call_id, translationKey]);
  const translated = translation.key === translationKey ? translation : null;
  const translating = transcriptMode === 'translated' && !translated;

  const recordingKey = `${call?.call_id || ''}:${call?.attempt_id || ''}`;
  React.useEffect(() => {
    if (!call?.call_id) return undefined;
    let cancelled = false;
    let createdUrl = '';
    getCallRecording(call.call_id)
      .then((res) => {
        if (res.blobUrl) createdUrl = res.blobUrl;
        if (cancelled) {
          if (createdUrl) {
            URL.revokeObjectURL(createdUrl);
            createdUrl = '';
          }
          return;
        }
        setRecording({
          key: recordingKey,
          loading: false,
          available: Boolean(res.available && res.blobUrl),
          blobUrl: res.blobUrl || '',
          reason: res.reason || '',
          error: '',
        });
      })
      .catch((err) => {
        if (!cancelled) {
          setRecording({
            key: recordingKey,
            loading: false,
            available: false,
            blobUrl: '',
            reason: '',
            error: err?.message || 'Could not load recording',
          });
        }
      });
    return () => {
      cancelled = true;
      if (createdUrl) URL.revokeObjectURL(createdUrl);
    };
  }, [call?.call_id, recordingKey]);
  const activeRecording = recording.key === recordingKey ? recording : { loading: true, available: false, blobUrl: '', reason: '', error: '' };


  const rawTranscript = call.transcript_preview || call.transcript || '';

  const formatDuration = (seconds) => {
    const s = parseInt(seconds, 10);
    if (isNaN(s) || s <= 0) return '0s';
    const mins = Math.floor(s / 60);
    const secs = s % 60;
    if (mins > 0) return `${mins}m ${secs}s`;
    return `${secs}s`;
  };

  const isToday = call.is_today ?? (isTodayDateStr(call.call_date) || isCallToday(call.call_date || call.created_at || call.call_timestamp));
  const isPendingCallback = isToday && (call.status === 'Callback Scheduled' || call.callback_status === 'pending');
  const isCallback = (isToday && (Boolean(call.scheduled_callback_time) || call.disposition === 'Callback Requested' || isPendingCallback)) || call.callback_status === 'pending';
  const isPastMissedCb = !isToday && (call.status === 'Callback Scheduled' || call.callback_status === 'missed' || call.callback_status === 'pending');
  const attempts = Array.isArray(call.attempts_log) ? call.attempts_log : [];

  // a weather call's case: state, owner, fallback message, stop requests, history (as in main, user 13 Dec 2026)
  const [caseDetail, setCaseDetail] = useState(null);
  const [eligibleOwners, setEligibleOwners] = useState([]);
  const [assignOpen, setAssignOpen] = useState(false);
  const [ownerInput, setOwnerInput] = useState('');
  const [resolutionNote, setResolutionNote] = useState('');
  const [verifyChecked, setVerifyChecked] = useState(false);
  const [verificationNote, setVerificationNote] = useState('');
  const [reopenReason, setReopenReason] = useState('');
  const [cancelReason, setCancelReason] = useState('');
  const [stopNote, setStopNote] = useState('');
  const [resumeReason, setResumeReason] = useState('');
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionSuccess, setActionSuccess] = useState('');

  const currentActor = getAdminUser() || '';
  const currentRole = getAdminRole() || 'ops_manager';
  const isOpsManager = currentRole === 'ops_manager';

  const loadCaseGovernance = React.useCallback(async () => {
    if (!call?.call_id) return;
    try {
      const [detail, owners] = await Promise.all([
        getCaseDetail(call.call_id).catch(() => null),
        getEligibleOwners().catch(() => []),
      ]);
      if (detail) setCaseDetail(detail);
      if (Array.isArray(owners)) setEligibleOwners(owners);
    } catch {
      // legacy/unmigrated row without /api/cases record
    }
  }, [call?.call_id]);

  React.useEffect(() => {
    let cancelled = false;
    if (!call?.call_id) return undefined;
    Promise.all([
      getCaseDetail(call.call_id).catch(() => null),
      getEligibleOwners().catch(() => []),
    ]).then(([detail, owners]) => {
      if (cancelled) return;
      if (detail) setCaseDetail(detail);
      if (Array.isArray(owners)) setEligibleOwners(owners);
    });
    return () => { cancelled = true; };
  }, [call?.call_id]);

  const currentState = caseDetail?.call_state || call.call_state || '';
  const currentStateName = caseDetail?.call_state_label || caseDetail?.call_state_name || call.call_state_name || '';
  const currentOutcome = caseDetail?.outcome ?? call.outcome ?? null;
  const assignedOwner = caseDetail?.assigned_owner ?? call.assigned_owner ?? '';
  const ownerOptions = React.useMemo(() => {
    const opts = [...eligibleOwners];
    if (currentActor && !opts.some((o) => o.owner === currentActor)) {
      opts.push({ owner: currentActor, role: currentRole });
    }
    return opts;
  }, [eligibleOwners, currentActor, currentRole]);
  const selectedNewOwner = ownerInput.trim();
  const isEligibleNewOwner = Boolean(
    selectedNewOwner &&
    selectedNewOwner !== assignedOwner &&
    ownerOptions.some((o) => o.owner === selectedNewOwner)
  );
  const canSaveAssign = !actionBusy && isEligibleNewOwner;
  const stateUpdatedAt = caseDetail?.updated_at || caseDetail?.state_updated_at || call.state_updated_at || '';
  const fallbackStatus = caseDetail?.fallback_status || call.fallback_status || '';
  const fallbackError = caseDetail?.fallback_error || call.fallback_error || '';
  const stopRequested = Boolean(caseDetail?.stop_request || caseDetail?.stop_requested || call.stop_requested || (call.stop_calls_requested === 'yes'));
  const stopApproved = Boolean((caseDetail?.stop_request?.status === 'approved') || caseDetail?.stop_approved || call.stop_approved);
  const linkedCallbacks = Array.isArray(caseDetail?.linked_callbacks)
    ? caseDetail.linked_callbacks
    : (Array.isArray(call?.linked_callbacks) ? call.linked_callbacks : []);
  const scheduledLinkedCb = linkedCallbacks.find((cb) => cb.call_state === 'S01') || linkedCallbacks[0];
  const linkedCallbackId = scheduledLinkedCb?.case_id || caseDetail?.linked_callback_id || call.linked_callback_id || '';
  const parentCaseId = caseDetail?.parent_case_id || call.parent_case_id || '';
  const cancellableCallbackId = (currentState === 'S01' && (Boolean(parentCaseId) || String(call.call_id || '').startsWith('CB-')))
    ? call.call_id
    : (scheduledLinkedCb?.call_state === 'S01' ? scheduledLinkedCb.case_id : '');
  const isAssignedOwner = Boolean(assignedOwner && currentActor && assignedOwner === currentActor);
  const stateHistory = Array.isArray(caseDetail?.history) ? caseDetail.history : [];
  const assignmentHistory = Array.isArray(caseDetail?.assignment_history) ? caseDetail.assignment_history : [];

  const runCaseAction = async (fn, successMsg) => {
    setActionBusy(true);
    setActionError('');
    setActionSuccess('');
    try {
      await fn();
      setActionSuccess(successMsg);
      await loadCaseGovernance();
      await onRefreshData?.();
    } catch (err) {
      setActionError(err?.message || 'Action failed');
    } finally {
      setActionBusy(false);
    }
  };

  // All calls / attempts made to this farmer strictly on the same day as the inspected call
  const { farmerAttempts, sameDayDateLabel } = useMemo(() => {
    if (!call) return { farmerAttempts: [], sameDayDateLabel: 'Today' };
    const todayIso = localTodayIso();
    const normDigits = (raw) => {
      const s = String(raw || '').trim();
      if (!s || s === 'N/A' || s.includes('*')) return '';
      const d = s.replace(/\D/g, '');
      return d.length >= 10 ? d.slice(-10) : '';
    };
    const fid = String(call.farmer_id || '').trim().toLowerCase();
    const phoneDigits = normDigits(call.phone_number || call.phone);
    const fname = String(call.farmer_name || '').trim().toLowerCase();
    const getCallDateString = (c) => {
      if (!c) return '';
      if (c.call_date && /^\d{4}-\d{2}-\d{2}/.test(c.call_date)) return c.call_date.slice(0, 10);
      if (c.date && /^\d{4}-\d{2}-\d{2}/.test(c.date)) return c.date.slice(0, 10);
      if (c.created_at && /^\d{4}-\d{2}-\d{2}/.test(c.created_at)) return c.created_at.slice(0, 10);
      if (c.call_timestamp && /^\d{4}-\d{2}-\d{2}/.test(c.call_timestamp)) return c.call_timestamp.slice(0, 10);
      const match = String(c.call_id || '').match(/\d{4}-\d{2}-\d{2}/);
      if (match) return match[0];
      if (c.is_today || isTodayDateStr(c.call_date) || isCallToday(c.call_date || c.created_at || c.call_timestamp)) {
        return todayIso;
      }
      return '';
    };
    const targetDate = getCallDateString(call) || todayIso;

    // 1. Collect all call logs for this farmer strictly on targetDate
    let sameDayCalls = [];
    if (Array.isArray(allCalls) && allCalls.length > 0 && (fid || phoneDigits || fname)) {
      sameDayCalls = allCalls.filter((c) => {
        const cfid = String(c.farmer_id || '').trim().toLowerCase();
        const cphone = normDigits(c.phone_number || c.phone);
        const cname = String(c.farmer_name || '').trim().toLowerCase();
        const matchFarmer =
          (fid && cfid && cfid === fid) ||
          (phoneDigits && cphone && cphone === phoneDigits) ||
          (!fid && !cfid && !phoneDigits && fname && cname === fname);
        if (!matchFarmer) return false;
        const cDate = getCallDateString(c);
        return cDate === targetDate;
      });
    }

    if (!sameDayCalls.some((c) => c.call_id === call.call_id)) {
      sameDayCalls.push(call);
    }

    // 2. If there are multiple separate calls on this day, show them all sorted newest first
    if (sameDayCalls.length > 1) {
      return {
        sameDayDateLabel: targetDate,
        farmerAttempts: sameDayCalls.sort((a, b) => {
          const da = a.created_at || a.time || a.call_timestamp || '';
          const db = b.created_at || b.time || b.call_timestamp || '';
          return db.localeCompare(da);
        }),
      };
    }

    // 3. Otherwise, expand individual retry attempts from attempts_log on this call if multiple exist
    const attemptsLog = Array.isArray(call.attempts_log) ? call.attempts_log : [];
    if (attemptsLog.length > 1) {
      return {
        sameDayDateLabel: targetDate,
        farmerAttempts: attemptsLog.map((att, idx) => {
          const attNum = att.attempt_number || idx + 1;
          const isCurrent = idx === attemptsLog.length - 1;
          return {
            ...call,
            call_id: `${call.call_id} (Attempt ${attNum})`,
            attempt_number: attNum,
            status: att.status || (isCurrent ? call.status : 'Retrying'),
            disposition: att.disposition || att.error_message || (isCurrent ? call.disposition : `Attempt ${attNum}`),
            duration_seconds: att.duration_seconds != null ? att.duration_seconds : 0,
            created_at: att.created_at || att.time || call.created_at,
            direction: att.direction || call.direction,
            isCurrent,
          };
        }).reverse(),
      };
    }

    return { sameDayDateLabel: targetDate, farmerAttempts: sameDayCalls };
  }, [call, allCalls]);
  const otherSameDayCount = farmerAttempts.filter((att) => !(att.call_id === call.call_id || att.isCurrent)).length;

  const lastAttempt = attempts.length > 0 ? attempts[attempts.length - 1] : null;
  const retryNote = (() => {
    if (!lastAttempt || !['Retrying', 'Unanswered', 'Not Confirmed', 'Failed'].includes(call.status)) return null;
    const attemptText = `attempt ${call.attempts_used || attempts.length} of ${call.max_attempts || 3}`;
    const when = call.next_attempt_at ? `Next try: ${call.next_attempt_at}.` : 'No attempts are left for today.';
    if (['No Answer or Rejected', 'Busy'].includes(lastAttempt.status)) {
      return { title: 'Not picked up or rejected', text: `The phone network reports a rejected call and an unpicked call the same way, so each counts as a missed attempt (${attemptText}). ${when}` };
    }
    if (lastAttempt.status === 'Answered' && call.understood_weather === 'no_response') {
      return { title: 'Farmer stayed silent', text: `The farmer picked up but did not say anything, so the agent ended the call (${attemptText}). ${when}` };
    }
    if (lastAttempt.status === 'Answered') {
      return { title: 'Picked up, not confirmed', text: `The farmer answered but did not confirm they understood the weather (${attemptText}). ${when}` };
    }
    if (lastAttempt.status === 'Failed') {
      return { title: 'Call could not be placed', text: `A provider or number problem. A failed call is retried once, then shown to the team (${attemptText}). ${when}` };
    }
    return null;
  })();

  let transcriptItems = [];
  if (Array.isArray(call.transcript)) {
    transcriptItems = call.transcript;
  } else if (typeof call.transcript === 'string') {
    try {
      const parsed = JSON.parse(call.transcript);
      if (Array.isArray(parsed)) transcriptItems = parsed;
    } catch {
      // plain string
    }
  }

  return (
    <>
      <div 
        onClick={onClose}
        className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-50 transition-opacity"
      />

      <aside className="fixed top-0 right-0 bottom-0 z-50 w-full max-w-2xl bg-white shadow-2xl flex flex-col border-l border-slate-200 animate-in slide-in-from-right duration-300">
        {/* Drawer Header with Incoming / Outgoing Arrow Badge */}
        <div className="p-5 border-b border-slate-100 flex items-center justify-between bg-slate-50/50">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <CallDirectionBadge call={call} />
              <span className="font-mono font-bold text-sm text-slate-900">
                {call.call_id}
              </span>
              <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
                {call.displayDateTime || call.call_timestamp || 'Active Call'}
              </span>
            </div>
            <p className="text-[11px] font-bold tracking-wider text-slate-500 uppercase mt-1">
              Call Inspection
            </p>
          </div>

          <button
            onClick={onClose}
            className="p-2 rounded-xl text-slate-400 hover:text-slate-600 hover:bg-slate-100 transition-colors cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Drawer Scrollable Content */}
        <div className="flex-1 overflow-y-auto p-5 md:p-6 space-y-6">
          {(call.status === 'In Call' || call.status === 'In Queue') && (
            <div className="p-4 rounded-2xl bg-blue-50 border border-blue-200 text-blue-900 text-xs font-semibold" role="status">
              {call.status === 'In Call' ? 'This call is in progress.' : 'This call is waiting in the queue.'} The result, transcript and weather appear here when it ends.
            </div>
          )}

          {/* A weather call's case, as before (user, 13 Dec 2026). Visit and advisory calls are handled on the Trust AI page. */}
          {!call.call_type && (<>
          {/* ACK-76 Case State, Ownership & Transition Audit */}
          <div className="p-4 rounded-2xl bg-white border border-slate-200/80 space-y-4 shadow-2xs">
            <div className="flex flex-wrap items-center justify-between gap-2 pb-2 border-b border-slate-100">
              <div>
                <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase flex items-center gap-1.5">
                  <ShieldCheck className="w-3.5 h-3.5 text-trust-navy" />
                  <span>Case State &amp; Ownership</span>
                </span>
                <div className="flex flex-wrap items-center gap-2 mt-1.5">
                  <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold border ${getCallStateBadgeClass(currentState)}`}>
                    {currentState ? `${currentState} — ${currentStateName}` : 'Unmigrated'}
                  </span>
                  {currentOutcome && (
                    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-bold border ${getOutcomeBadgeClass(currentOutcome)}`}>
                      Outcome: {currentOutcome}
                    </span>
                  )}
                </div>
              </div>
              <div className="text-right text-[11px] text-slate-500">
                {stateUpdatedAt && (
                  <div className="font-mono text-[10px] text-slate-400">
                    Updated: {stateUpdatedAt}
                  </div>
                )}
              </div>
            </div>

            {/* Compact Owner Row & Inline Assign / Change Form (Ops Manager only) */}
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/80 space-y-2.5">
              <div className="flex items-center justify-between gap-3 flex-wrap">
                <div className="flex items-center gap-2 text-xs min-w-0">
                  <span className="text-[10px] font-bold tracking-wider text-slate-500 uppercase">Owner</span>
                  <span className="inline-flex items-center gap-1 font-semibold text-slate-800 truncate">
                    <UserCheck className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                    <span>{assignedOwner || 'Unassigned'}</span>
                  </span>
                </div>
                {caseDetail && isOpsManager && !assignOpen && (
                  <button
                    type="button"
                    onClick={() => {
                      setActionError('');
                      setActionSuccess('');
                      setOwnerInput('');
                      setAssignOpen(true);
                    }}
                    className="px-2.5 py-1 rounded-lg bg-white border border-slate-200 text-trust-navy text-xs font-semibold hover:bg-slate-100 transition-colors cursor-pointer shrink-0"
                  >
                    {assignedOwner ? 'Change' : 'Assign'}
                  </button>
                )}
              </div>

              {caseDetail && isOpsManager && assignOpen && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (!canSaveAssign) return;
                    runCaseAction(
                      () => assignCase(call.call_id, {
                        owner: selectedNewOwner,
                        reason: assignedOwner ? 'Owner changed' : 'Owner assigned',
                        role: ownerOptions.find((o) => o.owner === selectedNewOwner)?.role || 'ops_manager',
                      }).then(() => {
                        setAssignOpen(false);
                        setOwnerInput('');
                      }),
                      `Assigned case to ${selectedNewOwner}`
                    );
                  }}
                  className="space-y-2.5 pt-2 border-t border-slate-200/80"
                >
                  <div className="space-y-1">
                    <label htmlFor="assign-owner-select" className="block text-[10px] font-bold tracking-wider text-slate-500 uppercase">
                      New Owner
                    </label>
                    <select
                      id="assign-owner-select"
                      value={ownerInput}
                      onChange={(e) => setOwnerInput(e.target.value)}
                      className="w-full px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-xs text-slate-800"
                      aria-label="Select new case owner"
                    >
                      <option value="">Select owner...</option>
                      {ownerOptions.map((o) => (
                        <option key={o.owner} value={o.owner} disabled={o.owner === assignedOwner}>
                          {o.owner} ({o.role}){o.owner === assignedOwner ? ' — current' : ''}
                        </option>
                      ))}
                    </select>
                  </div>
                  {actionError && (
                    <div className="p-2 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
                      <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                      <span>{actionError}</span>
                    </div>
                  )}
                  <div className="flex flex-wrap items-center justify-end gap-2">
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => {
                        setAssignOpen(false);
                        setOwnerInput('');
                        setActionError('');
                      }}
                      className="px-3 py-1.5 rounded-lg bg-white border border-slate-200 text-slate-700 text-xs font-semibold hover:bg-slate-100 disabled:opacity-40 cursor-pointer"
                    >
                      Cancel
                    </button>
                    <button
                      type="submit"
                      disabled={!canSaveAssign}
                      className="px-3 py-1.5 rounded-lg bg-trust-navy text-white text-xs font-semibold hover:bg-slate-800 disabled:opacity-40 cursor-pointer"
                    >
                      Save
                    </button>
                  </div>
                </form>
              )}
            </div>

            {(fallbackStatus || fallbackError || linkedCallbackId || parentCaseId || stopRequested || stopApproved) && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px]">
                {(fallbackStatus || fallbackError) && (
                  <div className={`p-2.5 rounded-xl border ${fallbackStatus === 'failed' ? 'bg-rose-50 border-rose-200 text-rose-800' : 'bg-indigo-50 border-indigo-200 text-indigo-800'}`}>
                    <span className="font-bold uppercase tracking-wider text-[9px] block">Fallback Channel</span>
                    <span>{fallbackStatus || 'sent'}{fallbackError ? ` — ${fallbackError}` : ''}</span>
                  </div>
                )}
                {(linkedCallbackId || parentCaseId) && (
                  <div className="p-2.5 rounded-xl border bg-amber-50 border-amber-200 text-amber-900">
                    <span className="font-bold uppercase tracking-wider text-[9px] block">
                      {parentCaseId ? 'Linked Parent Case' : 'Linked Scheduled Callback'}
                    </span>
                    <span className="font-mono font-semibold">{parentCaseId || linkedCallbackId}</span>
                  </div>
                )}
                {(stopRequested || stopApproved) && (
                  <div className="p-2.5 rounded-xl border bg-rose-50 border-rose-200 text-rose-900 sm:col-span-2">
                    <span className="font-bold uppercase tracking-wider text-[9px] block">Stop-Call Governance</span>
                    <span>
                      {stopApproved
                        ? 'Permanently suppressed by Operations approval (CSV imports will not resume automatically).'
                        : 'Stop-call requested by farmer — calls immediately suspended awaiting Operations approval.'}
                    </span>
                  </div>
                )}
              </div>
            )}

            {actionError && !assignOpen && (
              <div className="p-2.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>{actionError}</span>
              </div>
            )}
            {actionSuccess && (
              <div className="p-2.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-semibold">
                {actionSuccess}
              </div>
            )}

            {/* Role- & Ownership-Gated Actions */}
            {caseDetail && (
              <div className="space-y-3 pt-1">

                {currentState === 'S12' && (
                  <div className="p-3 rounded-xl bg-purple-50/60 border border-purple-200 space-y-2">
                    <div className="text-[10px] font-bold tracking-wider text-purple-800 uppercase">
                      Resolve Case (S12 → S13)
                    </div>
                    {isAssignedOwner ? (
                      <div className="flex flex-col sm:flex-row gap-2">
                        <input
                          type="text"
                          value={resolutionNote}
                          onChange={(e) => setResolutionNote(e.target.value)}
                          placeholder="Mandatory resolution summary..."
                          className="flex-1 px-2.5 py-1.5 rounded-lg border border-purple-200 bg-white text-xs text-slate-800"
                        />
                        <button
                          type="button"
                          disabled={actionBusy || !resolutionNote.trim()}
                          onClick={() => runCaseAction(
                            () => resolveCase(call.call_id, {
                              resolution_note: resolutionNote.trim(),
                              expected_version: caseDetail.version,
                            }).then(() => { setResolutionNote(''); }),
                            'Case resolved (S13)'
                          )}
                          className="px-3 py-1.5 rounded-lg bg-purple-700 text-white text-xs font-semibold hover:bg-purple-800 disabled:opacity-40 cursor-pointer"
                        >
                          Mark Resolved (S13)
                        </button>
                      </div>
                    ) : (
                      <p className="text-xs text-purple-800">
                        Only the currently assigned owner ({assignedOwner || 'Unassigned'}) can resolve this case.
                      </p>
                    )}
                  </div>
                )}

                {currentState === 'S13' && (
                  <div className="p-3 rounded-xl bg-teal-50/60 border border-teal-200 space-y-2.5">
                    <div className="text-[10px] font-bold tracking-wider text-teal-800 uppercase">
                      Final Verification &amp; Closure (S13 → S14 or Reopen → S12)
                    </div>
                    {isAssignedOwner ? (
                      <div className="space-y-2">
                        <label className="flex items-center gap-2 text-xs text-teal-900 font-medium cursor-pointer">
                          <input
                            type="checkbox"
                            checked={verifyChecked}
                            onChange={(e) => setVerifyChecked(e.target.checked)}
                            className="rounded border-teal-300"
                          />
                          <span>Final verification complete — issue confirmed resolved</span>
                        </label>
                        <div className="flex flex-col sm:flex-row gap-2">
                          <input
                            type="text"
                            value={verificationNote}
                            onChange={(e) => setVerificationNote(e.target.value)}
                            placeholder="Verification note..."
                            className="flex-1 px-2.5 py-1.5 rounded-lg border border-teal-200 bg-white text-xs text-slate-800"
                          />
                          <button
                            type="button"
                            disabled={actionBusy || !verifyChecked}
                            onClick={() => runCaseAction(
                              () => closeCase(call.call_id, {
                                verified: true,
                                verification_note: verificationNote.trim(),
                                expected_version: caseDetail.version,
                              }).then(() => { setVerificationNote(''); setVerifyChecked(false); }),
                              'Case verified and closed (S14)'
                            )}
                            className="px-3 py-1.5 rounded-lg bg-teal-700 text-white text-xs font-semibold hover:bg-teal-800 disabled:opacity-40 cursor-pointer"
                          >
                            Verify &amp; Close (S14)
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p className="text-xs text-teal-800">
                        Only the currently assigned owner ({assignedOwner || 'Unassigned'}) can verify and close this case.
                      </p>
                    )}

                    {(isAssignedOwner || isOpsManager) && (
                      <div className="flex flex-col sm:flex-row gap-2 pt-2 border-t border-teal-200/70">
                        <input
                          type="text"
                          value={reopenReason}
                          onChange={(e) => setReopenReason(e.target.value)}
                          placeholder="Reason to reopen to Awaiting Human (S12)..."
                          className="flex-1 px-2.5 py-1.5 rounded-lg border border-amber-200 bg-white text-xs text-slate-800"
                        />
                        <button
                          type="button"
                          disabled={actionBusy || !reopenReason.trim()}
                          onClick={() => runCaseAction(
                            () => reopenCase(call.call_id, {
                              reason: reopenReason.trim(),
                              expected_version: caseDetail.version,
                            }).then(() => { setReopenReason(''); }),
                            'Case reopened to Awaiting Human (S12)'
                          )}
                          className="px-3 py-1.5 rounded-lg bg-amber-600 text-white text-xs font-semibold hover:bg-amber-700 disabled:opacity-40 cursor-pointer"
                        >
                          Reopen Case (S12)
                        </button>
                      </div>
                    )}
                  </div>
                )}

                {currentState === 'S09' && (isOpsManager || isAssignedOwner) && (
                  <div className="p-3 rounded-xl bg-indigo-50/60 border border-indigo-200 flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={verificationNote}
                      onChange={(e) => setVerificationNote(e.target.value)}
                      placeholder="Optional note to close after fallback (S09 → S14)..."
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-indigo-200 bg-white text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => runCaseAction(
                        () => closeCase(call.call_id, {
                          verified: true,
                          verification_note: verificationNote.trim() || 'Fallback acknowledged',
                          expected_version: caseDetail.version,
                        }).then(() => { setVerificationNote(''); }),
                        'Fallback case closed (S14)'
                      )}
                      className="px-3 py-1.5 rounded-lg bg-indigo-700 text-white text-xs font-semibold hover:bg-indigo-800 disabled:opacity-40 cursor-pointer"
                    >
                      Close Fallback Case (S14)
                    </button>
                  </div>
                )}

                {cancellableCallbackId && (isOpsManager || isAssignedOwner) && (
                  <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={cancelReason}
                      onChange={(e) => setCancelReason(e.target.value)}
                      placeholder="Mandatory reason to cancel scheduled callback..."
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-amber-200 bg-white text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      disabled={actionBusy || !cancelReason.trim()}
                      onClick={() => runCaseAction(
                        () => cancelCallbackCase(cancellableCallbackId, { reason: cancelReason.trim() })
                          .then(() => { setCancelReason(''); }),
                        'Scheduled callback cancelled (S14)'
                      )}
                      className="px-3 py-1.5 rounded-lg bg-amber-700 text-white text-xs font-semibold hover:bg-amber-800 disabled:opacity-40 cursor-pointer"
                    >
                      Cancel Callback
                    </button>
                  </div>
                )}

                {isOpsManager && stopRequested && !stopApproved && (
                  <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={stopNote}
                      onChange={(e) => setStopNote(e.target.value)}
                      placeholder="Approval note for permanent suppression..."
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-rose-200 bg-white text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      disabled={actionBusy}
                      onClick={() => runCaseAction(
                        () => approveStopRequest(call.call_id, { note: stopNote.trim() || 'Ops approved stop request' })
                          .then(() => { setStopNote(''); }),
                        'Stop-call request approved permanently'
                      )}
                      className="px-3 py-1.5 rounded-lg bg-rose-700 text-white text-xs font-semibold hover:bg-rose-800 disabled:opacity-40 cursor-pointer"
                    >
                      Approve Stop-Call
                    </button>
                  </div>
                )}

                {isOpsManager && stopApproved && (
                  <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 flex flex-col sm:flex-row gap-2">
                    <input
                      type="text"
                      value={resumeReason}
                      onChange={(e) => setResumeReason(e.target.value)}
                      placeholder="Mandatory reason to resume suppressed farmer calls..."
                      className="flex-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white text-xs text-slate-800"
                    />
                    <button
                      type="button"
                      disabled={actionBusy || !resumeReason.trim()}
                      onClick={() => runCaseAction(
                        () => resumeFarmerCalls(call.farmer_id, { reason: resumeReason.trim() })
                          .then(() => { setResumeReason(''); }),
                        'Farmer calls resumed with audit record'
                      )}
                      className="px-3 py-1.5 rounded-lg bg-emerald-700 text-white text-xs font-semibold hover:bg-emerald-800 disabled:opacity-40 cursor-pointer"
                    >
                      Resume Farmer Calls
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* State Transition & Assignment History */}
            {(stateHistory.length > 0 || assignmentHistory.length > 0) && (
              <div className="space-y-3 pt-2 border-t border-slate-100">
                {stateHistory.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[10px] font-bold tracking-wider text-slate-400 uppercase flex items-center gap-1.5">
                      <History className="w-3 h-3" />
                      <span>State Transition Audit ({stateHistory.length})</span>
                    </div>
                    <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1">
                      {stateHistory.map((h) => (
                        <div key={h.history_id} className="p-2 rounded-xl bg-slate-50 border border-slate-200/70 text-[11px] flex items-start justify-between gap-2">
                          <div>
                            <div className="font-semibold text-slate-800">
                              {h.previous_state ? `${h.previous_state} → ${h.new_state || h.requested_state || ''}` : (h.new_state || h.requested_state || '')}
                              {h.record_status && h.record_status !== 'accepted' && (
                                <span className={`ml-1.5 px-1.5 py-0.2 rounded text-[9px] font-bold uppercase ${h.record_status === 'rejected' ? 'bg-rose-100 text-rose-700' : 'bg-slate-200 text-slate-700'}`}>
                                  {h.record_status}
                                </span>
                              )}
                              <span className="ml-2 font-normal text-slate-500">({h.actor_id} · {h.actor_role})</span>
                            </div>
                            <div className="text-slate-600">{h.reason}</div>
                          </div>
                          <span className="font-mono text-[10px] text-slate-400 shrink-0">
                            {String(h.transition_at || '').slice(0, 19).replace('T', ' ')}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {assignmentHistory.length > 0 && (
                  <div className="space-y-1.5">
                    <div className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                      Assignment Audit ({assignmentHistory.length})
                    </div>
                    <div className="space-y-1">
                      {assignmentHistory.map((a) => (
                        <div key={a.id} className="p-2 rounded-xl bg-slate-50 border border-slate-200/70 text-[11px] flex items-start justify-between gap-2">
                          <div>
                            <span className="font-semibold text-slate-800">
                              {a.previous_owner || 'Unassigned'} → {a.new_owner}
                            </span>
                            <span className="text-slate-500"> by {a.changed_by}</span>
                            {a.reason && <div className="text-slate-600">{a.reason}</div>}
                          </div>
                          <span className="font-mono text-[10px] text-slate-400 shrink-0">
                            {String(a.changed_at || '').slice(0, 19).replace('T', ' ')}
                          </span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
          </>)}

          {/* Farmer Profile Card */}
          <div className="p-4 rounded-2xl bg-slate-50 border border-slate-200/80">
            <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
              Farmer Profile & Contact
            </span>
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mt-2">
              <div className="flex items-center gap-3">
                <div className="w-11 h-11 rounded-2xl bg-trust-navy text-white flex items-center justify-center font-bold text-base shadow-xs">
                  {(call.farmer_name || 'F').charAt(0)}
                </div>
                <div>
                  <h4 className="text-base font-bold text-slate-900">
                    {call.farmer_name || 'Unassigned'}
                  </h4>
                  <div className="flex items-center gap-2 text-xs text-slate-500 mt-0.5">
                    <span className="flex items-center gap-1">
                      <Phone className="w-3 h-3 text-slate-400" />
                      <span className="font-mono">{showPhoneNumber(call?.phone_number || call?.phone)}</span>
                    </span>
                    <span>•</span>
                    <span className="flex items-center gap-1">
                      <MapPin className="w-3 h-3 text-slate-400" />
                      {[call.village, call.district].filter(Boolean).join(', ') || 'N/A'}
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2">
                <span className="px-2.5 py-1 rounded-xl text-xs font-semibold bg-slate-100 text-slate-700 border border-slate-200">
                  {call.primary_language || 'Hindi'}
                </span>
                <span className="px-2.5 py-1 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-semibold text-trust-green font-mono">
                  {call.farmer_id || 'N/A'}
                </span>
                <span className="px-2.5 py-1 rounded-xl bg-slate-100 border border-slate-200 text-xs font-semibold text-slate-700 flex items-center gap-1 font-mono">
                  <Clock className="w-3 h-3 text-slate-400" />
                  {formatDuration(call.duration_seconds || call.duration_sec)}
                </span>
              </div>
            </div>
          </div>

          <CancelQueuedCall call={call} />

          <CallPacketPanel packet={call.call_packet} />

          {/* Same-Day Calls to This Farmer */}
          {farmerAttempts.length > 0 && (
            <div className="p-4 rounded-2xl bg-white border border-slate-200/80 space-y-3 shadow-2xs">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div>
                  <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                    Same-Day Calls to This Farmer
                  </span>
                  <h4 className="text-xs font-bold text-slate-800 mt-0.5">
                    {call.farmer_name || `Farmer ${call.farmer_id}`} • {sameDayDateLabel}
                  </h4>
                </div>
                <span className="text-[11px] text-slate-600 font-semibold px-2.5 py-0.5 rounded-full bg-slate-100 border border-slate-200 font-mono">
                  {otherSameDayCount > 0
                    ? `${otherSameDayCount} other call${otherSameDayCount === 1 ? '' : 's'} on ${sameDayDateLabel}`
                    : `${farmerAttempts.length} call on ${sameDayDateLabel}`}
                </span>
              </div>

              <div className="space-y-2">
                {farmerAttempts.map((att) => (
                  <AttemptRowWithHover
                    key={att.call_id}
                    attempt={att}
                    isCurrent={att.call_id === call.call_id || att.isCurrent}
                    onSelect={() => onSelectCall && onSelectCall(att)}
                  />
                ))}
              </div>
              {otherSameDayCount === 0 && (
                <p className="text-[11px] text-slate-500">
                  No other calls were made to this farmer on {sameDayDateLabel}.
                </p>
              )}
            </div>
          )}

          {/* Callback Requested Highlight (Active for Today) */}
          {isCallback && isToday && (
            <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-amber-900 font-bold text-xs uppercase tracking-wider">
                  <Calendar className="w-4 h-4 text-amber-700" />
                  <span>Specific Reschedule / Callback Requested</span>
                </div>
                {isPendingCallback && onCallBack && (
                  <button
                    onClick={async () => {
                      setCallingBack(true);
                      setCallNote(null);
                      try {
                        await onCallBack(call);
                        setCallNote({ ok: true, text: 'Callback call placed. Result will update shortly.' });
                      } catch (err) {
                        setCallNote({ ok: false, text: err.message || 'Call failed' });
                      } finally {
                        setCallingBack(false);
                      }
                    }}
                    disabled={callingBack}
                    className="h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 bg-trust-green text-white text-xs font-semibold hover:bg-emerald-700 shadow-2xs transition-colors cursor-pointer disabled:opacity-50"
                  >
                    <PhoneCall className={`w-3.5 h-3.5 ${callingBack ? 'animate-pulse' : ''}`} />
                    <span>{callingBack ? 'Calling...' : 'Call Back Now'}</span>
                  </button>
                )}
              </div>
              <div className="flex items-center justify-between text-xs pt-1">
                <span className="text-amber-800">Scheduled Callback Slot:</span>
                <span className="font-bold font-mono text-amber-900 bg-amber-100 px-2.5 py-0.5 rounded-lg border border-amber-300">
                  {call.scheduled_callback_time || 'Callback Pending'}
                </span>
              </div>
              <p className="text-[11px] text-amber-700 leading-relaxed pt-0.5">
                Callback status: <strong>{call.callback_status || 'pending'}</strong>
                {call.callback_requested_text ? ` (the farmer said: ${call.callback_requested_text})` : ''}. One call is placed at that time and it is not retried.
              </p>
              {callNote && (
                <div className={`p-2 rounded-lg text-xs font-semibold ${callNote.ok ? 'bg-emerald-100 text-trust-green border border-emerald-200' : 'bg-rose-100 text-rose-700 border border-rose-200'}`}>
                  {callNote.text}
                </div>
              )}
            </div>
          )}

          {/* Missed Callback on Past Day (Does not carry over to next day) */}
          {isPastMissedCb && (
            <div className="p-4 rounded-2xl bg-rose-50 border border-rose-200 space-y-1.5">
              <div className="flex items-center gap-2 text-rose-900 font-bold text-xs uppercase tracking-wider">
                <Clock className="w-4 h-4 text-rose-600" />
                <span>Callback Not Placed in Time</span>
              </div>
              <p className="text-xs text-rose-800 leading-relaxed">
                A callback was requested for {call.scheduled_callback_time || 'that day'}{call.callback_requested_text ? ` (${call.callback_requested_text})` : ''}, but could not be completed within the day. In accordance with telephony retry rules, callbacks do not continue into the next day.
              </p>
            </div>
          )}

          {retryNote && (
            <div className="p-4 rounded-2xl bg-amber-50 border border-amber-200 space-y-1">
              <span className="text-[10px] font-bold tracking-wider text-amber-800 uppercase">
                {retryNote.title}
              </span>
              <p className="text-xs text-amber-900 leading-relaxed">{retryNote.text}</p>
            </div>
          )}

          {(call.summary || call.understood_weather || call.note || call.call_mode || call.spray_record?.length > 0) && (
            <div className="p-4 rounded-2xl bg-white border border-slate-200/80 space-y-2">
              <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                Call Result
              </span>
              {call.summary && (
                <p className="text-xs text-slate-700 leading-relaxed">{call.summary}</p>
              )}
              <div className="flex flex-wrap gap-2 text-[11px]">
                {call.understood_weather && (
                  <span className="px-2.5 py-0.5 rounded-full border bg-slate-50 border-slate-200 text-slate-700 font-semibold">
                    Understood: {call.understood_weather}
                  </span>
                )}
                {call.stop_calls_requested === 'yes' && (
                  <span className="px-2.5 py-0.5 rounded-full border bg-rose-50 border-rose-200 text-rose-700 font-semibold">
                    Asked to stop calls
                  </span>
                )}
                {call.call_mode && (
                  <span className="px-2.5 py-0.5 rounded-full border bg-slate-50 border-slate-200 text-slate-500 font-semibold">
                    {call.call_mode}
                  </span>
                )}
              </div>
              {call.spray_record?.length > 0 && (
                <ul className="text-[11px] text-slate-600 space-y-0.5">
                  {call.spray_record.map((line) => <li key={line}>{line}</li>)}
                </ul>
              )}
              {call.note && call.note.trim() !== String(call.summary || '').trim() && (
                <p className="text-[11px] text-slate-500 break-words">{call.note}</p>
              )}
            </div>
          )}

          {/* Pictorial 4-Parameter Weather Card */}
          <WeatherVisualBadge call={call} />

          {/* Conversation */}
          <div className="p-4 rounded-2xl bg-white border border-slate-200/80 space-y-3.5">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 pb-2 border-b border-slate-100">
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase">Conversation</span>
                {(call.language || call.primary_language) && (
                  <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700">
                    {call.language || call.primary_language}
                  </span>
                )}
              </div>

              <div className="inline-flex items-center p-0.5 rounded-lg bg-slate-100 border border-slate-200/60 text-[11px] self-start sm:self-auto">
                <button
                  type="button"
                  onClick={() => setTranscriptMode('original')}
                  className={`px-2.5 py-1 rounded-md transition-all cursor-pointer ${
                    transcriptMode === 'original'
                      ? 'bg-white text-trust-navy shadow-xs font-bold'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  Original
                </button>
                <button
                  type="button"
                  onClick={() => setTranscriptMode('translated')}
                  className={`px-2.5 py-1 rounded-md transition-all cursor-pointer flex items-center gap-1.5 ${
                    transcriptMode === 'translated'
                      ? 'bg-white text-trust-navy shadow-xs font-bold'
                      : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  <Languages className={`w-3 h-3 text-trust-green ${translating ? 'animate-spin' : ''}`} />
                  {translating ? 'Translating...' : 'Translate to English'}
                </button>
              </div>
            </div>

            {transcriptMode === 'translated' && translated?.error && (
              <div className="p-2.5 rounded-xl bg-amber-50/80 border border-amber-200 text-amber-900 text-xs flex items-center gap-2">
                <Info className="w-4 h-4 text-amber-600 shrink-0" />
                <span>{translated.error} Lines without English are shown as spoken.</span>
              </div>
            )}

            {transcriptItems.length > 0 ? (
              <div className="space-y-3 pt-1">
                {transcriptItems.map((turn, idx) => {
                  const rawSpeaker = turn.speaker || turn.role || turn.author || (idx % 2 === 0 ? 'Agent' : 'Farmer');
                  const isAgent = /agent|bot|assistant/i.test(rawSpeaker);
                  const isSystem = /system|notice/i.test(rawSpeaker);
                  const text = String(turn.text || turn.content || turn.message || (typeof turn === 'string' ? turn : ''))
                    .replace(/\s*\n\s*/g, '\n').trim();
                  if (!text) return null;

                  if (isSystem) {
                    return (
                      <div key={idx} className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs">
                        <strong>Note:</strong> {text}
                      </div>
                    );
                  }

                  const english = transcriptMode === 'translated' ? translated?.turns?.[idx]?.english : '';
                  const renderedText = english || text;                    // never a guess: the server's English, or as spoken

                  return (
                    <div key={idx} className={`flex gap-2.5 ${isAgent ? 'items-start' : 'items-start flex-row-reverse'}`}>
                      <div className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 shadow-2xs ${
                        isAgent ? 'bg-trust-navy text-white' : 'bg-emerald-600 text-white'
                      }`}>
                        {isAgent ? <Bot className="w-4 h-4" /> : <User className="w-4 h-4" />}
                      </div>
                      <div className={`px-3.5 py-3 rounded-2xl max-w-[85%] shadow-2xs ${
                        isAgent
                          ? 'bg-slate-50 text-slate-800 border border-slate-200/60 rounded-tl-xs'
                          : 'bg-emerald-50/80 text-emerald-950 border border-emerald-200/80 rounded-tr-xs'
                      }`}>
                        <div className="flex items-center justify-between gap-3 mb-1">
                          <span className="font-bold text-[10px] uppercase tracking-wider text-slate-400">
                            {isAgent ? 'Agent' : (call.farmer_name || 'Farmer')}
                          </span>
                          {english && english !== text && hasIndicScript(text) && (
                            <span className="text-[9px] font-medium px-1.5 py-0.2 rounded bg-white text-slate-500 border border-slate-200 shadow-2xs">
                              English translation
                            </span>
                          )}
                        </div>
                        <p
                          lang={english ? 'en' : undefined}
                          className="whitespace-pre-line text-[14px] leading-7 break-words"
                          style={{ fontFamily: INDIC_FONTS }}
                        >
                          {renderedText}
                        </p>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : rawTranscript ? (
              <div 
                className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-800 leading-7 whitespace-pre-line" 
                style={{ fontFamily: INDIC_FONTS }}
              >
                {transcriptMode === 'translated' && translated?.turns?.[0]?.english
                  ? translated.turns.map(t => `${t.speaker ? t.speaker + ': ' : ''}${t.english || t.text}`).join('\n')
                  : String(rawTranscript)}
              </div>
            ) : (
              <div className="p-6 text-center border border-dashed border-slate-200 rounded-xl bg-slate-50/50 text-slate-400 text-xs">
                <MessageSquare className="w-5 h-5 mx-auto mb-1.5 text-slate-400" />
                No conversation was recorded for this call (it may not have been picked up).
              </div>
            )}
          </div>

          {/* Call Recording (Always shown at the bottom after Transcription) */}
          <div className="p-4 rounded-2xl bg-white border border-slate-200/80 space-y-3 shadow-2xs">
            <div className="flex items-center justify-between gap-2 pb-2 border-b border-slate-100">
              <span className="text-[10px] font-bold tracking-wider text-slate-400 uppercase flex items-center gap-1.5">
                <Volume2 className="w-3.5 h-3.5 text-trust-navy" />
                <span>Call Recording</span>
              </span>
              {activeRecording.available && (
                <a
                  href={activeRecording.blobUrl}
                  download={`${call.call_id || 'call'}-recording.wav`}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-semibold transition-colors"
                >
                  <Download className="w-3 h-3" />
                  <span>Download WAV</span>
                </a>
              )}
            </div>

            {activeRecording.loading ? (
              <div className="p-3 rounded-xl bg-slate-50 border border-slate-200/70 text-xs text-slate-500 animate-pulse">
                Loading call recording...
              </div>
            ) : activeRecording.available ? (
              <div className="space-y-2">
                <audio
                  controls
                  preload="metadata"
                  src={activeRecording.blobUrl}
                  className="w-full h-10"
                  aria-label="Call recording audio player"
                />
              </div>
            ) : activeRecording.error ? (
              <div className="p-3 rounded-xl bg-amber-50/80 border border-amber-200 text-amber-900 text-xs flex items-center gap-2">
                <Info className="w-4 h-4 text-amber-600 shrink-0" />
                <span>{activeRecording.error}</span>
              </div>
            ) : (
              <div className="p-4 text-center border border-dashed border-slate-200 rounded-xl bg-slate-50/50 text-slate-500 text-xs">
                <Volume2 className="w-4 h-4 mx-auto mb-1 text-slate-400" />
                {activeRecording.reason || 'No audio recording available for this call.'}
              </div>
            )}
          </div>
        </div>
      </aside>
    </>
  );
};

// the hooks above run only when there is a call: the drawer is closed (null) without them
export const CallDetailDrawer = (props) => (props.call ? <CallDetailDrawerContent key={props.call.call_id} {...props} /> : null);

export default CallDetailDrawer;
