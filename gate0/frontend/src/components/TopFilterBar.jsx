import React, { useState } from 'react';
import {
  Search,
  Calendar as CalendarIcon,
  MapPin,
  Languages,
  Filter,
  SlidersHorizontal,
  RotateCcw,
  X as ClearIcon
} from 'lucide-react';
import { CALL_STATE_LIST } from '../utils/constants';

const getTodayStr = () => {
  const d = new Date();
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

const getYesterdayStr = () => {
  const d = new Date();
  d.setDate(d.getDate() - 1);
  const year = d.getFullYear();
  const month = String(d.getMonth() + 1).padStart(2, '0');
  const day = String(d.getDate()).padStart(2, '0');
  return `${year}-${month}-${day}`;
};

export const TopFilterBar = ({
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
  totalCount,
  filteredCount,
  resetFilters,
  availableDistricts = [],
  availableLanguages = [],
}) => {
  const isFiltered = searchQuery || dateFilter !== 'all' || districtFilter !== 'all' || languageFilter !== 'all' || statusFilter !== 'all';

  const handleDatePresetClick = (presetId) => {
    if (presetId === 'today') {
      const today = getTodayStr();
      setCustomDate(today);
      setDateFilter('today');
    } else if (presetId === 'yesterday') {
      const yesterday = getYesterdayStr();
      setCustomDate(yesterday);
      setDateFilter('yesterday');
    } else {
      // 'all'
      setCustomDate('');
      setDateFilter('all');
    }
  };

  const handleDateInputChange = (e) => {
    const val = e.target.value;
    setCustomDate(val);
    if (!val) {
      setDateFilter('all');
    } else if (val === getTodayStr()) {
      setDateFilter('today');
    } else if (val === getYesterdayStr()) {
      setDateFilter('yesterday');
    } else {
      setDateFilter('custom');
    }
  };

  const clearDateInput = () => {
    setCustomDate('');
    setDateFilter('all');
  };

  const datePresets = [
    { id: 'all', label: 'All Dates' },
    { id: 'today', label: 'Today' },
    { id: 'yesterday', label: 'Yesterday' },
  ];

  // Distinct follow-up/exception groups not covered 1-to-1 by a single S01-S14 state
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
  const isKpiGroupAlias = ['Completed', 'Retrying', 'Unanswered', 'Failed', 'In Call', 'In Queue'].includes(statusFilter);

  const box = 'flex items-center gap-1.5 px-2.5 py-1.5 bg-slate-50 border border-slate-200/80 rounded-xl text-xs min-w-0';
  const select = 'bg-transparent text-xs font-medium text-slate-700 focus:outline-hidden cursor-pointer w-full min-w-0 sm:w-auto';
  const advancedCount = [
    Boolean(customDate) && dateFilter === 'custom',
    districtFilter !== 'all',
    languageFilter !== 'all',
    statusFilter !== 'all',
  ].filter(Boolean).length;
  const [filtersOpen, setFiltersOpen] = useState(false);
  const showAdvanced = filtersOpen || advancedCount > 0;

  return (
    <div className="bg-white rounded-2xl border border-slate-200/80 p-3 sm:p-4 shadow-2xs space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-0 sm:min-w-[220px]">
          <Search className="absolute left-3.5 top-1/2 -translate-y-1/2 w-4 h-4 text-slate-400" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search farmer, phone, call ID..."
            className="w-full pl-9 pr-7 py-2 bg-slate-50 border border-slate-200/80 rounded-xl text-xs text-slate-900 placeholder-slate-400 focus:outline-hidden focus:bg-white focus:border-trust-navy focus:ring-1 focus:ring-trust-navy transition-all"
          />
          {searchQuery && (
            <button onClick={() => setSearchQuery('')} aria-label="Clear search" className="absolute right-3 top-1/2 -translate-y-1/2 text-xs text-slate-400 hover:text-slate-600 cursor-pointer">
              ×
            </button>
          )}
        </div>

        <div className="grid grid-cols-3 sm:flex items-center gap-1 p-0.5 bg-slate-50 rounded-xl border border-slate-200/80 w-full sm:w-auto">
          {datePresets.map((preset) => (
            <button
              key={preset.id}
              type="button"
              onClick={() => handleDatePresetClick(preset.id)}
              className={`h-8 px-3 rounded-lg inline-flex items-center justify-center text-xs font-semibold transition-colors whitespace-nowrap cursor-pointer ${
                dateFilter === preset.id ? 'bg-trust-navy text-white shadow-2xs' : 'text-slate-600 hover:text-slate-900 hover:bg-white'
              }`}
            >
              {preset.label}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setFiltersOpen((o) => !o)}
            aria-expanded={showAdvanced}
            className={`h-9 px-3 rounded-xl inline-flex items-center gap-1.5 border text-xs font-semibold transition-colors cursor-pointer ${
              showAdvanced
                ? 'bg-slate-900 text-white border-slate-900'
                : 'bg-slate-50 border-slate-200/80 text-slate-700 hover:bg-slate-100'
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5" />
            <span>Filters{advancedCount > 0 ? ` (${advancedCount})` : ''}</span>
          </button>

          {isFiltered && (
            <button
              type="button"
              onClick={resetFilters}
              className="h-9 px-3 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1 text-xs text-rose-600 hover:text-rose-700 hover:bg-rose-50 font-semibold transition-colors cursor-pointer"
            >
              <RotateCcw className="w-3 h-3" />
              <span>Reset</span>
            </button>
          )}

          <span className="text-xs text-slate-500 whitespace-nowrap">
            <strong className="font-bold text-slate-900">{filteredCount}</strong> of {totalCount}
          </span>
        </div>
      </div>

      {/* Collapsible secondary filters: Date picker, District, Language, Status/State */}
      {showAdvanced && (
        <div className="pt-1.5 border-t border-slate-100 grid grid-cols-2 sm:flex sm:flex-wrap sm:items-center gap-1.5 sm:gap-2">
          <div className={`${box} col-span-2 sm:col-span-1`}>
            <CalendarIcon className="w-3.5 h-3.5 text-trust-green shrink-0" />
            <input
              type="date"
              value={customDate || ''}
              onChange={handleDateInputChange}
              aria-label="Filter by date"
              className="bg-transparent border-none text-xs font-bold text-slate-900 focus:outline-hidden cursor-pointer flex-1 min-w-0"
            />
            {customDate && (
              <button type="button" onClick={clearDateInput} title="Reset date to all" className="text-slate-400 hover:text-slate-600 p-0.5 rounded cursor-pointer">
                <ClearIcon className="w-3 h-3" />
              </button>
            )}
          </div>

          <div className={`${box} col-span-1`}>
            <MapPin className="w-3.5 h-3.5 text-slate-400 shrink-0" />
            <select value={districtFilter} onChange={(e) => setDistrictFilter(e.target.value)} className={select} aria-label="Filter by district">
              <option value="all">All districts</option>
              {availableDistricts.map((d) => (
                <option key={d} value={d}>{d}</option>
              ))}
            </select>
          </div>

          <div className={`${box} col-span-1`}>
            <Languages className="w-3.5 h-3.5 text-slate-400 shrink-0" />
            <select value={languageFilter} onChange={(e) => setLanguageFilter(e.target.value)} className={select} aria-label="Filter by language">
              <option value="all">All languages</option>
              {availableLanguages.map((l) => (
                <option key={l} value={l}>{l}</option>
              ))}
            </select>
          </div>

          <div className={`${box} col-span-2 sm:col-span-1`}>
            <Filter className="w-3.5 h-3.5 text-slate-400 shrink-0" />
            <select
              value={statusFilter === 'all' ? 'All Status' : statusFilter}
              onChange={(e) => setStatusFilter(e.target.value === 'All Status' ? 'all' : e.target.value)}
              className={select}
              aria-label="Filter by status or call state"
            >
              <option value="All Status">All Status / States</option>
              <optgroup label="Call States (S01–S14)">
                {CALL_STATE_LIST.map((st) => (
                  <option key={st.id} value={st.id}>{st.id} — {st.label}</option>
                ))}
              </optgroup>
              <optgroup label="Follow-up &amp; Exception Groups">
                {distinctGroups.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
                {isKpiGroupAlias && <option value={statusFilter}>{statusFilter}</option>}
              </optgroup>
            </select>
          </div>
        </div>
      )}
    </div>
  );
};
