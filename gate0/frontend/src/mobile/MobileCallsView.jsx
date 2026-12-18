import React, { useMemo, useState } from 'react';
import {
  Search,
  Calendar as CalendarIcon,
  MapPin,
  Languages,
  Filter,
  SlidersHorizontal,
  RotateCcw,
  X as ClearIcon,
  ChevronRight,
  PhoneCall,
} from 'lucide-react';
import { CALL_STATE_LIST, getCallStateBadgeClass } from '../utils/constants';
import { callDirections } from '../utils';
import { CallDirectionBadge } from '../components/CallDirectionBadge';
import { SliderLoader } from '../components/SliderLoader';
import { localTodayKey, getDateKey, formatDateGroupHeading } from '../components/CallHistoryTable';

const toYmd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

function statusTone(status) {
  const s = String(status || '').toLowerCase();
  if (['completed', 'answered', 'callback done'].includes(s)) return 'bg-emerald-50 text-emerald-700 border-emerald-200';
  if (['callback scheduled', 'callback requested', 'in call', 'in queue'].includes(s)) return 'bg-blue-50 text-blue-700 border-blue-200';
  if (['retrying', 'unanswered', 'busy', 'not confirmed'].includes(s)) return 'bg-amber-50 text-amber-700 border-amber-200';
  if (['failed', 'callback missed', 'escalated', 'declined'].includes(s)) return 'bg-rose-50 text-rose-700 border-rose-200';
  return 'bg-slate-100 text-slate-700 border-slate-200';
}

