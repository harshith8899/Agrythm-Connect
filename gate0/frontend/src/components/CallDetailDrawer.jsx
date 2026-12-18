import React, { useState, useMemo } from 'react';
import { 
  X, 
  ArrowLeft,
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
  Volume2,
  Download
} from 'lucide-react';
import CallPacketPanel from './CallPacketPanel';
import CancelQueuedCall from './CancelQueuedCall';

import {
  maskPhoneNumber,
  getCallTranslation,
  getCallRecording,
  hasIndicScript,
  isTodayDateStr,
  isCallToday,
  shortenDisposition,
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
                    onClick={(e) => {
                      e.stopPropagation();
                      setShowTooltip((prev) => !prev);
                    }}
                    aria-expanded={showTooltip}
                    className="inline-flex items-center gap-1 px-2 py-1 rounded-lg text-[11px] font-semibold text-slate-600 bg-white border border-slate-200/90 hover:text-trust-navy hover:border-slate-300 hover:bg-slate-50 shadow-2xs transition-colors cursor-pointer"
                    title="View attempt note"
                  >
                    <Info className="w-3.5 h-3.5 text-trust-navy" />
                    <span>Note</span>
                  </button>

                  {showTooltip && (
                    <div className="absolute right-0 bottom-full mb-2 z-50 w-64 sm:w-72 max-w-[calc(100vw-2.5rem)] p-3 rounded-xl bg-slate-900/95 backdrop-blur-md text-white shadow-xl text-xs space-y-1.5 border border-slate-800">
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

const CallDetailDrawerContent = ({ call, onClose, onCallBack, allCalls = [], onSelectCall }) => {
  const [callingBack, setCallingBack] = useState(false);
  const [callNote, setCallNote] = useState(null);
  const [mobileTab, setMobileTab] = useState('summary');                // 'summary' | 'transcript' | 'history'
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

      <aside className="fixed top-0 right-0 bottom-0 h-dvh z-50 w-full max-w-2xl bg-white shadow-2xl flex flex-col border-l border-slate-200 animate-in slide-in-from-right duration-300">
        {/* Native app-like header: Back arrow on mobile, X on desktop */}
        <div
          className="px-3 py-3 sm:p-5 border-b border-slate-100 flex items-center justify-between gap-2 bg-white/95 backdrop-blur shrink-0"
          style={{ paddingTop: 'max(0.75rem, env(safe-area-inset-top))' }}
        >
          <div className="flex items-center gap-2 min-w-0">
            <button
              onClick={onClose}
              aria-label="Back to calls"
              className="sm:hidden h-9 w-9 rounded-xl text-slate-700 hover:bg-slate-100 inline-flex items-center justify-center shrink-0 cursor-pointer"
            >
              <ArrowLeft className="w-5 h-5" />
            </button>
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5 sm:gap-2">
                <CallDirectionBadge call={call} compact />
                <span className="font-bold text-sm text-slate-900 truncate sm:hidden">
                  {call.farmer_name || call.call_id}
                </span>
                <span className="hidden sm:inline font-mono font-bold text-sm text-slate-900">
                  {call.call_id}
                </span>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200">
                  {call.displayDateTime || call.call_timestamp || 'Active Call'}
                </span>
              </div>
              <p className="hidden sm:block text-[11px] font-bold tracking-wider text-slate-500 uppercase mt-1">
                Call Inspection
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            aria-label="Close call details"
            className="hidden sm:inline-flex p-2 rounded-xl text-slate-500 hover:text-slate-700 hover:bg-slate-100 transition-colors cursor-pointer shrink-0"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Phone segmented tabs */}
        <div className="sm:hidden px-3 py-2 border-b border-slate-100 bg-slate-50/75 grid grid-cols-3 gap-1 shrink-0" role="tablist" aria-label="Call detail sections">
          {[
            ['summary', 'Summary'],
            ['transcript', 'Transcript'],
            ['history', 'History'],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={mobileTab === id}
              onClick={() => setMobileTab(id)}
              className={`h-8 rounded-lg text-xs font-semibold transition-all cursor-pointer ${
                mobileTab === id
                  ? 'bg-white text-trust-navy shadow-2xs border border-slate-200/70'
                  : 'text-slate-500 hover:text-trust-navy'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {/* Drawer Scrollable Content */}
        <div
          className="flex-1 overflow-y-auto p-2.5 sm:p-5 md:p-6 space-y-2.5 sm:space-y-6"
          style={{ paddingBottom: 'max(1.5rem, env(safe-area-inset-bottom))' }}
        >
          {(call.status === 'In Call' || call.status === 'In Queue') && (
            <div className="p-3.5 rounded-2xl bg-blue-50 border border-blue-200 text-blue-900 text-xs font-semibold" role="status">
              {call.status === 'In Call' ? 'This call is in progress.' : 'This call is waiting in the queue.'} The result, transcript and weather appear here when it ends.
            </div>
          )}

          {/* Farmer Profile Card (Summary & Audio tab on mobile) */}
          <div className={`${mobileTab === 'summary' ? 'block' : 'hidden sm:block'} p-3.5 sm:p-4 rounded-2xl bg-slate-50/75 border border-slate-200/70`}>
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
                      <span className="font-mono">{maskPhoneNumber(call?.phone_number || call?.phone)}</span>
                    </span>
                    <span>•</span>
                    <span className="flex items-center gap-1">
                      <MapPin className="w-3 h-3 text-slate-400" />
                      {call.village || 'N/A'}, {call.district || 'Mandya'}
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap">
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

          <div className={mobileTab === 'history' ? 'block space-y-2.5 sm:space-y-6' : 'hidden sm:block sm:space-y-6'}>
            <CancelQueuedCall call={call} />

            <CallPacketPanel packet={call.call_packet} />

            {/* Same-Day Calls to This Farmer */}
            {farmerAttempts.length > 0 && (
              <div className="p-3.5 sm:p-4 rounded-2xl bg-slate-50/75 sm:bg-white border border-slate-200/70 space-y-2.5 sm:space-y-3 shadow-2xs">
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
          </div>

          <div className={mobileTab === 'summary' ? 'block space-y-4 sm:space-y-6' : 'hidden sm:block sm:space-y-6'}>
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
                      className="hidden sm:inline-flex h-9 px-3.5 rounded-xl justify-center whitespace-nowrap items-center gap-1.5 bg-trust-green text-white text-xs font-semibold hover:bg-emerald-700 shadow-2xs transition-colors cursor-pointer disabled:opacity-50"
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
          </div>

          {/* Conversation */}
          <div className={`${mobileTab === 'transcript' ? 'block' : 'hidden sm:block'} p-4 rounded-2xl bg-white border border-slate-200/80 space-y-3.5`}>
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

          {/* Call Recording (Always shown at the bottom after Transcription on desktop; in Summary & Audio tab on phones) */}
          <div className={`${mobileTab === 'summary' ? 'block' : 'hidden sm:block'} p-4 rounded-2xl bg-white border border-slate-200/80 space-y-3 shadow-2xs`}>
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

        {/* Sticky mobile quick Call Back footer */}
        {onCallBack && call?.farmer_id && (
          <div
            className="sm:hidden px-3.5 py-2.5 border-t border-slate-200 bg-white/95 backdrop-blur flex items-center justify-between gap-2 shrink-0"
            style={{ paddingBottom: 'max(0.625rem, env(safe-area-inset-bottom))' }}
          >
            {callNote ? (
              <span className={`text-xs font-semibold truncate ${callNote.ok ? 'text-emerald-700' : 'text-rose-700'}`}>
                {callNote.text}
              </span>
            ) : (
              <span className="text-xs text-slate-500 truncate">Need to reach {call.farmer_name || 'farmer'}?</span>
            )}
            <button
              type="button"
              onClick={async () => {
                setCallingBack(true);
                setCallNote(null);
                try {
                  await onCallBack(call);
                  setCallNote({ ok: true, text: 'Call started. Updating shortly.' });
                } catch (err) {
                  setCallNote({ ok: false, text: err.message || 'Call failed' });
                } finally {
                  setCallingBack(false);
                }
              }}
              disabled={callingBack}
              className="h-10 px-4 rounded-xl bg-trust-navy text-white text-xs font-semibold inline-flex items-center gap-1.5 shrink-0 disabled:opacity-50 cursor-pointer"
            >
              <PhoneCall className={`w-3.5 h-3.5 ${callingBack ? 'animate-pulse' : ''}`} />
              <span>{callingBack ? 'Calling...' : 'Call Back'}</span>
            </button>
          </div>
        )}
      </aside>
    </>
  );
};

// the hooks above run only when there is a call: the drawer is closed (null) without them
export const CallDetailDrawer = (props) => (props.call ? <CallDetailDrawerContent key={props.call.call_id} {...props} /> : null);

export default CallDetailDrawer;
