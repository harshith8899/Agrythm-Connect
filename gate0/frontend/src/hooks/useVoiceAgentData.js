import { useState, useEffect, useMemo, useCallback, useRef } from 'react';
import { 
  loadFarmersData, 
  loadCallLogsData, 
  sendCallsNow,
  getDispatcherStatus,
  updateDispatcherStatus,
  confirmDialog,
  isCallOnDate,
  getCallDate,
  getCallTime,
  callDirections,
  normalizeLanguage,
  extractWeatherFromMessage,
  showPhoneNumber
} from '../utils';

// Today's date in the browser's own calendar (YYYY-MM-DD), the default view of the overview
const localToday = (offset = 0) => {
  const d = new Date();
  d.setDate(d.getDate() + offset);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
};

// enabled=false: no request is made (the dashboard is already on screen while the sign-in is still finishing in the background).
export const useVoiceAgentData = ({ enabled = true } = {}) => {
  const [farmers, setFarmers] = useState([]);
  const [callLogs, setCallLogs] = useState([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [triggeringDemo, setTriggeringDemo] = useState(false);
  const [lastSynced, setLastSynced] = useState(null);
  const [syncStatus, setSyncStatus] = useState('syncing');
  const [isBackendOnline, setIsBackendOnline] = useState(true);
  const [hasConnected, setHasConnected] = useState(false);   // the backend has answered at least once
  const [offlineSince, setOfflineSince] = useState(null);     // when it stopped answering (ms)
  const [mountedAt] = useState(() => Date.now());          // when the page started waiting
  const [enabledAt, setEnabledAt] = useState(() => (enabled ? Date.now() : null));   // when the first request was allowed
  const inFlight = useRef(false);
  const askAgain = useRef(false);        // Refresh was pressed while an update was running
  const connectedOnce = useRef(false);
  const misses = useRef(0);              // updates in a row without an answer
  const [missed, setMissed] = useState(0);
  const [sarvamLive, setSarvamLive] = useState(false);
  const [errorMessage, setErrorMessage] = useState(null);

  // Auto Dispatcher (9:00 AM) state
  const [autoDispatcher, setAutoDispatcher] = useState({
    enabled: true,
    scheduledTime: '09:00 AM IST',
    systemStatus: 'Operational'
  });
  
  // Navigation
  const [activeTab, setActiveTab] = useState('overview');

  // Drawer
  const [selectedCall, setSelectedCall] = useState(null);

  // Filters
  const [searchQuery, setSearchQuery] = useState('');
  // Call Logs opens on today's calls only (user, 13 Dec 2026); Yesterday, a date or All Dates shows the others
  const [dateFilter, setDateFilter] = useState('today');
  const [customDate, setCustomDate] = useState(() => localToday());
  const [districtFilter, setDistrictFilter] = useState('all');
  const [languageFilter, setLanguageFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  const autoPollInterval = 15; // seconds between refreshes (3 s while a send is running)

  // Primary Fetch Function
  const loadOnce = useCallback(async () => {
    // The time without an answer counts from the first missed update, not from when the page was opened, and one missed
    // update alone is not "server off": the page asks again after 5 s and says so only when that is missed too.
    const noAnswer = () => {
      misses.current += 1;
      setMissed(misses.current);
      setOfflineSince((prev) => prev ?? (connectedOnce.current ? Date.now() : mountedAt));
      if (connectedOnce.current && misses.current < 2) return;
      setIsBackendOnline(false);
      setSyncStatus('disconnected');
      setSarvamLive(false);
      setErrorMessage("Backend API is offline. Run 'npm run backend' to start it.");
    };

    try {
      const [farmersRes, callLogsRes, dispRes] = await Promise.all([
        loadFarmersData(),
        loadCallLogsData(),
        getDispatcherStatus().catch(() => ({ enabled: true, scheduledTime: '09:00 AM IST' }))
      ]);

      // one failed refresh keeps what is on the screen: emptying the list closed an open Edit form (18 Dec 2026)
      setFarmers((prev) => (farmersRes.source === 'sqlite_live' ? farmersRes.data || [] : prev));
      setCallLogs((prev) => (callLogsRes.source === 'sqlite_live' ? callLogsRes.data || [] : prev));
      if (callLogsRes.source === 'sqlite_live') setLastSynced(new Date());   // the time shown beside Refresh

      if (callLogsRes.source !== 'sqlite_live' && farmersRes.source !== 'sqlite_live') {
        noAnswer();
        return;
      }
      misses.current = 0;
      connectedOnce.current = true;
      setMissed(0);
      setIsBackendOnline(true);
      setSyncStatus('connected');
      setHasConnected(true);
      setOfflineSince(null);
      setErrorMessage(null);
      if (dispRes) setAutoDispatcher(dispRes);
      setSarvamLive(Boolean(dispRes?.sarvamLive));   // live only if the backend answers AND credentials exist
    } catch (err) {
      console.error('Error refreshing voice agent data:', err);
      noAnswer();
    }
  }, [mountedAt]);

  const fetchAllData = useCallback(async (isSilent = false) => {
    if (!isSilent) setRefreshing(true);
    if (inFlight.current) {              // a slow first answer (the server waking up) must not pile up more requests,
      if (!isSilent) askAgain.current = true;   // but a press on Refresh is never lost: it runs right after this one
      return;
    }
    inFlight.current = true;
    try {
      do {
        askAgain.current = false;
        await loadOnce();
      } while (askAgain.current);
    } finally {
      inFlight.current = false;
      setLoading(false);
      setRefreshing(false);
    }
  }, [loadOnce]);

  // Initial load via microtask (once requests are allowed)
  useEffect(() => {
    if (!enabled) return undefined;
    setEnabledAt((prev) => prev ?? Date.now());
    let mounted = true;
    Promise.resolve().then(() => {
      if (mounted) {
        fetchAllData(true);
      }
    });
    return () => {
      mounted = false;
    };
  }, [fetchAllData, enabled]);

  // Periodic polling (faster while a send is running, so results appear as calls finish)
  // a call that is waiting or on the phone right now (the call log shows it as In Queue or In Call)
  const callLive = callLogs.some((c) => c.status === 'In Call' || c.status === 'In Queue');
  const sending = Boolean(autoDispatcher.running) || callLive;
  useEffect(() => {
    if (!enabled || !autoPollInterval || autoPollInterval <= 0) return undefined;

    // 5 s while the server is not answering (so the page fills in soon after it wakes), 2 s while a send runs, else 15 s
    const every = missed ? 5 : sending ? 2 : autoPollInterval;
    // a tab nobody is looking at asks nothing, so it does not keep the free-plan server awake
    const timer = setInterval(() => {
      if (!document.hidden) fetchAllData(true);
    }, every * 1000);

    // back on the tab: ask at once instead of showing old calls until the next turn
    const onShow = () => { if (!document.hidden) fetchAllData(true); };
    document.addEventListener('visibilitychange', onShow);

    return () => { clearInterval(timer); document.removeEventListener('visibilitychange', onShow); };
  }, [enabled, autoPollInterval, sending, missed, fetchAllData]);

  // Combined Farmer Map for fast lookup
  const farmersMap = useMemo(() => {
    const map = new Map();
    farmers.forEach(f => {
      if (f.farmer_id) {
        map.set(String(f.farmer_id).trim(), f);
      }
    });
    return map;
  }, [farmers]);

  // a deleted log is seen nowhere, but its call was made and paid for: the cost page counts it (18 Dec 2026)
  const deletedCallLogs = useMemo(() => callLogs.filter((c) => c.deleted), [callLogs]);

  // Enriched Calls (Each call joined with farmer details, 4 weather parameters, and state flags)
  const enrichedCallLogs = useMemo(() => {
    return callLogs.filter((c) => !c.deleted).map(call => {
      const farmer = call.farmer_id ? farmersMap.get(String(call.farmer_id).trim()) || {} : {};
      const callDate = call.call_date || getCallDate(call) || (call.created_at ? call.created_at.slice(0, 10) : 'Today');
      const callTime = call.time || getCallTime(call) || (call.created_at ? call.created_at.slice(11, 16) : '');
      
      const weatherFallback = extractWeatherFromMessage(call.message_text, call);
      
      // Determine 4 weather parameters (from SQLite columns or fallback extraction)
      const tempVal = call.weather_temp != null ? `${call.weather_temp}°C` : weatherFallback.temperature;
      const windVal = call.weather_windspeed != null ? `${call.weather_windspeed} km/h` : weatherFallback.wind;
      const rainVal = call.weather_rainfall != null ? `${call.weather_rainfall}%` : weatherFallback.rainfall_chance;
      const humidityVal = call.weather_humidity != null ? `${call.weather_humidity}%` : weatherFallback.humidity;

      // Status resolution: the backend sends the dashboard's own status words
      const rawStatus = call.status || call.call_status || 'Completed';
      const statusWords = {
        'completed': 'Completed', 'answered': 'Completed', 'callback scheduled': 'Callback Scheduled', 'callback requested': 'Callback Requested', 'callback missed': 'Callback Missed', 'callback done': 'Callback Done',
        'not confirmed': 'Not Confirmed', 'declined': 'Declined', 'unanswered': 'Unanswered', 'busy': 'Unanswered', 'no_answer': 'Unanswered',
        'retrying': 'Retrying', 'failed': 'Failed', 'skipped': 'Skipped', 'escalated': 'Escalated',
        'requires escalation': 'Escalated', 'calling': 'Calling', 'scheduled': 'Scheduled',
        'in call': 'In Call', 'in queue': 'In Queue',
      };
      const normalizedStatus = statusWords[String(rawStatus).toLowerCase()] || String(rawStatus);

      const retryCount = call.retry_count || 0;
      const attemptNumber = call.attempts_log?.length || (retryCount + 1);
      const attemptDisplay = call.is_test ? 'Test' : `Attempt ${attemptNumber}/3`;

      // Parse transcript
      let parsedTranscript = call.transcript;
      if (typeof call.transcript === 'string') {
        try {
          parsedTranscript = JSON.parse(call.transcript);
        } catch {
          parsedTranscript = call.transcript;
        }
      }

      const durationSec = call.duration_seconds != null ? call.duration_seconds : (call.duration_sec != null ? call.duration_sec : (call.duration_s != null ? call.duration_s : (call.duration || 0)));

      // Advisory summary
      const advisorySummary = call.advisory_summary || weatherFallback.advisory_summary;

      const dirs = callDirections(call);
      const isInbound = dirs.incoming && !dirs.outgoing;

      return {
        ...call,
        call_id: call.call_id || `${call.farmer_id}-${callDate}`,
        date: callDate,
        time: callTime,
        call_timestamp: call.created_at || call.call_date || 'Just now',
        displayDateTime: call.created_at 
          ? `${call.created_at.slice(0, 10)} ${call.created_at.slice(11, 16)}`
          : (call.call_date ? `${call.call_date}` : 'Recent'),
        farmer_name: call.farmer_name || farmer.farmer_name || (call.farmer_id ? `Farmer ${call.farmer_id}` : 'Unassigned'),
        phone_number: call.phone_number || farmer.phone_number || farmer.phone || 'N/A',
        primary_language: normalizeLanguage(call.language || farmer.preferred_language || farmer.primary_language),
        district: farmer.district || (call.location ? call.location.split(',')[1]?.trim() || '' : ''),
        village: farmer.village || (call.location ? call.location.split(',')[0]?.trim() : 'N/A'),
        location: call.location || `${farmer.village || ''}, ${farmer.district || ''}`.trim(),
        
        // Direction: Inbound vs Outbound
        direction: isInbound ? 'inbound' : 'outbound',
        has_inbound_callback: dirs.incoming,
        has_outgoing_call: dirs.outgoing,

        // 4 Meteorological parameters
        weather_temp: call.weather_temp,
        weather_windspeed: call.weather_windspeed,
        weather_rainfall: call.weather_rainfall,
        weather_humidity: call.weather_humidity,
        temperature: tempVal,
        wind: windVal,
        rainfall_chance: rainVal,
        humidity: humidityVal,
        weather_forecast: call.weather_forecast || (call.weather_rainfall == null ? 'No weather' : (call.weather_rainfall >= 50 ? 'Rain Alert' : 'Low rain chance')),
        advisory_summary: advisorySummary,

        // Status, Dispositions & Attempts
        status: normalizedStatus,
        call_status: normalizedStatus,
        call_state: call.call_state || '',
        call_state_name: call.call_state_name || call.call_state_label || '',
        call_state_display: call.call_state_display || (call.call_state && call.call_state_name ? `${call.call_state} — ${call.call_state_name}` : ''),
        outcome: call.outcome ?? null,
        assigned_owner: call.assigned_owner || '',
        assigned_role: call.assigned_role || '',
        state_updated_at: call.state_updated_at || call.updated_at || call.created_at || '',
        fallback_status: call.fallback_status || '',
        fallback_error: call.fallback_error || '',
        stop_requested: Boolean(call.stop_requested),
        stop_approved: Boolean(call.stop_approved),
        parent_case_id: call.parent_case_id || '',
        linked_callback_id: call.linked_callback_id || '',
        state_history_count: call.state_history_count || 0,
        disposition: call.disposition || (normalizedStatus === 'Completed' ? 'Weather Delivered' : normalizedStatus),
        retry_count: retryCount,
        attempt_number: attemptNumber,
        attempt_display: attemptDisplay,
        scheduled_callback_time: call.scheduled_callback_time || null,
        duration_sec: durationSec,
        duration_seconds: durationSec,
        transcript: parsedTranscript,
        attempts_log: call.attempts_log || []
      };
    });
  }, [callLogs, farmersMap]);

  // Dynamic filter options derived from real sheet data
  const availableDistricts = useMemo(() => {
    const set = new Set();
    farmers.forEach(f => { if (f.district) set.add(f.district); });
    enrichedCallLogs.forEach(c => { if (c.district) set.add(c.district); });
    return Array.from(set).sort();
  }, [farmers, enrichedCallLogs]);

  // Supported voice agent languages
  const availableLanguages = useMemo(() => {
    const langs = new Set(['English', 'Hindi', 'Kannada', 'Telugu']);
    farmers.forEach(f => {
      if (f.preferred_language) langs.add(f.preferred_language);
      if (f.primary_language) langs.add(f.primary_language);
    });
    return Array.from(langs);
  }, [farmers]);

  // Filtered Calls
  const filteredCallLogs = useMemo(() => {
    return enrichedCallLogs.filter(call => {
      // Search Query
      if (searchQuery.trim()) {
        const query = searchQuery.toLowerCase();
        const matchesName = String(call.farmer_name || '').toLowerCase().includes(query);
        const phoneStr = String(call.phone_number || '');
        const matchesPhone = phoneStr.toLowerCase().includes(query) ||
          showPhoneNumber(phoneStr).toLowerCase().includes(query);
        const matchesCallId = String(call.call_id || '').toLowerCase().includes(query);
        const matchesVillage = String(call.village || '').toLowerCase().includes(query);
        const matchesDistrict = String(call.district || '').toLowerCase().includes(query);
        if (!matchesName && !matchesPhone && !matchesCallId && !matchesVillage && !matchesDistrict) {
          return false;
        }
      }

      // District Filter
      if (districtFilter !== 'all' && call.district !== districtFilter) {
        return false;
      }

      // Language Filter
      if (languageFilter !== 'all' && call.primary_language !== languageFilter) {
        return false;
      }

      // Status or State (S01-S14) Filter
      if (statusFilter !== 'all') {
        const rawFilter = String(statusFilter).trim();
        const s = rawFilter.toLowerCase();
        if (/^s(0[1-9]|1[0-4])$/i.test(rawFilter)) {
          if (String(call.call_state || '').toUpperCase() !== rawFilter.toUpperCase()) {
            return false;
          }
        } else if (s === 'callback requested' || s === 'callback scheduled' || s === 'callbacks pending') {
          const isCb =
            call.status === 'Callback Scheduled' ||
            call.status === 'Callback Requested' ||
            call.disposition === 'Callback Requested' ||
            call.callback_status === 'pending' ||
            Boolean(call.scheduled_callback_time && !['Completed', 'Callback Done', 'Failed', 'Callback Missed'].includes(call.status));
          if (!isCb) return false;
        } else if (s === 'needs attention' || s === 'needs-attention') {
          const isAttn =
            ['Failed', 'Not Confirmed', 'Callback Missed', 'Declined', 'Escalated'].includes(call.status) ||
            ['failed', 'error', 'declined'].includes(String(call.call_status || '').toLowerCase()) ||
            ['S07', 'S08', 'S10', 'S11', 'S12'].includes(String(call.call_state || '').toUpperCase()) ||
            call.understood_weather === 'declined';
          if (!isAttn) return false;
        } else if (s === 'unanswered' || s === 'retrying') {
          const isUnans =
            ['Unanswered', 'Retrying', 'Busy', 'no_answer', 'busy'].includes(call.status) ||
            ['no_answer', 'busy'].includes(String(call.call_status || '').toLowerCase());
          if (!isUnans) return false;
        } else if (s === 'completed') {
          const isPendingCb =
            call.status === 'Callback Scheduled' ||
            call.status === 'Callback Requested' ||
            call.callback_status === 'pending';
          if (isPendingCb) return false;
          const isComp =
            ['Completed', 'Callback Done'].includes(call.status) ||
            call.disposition === 'Weather Delivered' ||
            call.disposition === 'Callback placed' ||
            (call.understood_weather === 'yes' && call.callback_status !== 'pending' && call.status !== 'Callback Scheduled');
          if (!isComp) return false;
        } else if (
          String(call.status).toLowerCase() !== s &&
          String(call.call_status).toLowerCase() !== s &&
          String(call.call_state_name || '').toLowerCase() !== s &&
          String(call.outcome || '').toLowerCase() !== s
        ) {
          return false;
        }
      }

      // Date Filter
      if (dateFilter === 'twoDays') {
        const raw = getCallDate(call);
        if (!raw || ![localToday(), localToday(-1)].some(day => isCallOnDate(raw, day))) return false;
      } else if (dateFilter !== 'all' && customDate) {
        const rawDate = getCallDate(call);
        if (!rawDate || !isCallOnDate(rawDate, customDate)) {
          return false;
        }
      }

      return true;
    }).sort((a, b) => {
      const todayKey = localToday();
      const da = (/^\d{4}-\d{2}-\d{2}/.test(a.call_date || '') ? a.call_date.slice(0, 10) : (/^\d{4}-\d{2}-\d{2}/.test(a.created_at || '') ? a.created_at.slice(0, 10) : (a.is_today ? todayKey : '')));
      const db = (/^\d{4}-\d{2}-\d{2}/.test(b.call_date || '') ? b.call_date.slice(0, 10) : (/^\d{4}-\d{2}-\d{2}/.test(b.created_at || '') ? b.created_at.slice(0, 10) : (b.is_today ? todayKey : '')));
      if (da === todayKey && db !== todayKey) return -1;
      if (db === todayKey && da !== todayKey) return 1;
      if (da !== db) return db.localeCompare(da);
      return String(b.created_at || b.call_timestamp || '').localeCompare(String(a.created_at || a.call_timestamp || ''));
    });
  }, [enrichedCallLogs, searchQuery, districtFilter, languageFilter, statusFilter, dateFilter, customDate]);

  // Summary cards: unique farmer counts for the active scope (including test calls, excluding Skipped & live calls)
  const summaryMetrics = useMemo(() => {
    const inScope = (c) => {
      if (dateFilter === 'twoDays') {
        const raw = getCallDate(c);
        if (!raw || ![localToday(), localToday(-1)].some(day => isCallOnDate(raw, day))) return false;
      } else if (dateFilter !== 'all' && customDate) {
        const raw = getCallDate(c);
        if (!raw || !isCallOnDate(raw, customDate)) return false;
      }
      if (districtFilter !== 'all' && c.district !== districtFilter) return false;
      if (languageFilter !== 'all' && c.primary_language !== languageFilter) return false;
      if (searchQuery.trim()) {
        const query = searchQuery.toLowerCase();
        const matchesName = String(c.farmer_name || '').toLowerCase().includes(query);
        const phoneStr = String(c.phone_number || '');
        const matchesPhone = phoneStr.toLowerCase().includes(query) ||
          showPhoneNumber(phoneStr).toLowerCase().includes(query);
        const matchesCallId = String(c.call_id || '').toLowerCase().includes(query);
        const matchesVillage = String(c.village || '').toLowerCase().includes(query);
        const matchesDistrict = String(c.district || '').toLowerCase().includes(query);
        if (!matchesName && !matchesPhone && !matchesCallId && !matchesVillage && !matchesDistrict) {
          return false;
        }
      }
      return true;
    };

    // Rule 4: Include test calls alongside regular calls
    const scoped = enrichedCallLogs.filter((c) => inScope(c));
    const waiting = (c) => c.status === 'In Call' || c.status === 'In Queue' || c.status === 'Calling';
    const called = scoped.filter((c) => c.status !== 'Skipped' && !waiting(c));

    const isCallback = (c) =>
      c.status === 'Callback Scheduled' ||
      c.status === 'Callback Requested' ||
      c.callback_status === 'pending' ||
      Boolean(
        c.scheduled_callback_time &&
        !['Completed', 'Callback Done', 'Failed', 'Not Confirmed', 'Declined', 'Callback Missed'].includes(c.status)
      );

    const isCompleted = (c) =>
      !isCallback(c) && (
        ['Completed', 'Callback Done'].includes(c.status) ||
        c.disposition === 'Weather Delivered' ||
        c.disposition === 'Callback placed' ||
        (c.understood_weather === 'yes' && c.callback_status !== 'pending' && c.status !== 'Callback Scheduled')
      );

    const isUnanswered = (c) =>
      !isCompleted(c) && !isCallback(c) && (
        ['Retrying', 'Unanswered', 'Busy'].includes(c.status) ||
        ['no_answer', 'busy'].includes(String(c.call_status || '').toLowerCase())
      );

    const isNeedsAttention = (c) =>
      !isCompleted(c) && !isCallback(c) && !isUnanswered(c) && (
        ['Failed', 'Not Confirmed', 'Callback Missed', 'Declined', 'Escalated'].includes(c.status) ||
        ['failed', 'error', 'declined'].includes(String(c.call_status || '').toLowerCase()) ||
        c.understood_weather === 'declined'
      );

    // Rule 1A: Classify each unique farmer into a single highest-priority bucket
    const farmerBuckets = new Map();
    const priority = { completed: 4, callback: 3, unanswered: 2, attention: 1 };

    called.forEach((c) => {
      const fid = String(c.farmer_id || c.phone_number || c.phone || c.farmer_name || c.call_id || '').trim();
      if (!fid) return;

      let bucket = 'attention';
      if (isCompleted(c)) bucket = 'completed';
      else if (isCallback(c)) bucket = 'callback';
      else if (isUnanswered(c)) bucket = 'unanswered';
      else if (isNeedsAttention(c)) bucket = 'attention';

      const existing = farmerBuckets.get(fid);
      if (!existing || priority[bucket] > priority[existing]) {
        farmerBuckets.set(fid, bucket);
      }
    });

    let completedFarmersCount = 0;
    let callbacksScheduled = 0;
    let retryingCount = 0;
    let needsAttentionCount = 0;

    farmerBuckets.forEach((bucket) => {
      if (bucket === 'completed') completedFarmersCount += 1;
      else if (bucket === 'callback') callbacksScheduled += 1;
      else if (bucket === 'unanswered') retryingCount += 1;
      else needsAttentionCount += 1;
    });

    // Total calls by category
    const completedCallsCount = called.filter(isCompleted).length;
    const callbacksCallsCount = called.filter(isCallback).length;
    const unansweredCallsCount = called.filter(isUnanswered).length;
    const needsAttentionCallsCount = called.filter(isNeedsAttention).length;

    const scopeLabel =
      dateFilter === 'twoDays' ? 'Last 2 days' : dateFilter === 'today'
        ? 'Today'
        : dateFilter === 'yesterday'
          ? 'Yesterday'
          : customDate
            ? customDate
            : 'All dates';

    return {
      scopeLabel,
      totalCalls: called.length,
      uniqueFarmersCount: farmerBuckets.size,
      completedCount: completedCallsCount,
      completedCallsCount,
      completedFarmersCount,
      callbacksScheduled,
      callbacksCallsCount,
      retryingCount,
      unansweredCallsCount,
      needsAttentionCount,
      needsAttentionCallsCount,
      declinedCount: called.filter((c) => c.status === 'Declined').length,
      skippedCount: scoped.filter((c) => c.status === 'Skipped').length,
      inProgressCount: scoped.filter(waiting).length,
    };
  }, [enrichedCallLogs, dateFilter, customDate, districtFilter, languageFilter, searchQuery]);

  // Send today's calls now to every eligible farmer
  const triggerDemo = async () => {
    if (!isBackendOnline) {
      const msg = "Cannot send calls: the backend API is offline. Start it with 'npm run backend'.";
      setErrorMessage(msg);
      return;
    }
    // Real calls cost credits and ring farmers' phones: ask first when calls are live
    if (autoDispatcher.live && !(await confirmDialog({
      title: "Send today's calls now?",
      message: 'This will place REAL calls to every eligible farmer today and uses Sarvam credits.',
      confirmLabel: 'Send now',
      tone: 'danger',
    }))) {
      return undefined;
    }
    setTriggeringDemo(true);
    try {
      const res = await sendCallsNow();
      await fetchAllData(true);
      return res;
    } catch (err) {
      console.error('Failed to trigger demo batch:', err);
      setIsBackendOnline(false);
      setSyncStatus('disconnected');
      setErrorMessage(err.message || 'Failed to trigger demo: Backend is offline');
      throw err;
    } finally {
      setTriggeringDemo(false);
    }
  };

  // Toggle Auto Dispatcher (9:00 AM)
  const toggleAutoDispatcher = async () => {
    try {
      const nextState = !autoDispatcher.enabled;
      const dailyTime = (autoDispatcher.scheduledTime || '09:00 AM').replace(' IST', '').replace(/^0/, '');
      if (nextState && autoDispatcher.live && !(await confirmDialog({
        title: `Turn on the daily ${dailyTime} calls?`,
        message: `Real calls will be placed to every eligible farmer every day at ${dailyTime} IST.`,
        confirmLabel: 'Turn on',
        tone: 'danger',
      }))) {
        return;
      }
      const res = await updateDispatcherStatus(nextState);
      setAutoDispatcher(prev => ({ ...prev, ...res }));
    } catch (err) {
      console.error('Failed to toggle auto dispatcher:', err);
      // Optimistic fallback toggle
      setAutoDispatcher(prev => ({ ...prev, enabled: !prev.enabled }));
    }
  };

  // Reset all filters
  const resetFilters = () => {
    setSearchQuery('');
    setDateFilter('today');
    setCustomDate(localToday());
    setDistrictFilter('all');
    setLanguageFilter('all');
    setStatusFilter('all');
  };

  return {
    farmers,
    callLogs: enrichedCallLogs,
    deletedCallLogs,
    filteredCallLogs,
    loading,
    refreshing,
    triggeringDemo,
    lastSynced,
    missed,
    syncStatus,
    isBackendOnline,
    hasConnected,
    waitingSince: !isBackendOnline ? offlineSince : (!hasConnected ? (enabledAt ?? mountedAt) : null),
    sarvamLive,
    errorMessage,
    summaryMetrics,
    autoDispatcher,
    toggleAutoDispatcher,
    triggerDemo,
    availableDistricts,
    availableLanguages,
    activeTab,
    setActiveTab,
    selectedCall,
    setSelectedCall,
    searchQuery,
    setSearchQuery,
    dateFilter,
    setDateFilter,
    customDate,
    setCustomDate,
    districtFilter,
    setDistrictFilter,
    languageFilter,
    setLanguageFilter,
    statusFilter,
    setStatusFilter,
    fetchAllData,
    resetFilters,
  };
};