/** Dedicated phone-app Calls screen with uniform text sizing and mobile compatibility. */
export const MobileCallsView = ({
  callLogs = [],
  totalCount = 0,
  filteredCount = 0,
  metrics = {},
  loading = false,
  refreshing = false,
  isBackendOnline = true,
  isFiltered = false,
  selectedCallId,
  onSelectCall,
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
  resetFilters,
  availableDistricts = [],
  availableLanguages = [],
}) => {
  const [filtersOpen, setFiltersOpen] = useState(false);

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

  const advancedCount = [
    Boolean(customDate) && dateFilter === 'custom',
    districtFilter !== 'all',
    languageFilter !== 'all',
    statusFilter !== 'all',
  ].filter(Boolean).length;
  const showAdvanced = filtersOpen || advancedCount > 0;

  const statusChips = [
    { id: 'all', label: 'All', count: metrics.uniqueFarmersCount ?? metrics.totalCalls ?? 0, active: !statusFilter || statusFilter === 'all' },
    { id: 'Completed', label: 'Done', count: metrics.completedCallsCount ?? metrics.completedCount ?? 0, active: ['completed', 'callback done'].includes(String(statusFilter).toLowerCase()) },
    { id: 'Callback Scheduled', label: 'Callbacks', count: metrics.callbacksScheduled || 0, active: ['callback scheduled', 'callback requested', 'callbacks pending'].includes(String(statusFilter).toLowerCase()) },
    { id: 'Unanswered', label: 'Retry', count: metrics.retryingCount || 0, active: ['unanswered', 'retrying', 'busy'].includes(String(statusFilter).toLowerCase()) },
    { id: 'Needs Attention', label: 'Attention', count: metrics.needsAttentionCount || 0, active: ['needs attention', 'needs-attention', 'failed', 'not confirmed'].includes(String(statusFilter).toLowerCase()) },
  ];

  const handleChipClick = (id) => {
    if (id === 'all' || String(statusFilter).toLowerCase() === String(id).toLowerCase()) {
      setStatusFilter('all');
    } else {
      setStatusFilter(id);
    }
  };

  const handleDatePreset = (id) => {
    if (id === 'today') {
      setCustomDate(toYmd(new Date()));
      setDateFilter('today');
    } else if (id === 'yesterday') {
      const d = new Date();
      d.setDate(d.getDate() - 1);
      setCustomDate(toYmd(d));
      setDateFilter('yesterday');
    } else {
      setCustomDate('');
      setDateFilter('all');
    }
  };

  const distinctGroups = [
    'Callback Scheduled',
    'Callback Requested',
    'Callback Missed',
    'Callback Done',
    'Not Confirmed',
    'Declined',
    'Needs Attention',
    'Skipped',
  ];

  return (
    <div className="space-y-2 text-xs">
      {/* Unified Mobile Search + Status + Date Strip */}
      <div className="bg-slate-50/75 rounded-2xl border border-slate-200/70 p-2 shadow-2xs space-y-2">
        <div className="flex items-center gap-1.5 overflow-x-auto no-scrollbar" role="group" aria-label="Call status filters">
          {statusChips.map((chip) => (
            <button
              key={chip.id}
              type="button"
              onClick={() => handleChipClick(chip.id)}
              className={`shrink-0 h-8 px-2.5 rounded-xl text-xs font-semibold inline-flex items-center gap-1.5 transition-all cursor-pointer border ${
                chip.active
                  ? 'bg-trust-navy text-white border-trust-navy shadow-2xs'
                  : 'bg-white text-slate-600 border-slate-200/80'
              }`}
            >
              <span>{chip.label}</span>
              <span className={`px-1.5 py-0.5 rounded-md font-mono text-xs font-semibold leading-none ${
                chip.active ? 'bg-white/20 text-white' : 'bg-slate-100 text-trust-navy'
              }`}>
                {loading ? '·' : chip.count}
              </span>
            </button>
          ))}
        </div>

        <div className="flex items-center gap-1.5">
          <div className="relative flex-1 min-w-0">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-teal-600/50" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search farmer, phone, call ID..."
              className="w-full h-9 pl-8 pr-7 bg-white border border-slate-200/80 rounded-xl text-xs font-normal text-trust-navy placeholder-slate-400 focus:outline-hidden focus:border-teal-500 transition-all"
            />
            {searchQuery && (
              <button type="button" onClick={() => setSearchQuery('')} aria-label="Clear search" className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs text-slate-400 cursor-pointer">
                ×
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => setFiltersOpen((o) => !o)}
            aria-expanded={showAdvanced}
            aria-label="Toggle advanced filters"
            className={`h-9 px-2.5 rounded-xl inline-flex items-center gap-1 border text-xs font-semibold shrink-0 cursor-pointer ${
              showAdvanced ? 'bg-trust-navy text-white border-trust-navy' : 'bg-white border-slate-200/80 text-trust-navy'
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5 text-teal-600/70" />
            {advancedCount > 0 && <span className="font-mono text-xs">{advancedCount}</span>}
          </button>
        </div>

        <div className="grid grid-cols-3 gap-1 p-0.5 bg-white rounded-xl border border-slate-200/80">
          {[
            ['all', 'All Dates'],
            ['today', 'Today'],
            ['yesterday', 'Yesterday'],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              onClick={() => handleDatePreset(id)}
              className={`h-8 px-2 rounded-lg text-xs font-semibold transition-colors whitespace-nowrap cursor-pointer ${
                dateFilter === id ? 'bg-trust-navy text-white shadow-2xs' : 'text-slate-600'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {(isFiltered || filteredCount !== totalCount) && (
          <div className="flex items-center justify-between px-1 text-xs text-slate-500">
            <span><strong className="text-slate-900">{filteredCount}</strong> of {totalCount} calls</span>
            {isFiltered && (
              <button type="button" onClick={resetFilters} className="text-rose-600 text-xs font-semibold inline-flex items-center gap-1 cursor-pointer">
                <RotateCcw className="w-3 h-3" /> Reset
              </button>
            )}
          </div>
        )}

        {showAdvanced && (
          <div className="pt-2 border-t border-slate-200/60 grid grid-cols-2 gap-1.5">
            <div className="col-span-2 h-9 flex items-center gap-2 px-2.5 bg-white border border-slate-200/80 rounded-xl text-xs">
              <CalendarIcon className="w-3.5 h-3.5 text-trust-green shrink-0" />
              <input
                type="date"
                value={customDate || ''}
                onChange={(e) => {
                  const val = e.target.value;
                  setCustomDate(val);
                  setDateFilter(val ? 'custom' : 'all');
                }}
                aria-label="Filter by date"
                className="bg-transparent border-none text-xs font-medium text-slate-800 focus:outline-hidden flex-1 min-w-0"
              />
              {customDate && (
                <button type="button" onClick={() => { setCustomDate(''); setDateFilter('all'); }} className="text-slate-400 p-0.5 cursor-pointer">
                  <ClearIcon className="w-3.5 h-3.5" />
                </button>
              )}
            </div>
            <div className="h-9 flex items-center gap-1.5 px-2.5 bg-white border border-slate-200/80 rounded-xl text-xs">
              <MapPin className="w-3.5 h-3.5 text-slate-400 shrink-0" />
              <select value={districtFilter} onChange={(e) => setDistrictFilter(e.target.value)} className="bg-transparent text-xs font-medium text-slate-700 w-full min-w-0 focus:outline-hidden" aria-label="Filter by district">
                <option value="all">All districts</option>
                {availableDistricts.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            </div>
            <div className="h-9 flex items-center gap-1.5 px-2.5 bg-white border border-slate-200/80 rounded-xl text-xs">
              <Languages className="w-3.5 h-3.5 text-slate-400 shrink-0" />
              <select value={languageFilter} onChange={(e) => setLanguageFilter(e.target.value)} className="bg-transparent text-xs font-medium text-slate-700 w-full min-w-0 focus:outline-hidden" aria-label="Filter by language">
                <option value="all">All languages</option>
                {availableLanguages.map((l) => <option key={l} value={l}>{l}</option>)}
              </select>
            </div>
            <div className="col-span-2 h-9 flex items-center gap-1.5 px-2.5 bg-white border border-slate-200/80 rounded-xl text-xs">
              <Filter className="w-3.5 h-3.5 text-slate-400 shrink-0" />
              <select
                value={statusFilter === 'all' ? 'All Status' : statusFilter}
                onChange={(e) => setStatusFilter(e.target.value === 'All Status' ? 'all' : e.target.value)}
                className="bg-transparent text-xs font-medium text-slate-700 w-full min-w-0 focus:outline-hidden"
                aria-label="Filter by status or call state"
              >
                <option value="All Status">All Status / States</option>
                <optgroup label="Call States (S01–S14)">
                  {CALL_STATE_LIST.map((st) => <option key={st.id} value={st.id}>{st.id} — {st.label}</option>)}
                </optgroup>
                <optgroup label="Follow-up & Exception Groups">
                  {distinctGroups.map((s) => <option key={s} value={s}>{s}</option>)}
                </optgroup>
              </select>
            </div>
          </div>
        )}
      </div>

      {/* Mobile Call List */}
      {loading ? (
        <div className="bg-white rounded-2xl border border-slate-200/70 p-4 space-y-2 shadow-2xs">
          <SliderLoader />
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="h-12 rounded-xl bg-slate-100 animate-pulse" />
          ))}
        </div>
      ) : !callLogs || callLogs.length === 0 ? (
        <div className="bg-white rounded-2xl border border-slate-200/70 p-8 text-center space-y-2 shadow-2xs">
          <PhoneCall className="w-6 h-6 text-slate-300 mx-auto" />
          <p className="text-xs font-semibold text-slate-700">
            {!isBackendOnline ? 'Connecting to local backend...' : isFiltered ? 'No calls match these filters' : 'No call records yet'}
          </p>
          {isFiltered && (
            <button type="button" onClick={resetFilters} className="h-8 px-3 rounded-xl bg-trust-navy text-white text-xs font-semibold cursor-pointer">
              Clear filters
            </button>
          )}
        </div>
      ) : (
        <div className="bg-slate-50/75 rounded-2xl border border-slate-200/70 overflow-hidden shadow-2xs">
          {refreshing && <SliderLoader />}
          <div className="px-3 py-2 border-b border-slate-200/60 flex items-center justify-between gap-2">
            <h3 className="text-xs font-semibold text-trust-navy">Recent calls</h3>
            <div className="flex items-center gap-1.5 text-xs">
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-white border border-slate-200/80 font-semibold text-slate-700">
                <CallDirectionBadge direction="outbound" compact />
                <span className="font-mono font-semibold">{outgoingCount}</span>
              </span>
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-emerald-50/70 border border-emerald-200/80 font-semibold text-emerald-800">
                <CallDirectionBadge direction="inbound" compact />
                <span className="font-mono font-semibold">{incomingCount}</span>
              </span>
            </div>
          </div>

          {dateSections.map((section) => (
            <div key={`mob-${section.dateKey || 'unknown'}`}>
              <div className={`px-3 py-1.5 border-y flex items-center justify-between text-xs font-semibold ${
                section.isTodayGroup ? 'bg-emerald-50/60 border-emerald-200/70 text-emerald-900' : 'bg-slate-100/70 border-slate-200/60 text-slate-600'
              }`}>
                <span className="inline-flex items-center gap-1.5">
                  <CalendarIcon className={`w-3.5 h-3.5 ${section.isTodayGroup ? 'text-teal-600' : 'text-teal-600/50'}`} />
                  <span>{section.heading}</span>
                </span>
                <span className="px-1.5 py-0.5 rounded-md bg-white/90 border border-slate-200/80 text-xs font-mono text-slate-700">
                  {section.calls.length}
                </span>
              </div>
              <div className="divide-y divide-slate-200/50 bg-white">
                {section.calls.map((call) => (
                  <button
                    key={call.call_id}
                    type="button"
                    onClick={() => onSelectCall(call)}
                    className={`w-full text-left px-3 py-2.5 cursor-pointer transition-colors ${
                      selectedCallId === call.call_id ? 'bg-blue-50/70' : 'active:bg-slate-50'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        <div className="w-8 h-8 rounded-xl bg-teal-600/15 text-trust-navy flex items-center justify-center font-semibold text-xs shrink-0">
                          {(call.farmer_name || 'F').charAt(0)}
                        </div>
                        <div className="min-w-0">
                          <div className="flex items-center gap-1">
                            <CallDirectionBadge call={call} compact />
                            <span className="font-semibold text-xs text-trust-navy truncate">{call.farmer_name}</span>
                            {call.is_test && (
                              <span className="px-1.5 py-0.2 rounded text-xs font-semibold bg-violet-50 text-violet-700 border border-violet-200 shrink-0">TEST</span>
                            )}
                          </div>
                          <div className="text-xs text-slate-400 truncate mt-0.5">
                            {call.displayDateTime || call.call_timestamp || 'Just now'}
                          </div>
                        </div>
                      </div>
                      <div className="flex items-center gap-1 shrink-0">
                        {call.call_state ? (
                          <span className={`inline-flex items-center px-2 py-0.5 rounded-lg text-xs font-semibold border ${getCallStateBadgeClass(call.call_state)}`}>
                            {call.call_state_display || (call.call_state_name ? `${call.call_state} — ${call.call_state_name}` : call.call_state)}
                          </span>
                        ) : (
                          <span className={`inline-flex items-center px-2 py-0.5 rounded-lg text-xs font-semibold border ${statusTone(call.status)}`}>
                            {call.status || 'Unknown'}
                          </span>
                        )}
                        <ChevronRight className="w-3.5 h-3.5 text-teal-600/40 shrink-0" />
                      </div>
                    </div>
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
