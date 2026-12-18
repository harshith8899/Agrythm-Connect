import React, { useState } from 'react';
import {
  Search,
  Plus,
  SlidersHorizontal,
  MoreVertical,
  Check,
  Phone as PhoneIcon,
  PhoneCall,
  ChevronRight,
  X,
  Pencil,
  UserCheck,
  Trash2,
  Users,
  Loader2,
} from 'lucide-react';
import {
  isCallToday,
  didFarmerPickUpAndTalk,
  getCallTimestamp,
  maskPhoneNumber,
  normalizeLanguage,
  updateFarmer,
  deleteFarmer,
  batchDeleteFarmers,
  callFarmer,
  getCallOptions,
  callTrustAI,
  confirmDialog,
} from '../utils';
import {
  FarmerFormModal,
  ImportCsvButton,
  callAction,
  fromTrustAI,
  todayStr,
} from '../components/FarmerDirectory';

/** Dedicated phone-app Contacts-style Farmers view. */
export const MobileFarmersView = ({ farmers = [], callLogs = [], onSelectFarmer, onImported, isLive = false }) => {
  const [search, setSearch] = useState('');
  const [editing, setEditing] = useState(null);
  const [toggleError, setToggleError] = useState('');
  const [saveWarning, setSaveWarning] = useState(null);
  const [calling, setCalling] = useState({});
  const [selectedIds, setSelectedIds] = useState(new Set());
  const [batchCalling, setBatchCalling] = useState(false);
  const [batchActivating, setBatchActivating] = useState(false);
  const [batchDeleting, setBatchDeleting] = useState(false);
  const [districtFilter, setDistrictFilter] = useState('all');
  const [stateFilter, setStateFilter] = useState('all');
  const [languageFilter, setLanguageFilter] = useState('all');
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selectMode, setSelectMode] = useState(false);
  const [actionFarmer, setActionFarmer] = useState(null);

  const placeCall = async (farmer, action) => {
    const max = action.max || 3;
    const mode = await confirmDialog({
      title: `Call ${farmer.farmer_name} now?`,
      message: isLive ? 'This places a real call and uses Sarvam credits.' : 'Calls are simulated, so no real call is made.',
      confirmLabel: 'Call now',
      tone: isLive ? 'danger' : 'default',
      choices: [
        {
          value: 'retry',
          label: action.isCallback
            ? 'Place booked callback now'
            : action.first
              ? 'Follow retry rules: first call of the day'
              : `Follow retry rules: attempt ${action.next || '?'} of ${max}`,
          disabledReason: action.retryWhy,
        },
        {
          value: 'test',
          label: 'Test call (ignore retry rules)',
          description: 'One-off call that does not change today\'s retry schedule.',
        },
      ],
    });
    if (!mode) return;
    setCalling((c) => ({ ...c, [farmer.farmer_id]: true }));
    try {
      await callFarmer(farmer.farmer_id, mode);
      [3000, 10000, 25000].forEach((ms) => setTimeout(() => onImported?.(), ms));
    } catch (err) {
      setToggleError(err.message);
    } finally {
      setTimeout(() => setCalling((c) => ({ ...c, [farmer.farmer_id]: false })), 4000);
    }
  };

  const TRUST_AI_CALLS = { visit_acknowledgement: 'Visit acknowledgement call', prescription: 'Advisory call' };
  const placeTrustAICall = async (farmer, action) => {
    let opts;
    try {
      opts = await getCallOptions(farmer.farmer_id);
    } catch (err) {
      setToggleError(err.message);
      return;
    }
    const doneText = (o) => (o.done_at ? ` Already done on ${o.done_at.slice(0, 16).replace('T', ' ')}.` : '');
    const choice = await confirmDialog({
      title: `Call ${farmer.farmer_name} now?`,
      message: `Weather: ${isLive ? 'real' : 'simulated'}. Visit/Advisory: ${opts.trust_ai_calls_live ? 'real' : 'simulated'}.`,
      confirmLabel: 'Next',
      tone: isLive || opts.trust_ai_calls_live ? 'danger' : 'default',
      choices: [
        {
          value: 'weather',
          label: 'Weather call',
          description: action.retryWhy || action.hint || 'Today\'s weather call.',
          disabledReason: action.disabled && action.why ? action.why : undefined,
        },
        ...Object.entries(TRUST_AI_CALLS).map(([value, label]) => ({
          value,
          label,
          description: `${opts[value].detail}.${doneText(opts[value])}`,
          disabledReason: opts[value].why || undefined,
        })),
      ],
    });
    if (!choice) return;
    const label = choice === 'weather' ? 'Weather call' : TRUST_AI_CALLS[choice];
    const done = choice === 'weather' ? action.retryWhy : (opts[choice].done_at && doneText(opts[choice]).trim());
    let again = false;
    if (done) {
      again = await confirmDialog({
        title: `${label} already done. Call again?`,
        message: 'This places the call again.',
        confirmLabel: 'Call again',
        tone: 'danger',
      });
      if (!again) return;
    }
    setCalling((c) => ({ ...c, [farmer.farmer_id]: true }));
    try {
      if (choice === 'weather') await callFarmer(farmer.farmer_id, again ? 'test' : 'retry');
      else await callTrustAI(farmer.farmer_id, choice, again);
      [3000, 10000, 25000].forEach((ms) => setTimeout(() => onImported?.(), ms));
    } catch (err) {
      setToggleError(err.message);
    } finally {
      setTimeout(() => setCalling((c) => ({ ...c, [farmer.farmer_id]: false })), 4000);
    }
  };

  const toggleActive = async (farmer) => {
    setToggleError('');
    try {
      await updateFarmer(farmer.farmer_id, { active: farmer.active === 'No' });
      onImported?.();
    } catch (err) {
      setToggleError(err.message);
    }
  };

  const handleDeleteFarmer = async (farmer) => {
    const sure = await confirmDialog({
      title: `Delete ${farmer.farmer_name} permanently?`,
      message: 'Removes this farmer and all call records. Cannot be undone.',
      confirmLabel: 'Delete',
      cancelLabel: 'Cancel',
      tone: 'danger',
    });
    if (!sure) return;
    try {
      await deleteFarmer(farmer.farmer_id);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(farmer.farmer_id);
        return next;
      });
      onImported?.();
    } catch (err) {
      setToggleError(err.message || 'Could not delete farmer');
    }
  };

  const farmerStats = farmers.map((f) => {
    const farmerCalls = callLogs.filter((c) => !c.is_test && String(c.farmer_id).trim() === String(f.farmer_id).trim());
    const talkedToday = farmerCalls.some((c) => isCallToday(getCallTimestamp(c)) && didFarmerPickUpAndTalk(c));
    const todayCall = farmerCalls.find((c) => c.call_date === todayStr());
    return { ...f, action: callAction(f, todayCall), totalCalls: farmerCalls.length, talkedToday };
  });

  const availableDistricts = Array.from(new Set(farmers.map((f) => f.district).filter(Boolean))).sort();
  const availableStates = Array.from(new Set(farmers.map((f) => f.state).filter(Boolean))).sort();
  const availableLanguages = Array.from(new Set(farmers.map((f) => normalizeLanguage(f.primary_language || f.preferred_language)).filter(Boolean))).sort();

  const filtered = farmerStats.filter((f) => {
    if (stateFilter !== 'all' && f.state !== stateFilter) return false;
    if (districtFilter !== 'all' && f.district !== districtFilter) return false;
    if (languageFilter !== 'all' && normalizeLanguage(f.primary_language || f.preferred_language) !== languageFilter) return false;
    if (!search) return true;
    const q = search.toLowerCase();
    return [f.farmer_name, f.farmer_id, f.phone_number, f.village, f.district]
      .filter(Boolean)
      .some((v) => String(v).toLowerCase().includes(q));
  });

  const selectableVisible = filtered.filter((f) => !fromTrustAI(f));
  const isAllVisibleSelected = selectableVisible.length > 0 && selectableVisible.every((f) => selectedIds.has(f.farmer_id));
  const toggleSelectAllVisible = () => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (isAllVisibleSelected) selectableVisible.forEach((f) => next.delete(f.farmer_id));
      else selectableVisible.forEach((f) => next.add(f.farmer_id));
      return next;
    });
  };
  const toggleSelectFarmer = (id) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const selectedFarmers = farmerStats.filter((f) => selectedIds.has(f.farmer_id));
  const selectedConsented = selectedFarmers.filter((f) => f.call_consent !== 'No' && f.active !== 'No');
  const selectedInactive = selectedFarmers.filter((f) => f.active === 'No');

  const handleBatchMakeActive = async () => {
    if (selectedInactive.length === 0) return;
    setBatchActivating(true);
    try {
      for (const f of selectedInactive) await updateFarmer(f.farmer_id, { active: true });
      onImported?.();
    } catch (err) {
      setToggleError(err.message);
    } finally {
      setBatchActivating(false);
    }
  };

  const handleBatchDelete = async () => {
    if (selectedIds.size === 0) return;
    const sure = await confirmDialog({
      title: `Delete ${selectedIds.size} selected farmer(s)?`,
      message: 'Removes selected farmers permanently.',
      confirmLabel: 'Delete',
      tone: 'danger',
    });
    if (!sure) return;
    setBatchDeleting(true);
    try {
      await batchDeleteFarmers(Array.from(selectedIds));
      setSelectedIds(new Set());
      onImported?.();
    } catch (err) {
      setToggleError(err.message);
    } finally {
      setBatchDeleting(false);
    }
  };

  const handleBatchCall = async () => {
    if (selectedConsented.length === 0) return;
    const mode = await confirmDialog({
      title: `Call ${selectedConsented.length} farmer(s)?`,
      message: isLive ? 'Places real calls using Sarvam credits.' : 'Places simulated calls.',
      confirmLabel: 'Call',
      tone: isLive ? 'danger' : 'default',
      choices: [
        { value: 'retry', label: 'Normal retry call' },
        { value: 'test', label: 'Test call (ignore rules)' },
      ],
    });
    if (!mode) return;
    setBatchCalling(true);
    for (const f of selectedConsented) {
      try {
        await callFarmer(f.farmer_id, mode);
      } catch {
        // continue
      }
    }
    setBatchCalling(false);
    setSelectedIds(new Set());
    [3000, 10000].forEach((ms) => setTimeout(() => onImported?.(), ms));
  };

  const activeFilterCount = [stateFilter !== 'all', districtFilter !== 'all', languageFilter !== 'all'].filter(Boolean).length;

  if (farmers.length === 0) {
    return (
      <div className="bg-white rounded-2xl border border-slate-200/80 p-8 text-center space-y-3">
        <Users className="w-8 h-8 text-trust-navy mx-auto" />
        <h3 className="text-sm font-bold text-slate-900">No Farmers Yet</h3>
        <div className="flex flex-wrap justify-center gap-2">
          <ImportCsvButton onImported={onImported} />
          <button type="button" onClick={() => setEditing('new')} className="h-9 px-3.5 rounded-xl bg-trust-navy text-white text-xs font-semibold inline-flex items-center gap-1 cursor-pointer">
            <Plus className="w-3.5 h-3.5" /> Add farmer
          </button>
        </div>
        {editing && <FarmerFormModal farmer={null} farmers={farmers} onClose={() => setEditing(null)} onSaved={() => onImported?.()} />}
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="bg-slate-50/75 rounded-2xl border border-slate-200/70 p-2 shadow-2xs space-y-1.5">
        <div className="flex items-center gap-1.5">
          <div className="relative flex-1 min-w-0">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 w-3.5 h-3.5 text-teal-600/50" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={`Search ${farmers.length} farmers...`}
              className="w-full h-9 pl-8 pr-7 bg-white border border-slate-200/80 rounded-xl text-xs text-trust-navy placeholder-slate-400 focus:outline-hidden focus:border-teal-500"
            />
            {search && (
              <button type="button" onClick={() => setSearch('')} aria-label="Clear search" className="absolute right-2.5 top-1/2 -translate-y-1/2 text-xs text-slate-400 cursor-pointer">
                ×
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={() => setEditing('new')}
            aria-label="Add farmer"
            title="Add farmer"
            className="h-9 w-9 rounded-xl bg-trust-navy text-white inline-flex items-center justify-center shrink-0 cursor-pointer shadow-2xs"
          >
            <Plus className="w-4 h-4" />
          </button>
          <button
            type="button"
            onClick={() => { setFiltersOpen((v) => !v); setOptionsOpen(false); }}
            aria-label="Filter farmers"
            className={`h-9 px-2.5 rounded-xl border inline-flex items-center gap-1 text-xs font-semibold shrink-0 cursor-pointer ${
              filtersOpen || activeFilterCount > 0 ? 'bg-trust-navy text-white border-trust-navy' : 'bg-white border-slate-200/80 text-trust-navy'
            }`}
          >
            <SlidersHorizontal className="w-3.5 h-3.5 text-teal-600/70" />
            {activeFilterCount > 0 && <span className="font-mono text-xs">{activeFilterCount}</span>}
          </button>
          <button
            type="button"
            onClick={() => setOptionsOpen((v) => !v)}
            aria-label="More directory actions"
            className="h-9 w-9 rounded-xl border border-slate-200/80 bg-white text-trust-navy inline-flex items-center justify-center shrink-0 cursor-pointer"
          >
            <MoreVertical className="w-4 h-4 text-teal-600/70" />
          </button>
        </div>

        {optionsOpen && (
          <div className="pt-1.5 border-t border-slate-200/60 flex flex-wrap items-center gap-2">
            <ImportCsvButton onImported={() => { setOptionsOpen(false); onImported?.(); }} />
            <button
              type="button"
              onClick={() => {
                setSelectMode((m) => { if (m) setSelectedIds(new Set()); return !m; });
                setOptionsOpen(false);
              }}
              className="h-8 px-3 rounded-xl border border-slate-200 bg-white text-xs font-semibold text-slate-700 inline-flex items-center gap-1.5 cursor-pointer"
            >
              <Check className="w-3.5 h-3.5" />
              <span>{selectMode ? 'Exit Select' : 'Select Multiple'}</span>
            </button>
          </div>
        )}

        {(filtersOpen || activeFilterCount > 0) && (
          <div className="pt-1.5 border-t border-slate-200/60 grid grid-cols-2 gap-1.5">
            {availableStates.length > 0 && (
              <select value={stateFilter} onChange={(e) => setStateFilter(e.target.value)} className="w-full text-xs py-1.5 px-2 bg-white border border-slate-200 rounded-xl text-slate-700 font-medium">
                <option value="all">All States</option>
                {availableStates.map((st) => <option key={st} value={st}>{st}</option>)}
              </select>
            )}
            {availableDistricts.length > 0 && (
              <select value={districtFilter} onChange={(e) => setDistrictFilter(e.target.value)} className="w-full text-xs py-1.5 px-2 bg-white border border-slate-200 rounded-xl text-slate-700 font-medium">
                <option value="all">All Districts</option>
                {availableDistricts.map((d) => <option key={d} value={d}>{d}</option>)}
              </select>
            )}
            {availableLanguages.length > 0 && (
              <select value={languageFilter} onChange={(e) => setLanguageFilter(e.target.value)} className="col-span-2 w-full text-xs py-1.5 px-2 bg-white border border-slate-200 rounded-xl text-slate-700 font-medium">
                <option value="all">All Languages</option>
                {availableLanguages.map((l) => <option key={l} value={l}>{l}</option>)}
              </select>
            )}
          </div>
        )}

        {selectMode && (
          <div className="pt-1 flex items-center justify-between text-xs text-slate-700 px-1">
            <label className="inline-flex items-center gap-2 font-semibold cursor-pointer">
              <input type="checkbox" checked={isAllVisibleSelected} onChange={toggleSelectAllVisible} className="w-4 h-4 rounded border-slate-300" />
              <span>Select all ({filtered.length})</span>
            </label>
            <button type="button" onClick={() => { setSelectMode(false); setSelectedIds(new Set()); }} className="text-slate-500 font-semibold cursor-pointer">Done</button>
          </div>
        )}
      </div>

      {toggleError && <p className="text-xs font-semibold text-rose-700 px-1">{toggleError}</p>}
      {saveWarning && (
        <div className="p-2.5 rounded-xl bg-amber-50 border border-amber-200 text-amber-900 text-xs flex items-center justify-between gap-2">
          <span>No weather location for {saveWarning.farmer_name}.</span>
          <button type="button" onClick={() => { setEditing(saveWarning); setSaveWarning(null); }} className="px-2 py-1 rounded-lg bg-amber-600 text-white font-semibold cursor-pointer">Edit</button>
        </div>
      )}

      {selectedIds.size > 0 && (
        <div className="sticky top-14 z-20 bg-trust-navy text-white rounded-2xl p-2.5 flex flex-wrap items-center justify-between gap-2 shadow-lg">
          <span className="text-xs font-bold">{selectedIds.size} selected</span>
          <div className="flex items-center gap-1.5">
            {selectedInactive.length > 0 && (
              <button type="button" disabled={batchActivating} onClick={handleBatchMakeActive} className="h-8 px-2.5 rounded-xl bg-emerald-600 text-white text-xs font-semibold inline-flex items-center gap-1 cursor-pointer">
                {batchActivating && <Loader2 className="w-3 h-3 animate-spin" />} Activate
              </button>
            )}
            <button type="button" disabled={batchDeleting} onClick={handleBatchDelete} className="h-8 px-2.5 rounded-xl bg-rose-600 text-white text-xs font-semibold cursor-pointer">
              Delete
            </button>
            <button type="button" disabled={batchCalling || selectedConsented.length === 0} onClick={handleBatchCall} className="h-8 px-2.5 rounded-xl bg-trust-green text-white text-xs font-semibold cursor-pointer disabled:opacity-50">
              Call ({selectedConsented.length})
            </button>
          </div>
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200/70 divide-y divide-slate-200/50 overflow-hidden shadow-2xs">
        {filtered.length === 0 ? (
          <div className="p-8 text-center text-xs text-slate-500">No farmers match your search.</div>
        ) : (
          filtered.map((farmer, idx) => {
            const isSelected = selectedIds.has(farmer.farmer_id);
            const lang = normalizeLanguage(farmer.primary_language || farmer.preferred_language);
            return (
              <div
                key={`mob-${farmer.farmer_id || idx}`}
                className={`flex items-center justify-between gap-2 px-3 py-2.5 ${isSelected ? 'bg-blue-50/70' : ''} ${farmer.active === 'No' ? 'opacity-65' : ''}`}
              >
                {selectMode && (
                  <input
                    type="checkbox"
                    checked={isSelected}
                    disabled={fromTrustAI(farmer)}
                    onChange={() => toggleSelectFarmer(farmer.farmer_id)}
                    className="w-4 h-4 rounded border-slate-300 shrink-0"
                  />
                )}
                <button type="button" onClick={() => setActionFarmer(farmer)} className="flex-1 min-w-0 flex items-center gap-2.5 text-left cursor-pointer">
                  <div className="w-9 h-9 rounded-xl bg-teal-600/15 text-trust-navy flex items-center justify-center font-bold text-xs shrink-0">
                    {String(farmer.farmer_name || 'F').charAt(0)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span className="font-semibold text-xs text-trust-navy truncate">{farmer.farmer_name || 'Unnamed Farmer'}</span>
                      {farmer.talkedToday && <span className="w-2 h-2 rounded-full bg-teal-500 shrink-0" />}
                      {farmer.active === 'No' && <span className="text-xs px-1.5 py-0.2 rounded bg-slate-100 text-slate-600 font-semibold">Inactive</span>}
                    </div>
                    <div className="text-xs text-slate-400 truncate mt-0.5">
                      {[farmer.village || farmer.district, lang].filter(Boolean).join(' · ') || maskPhoneNumber(farmer.phone_number || farmer.phone)}
                    </div>
                  </div>
                </button>
                <div className="flex items-center gap-1 shrink-0">
                  <button
                    type="button"
                    onClick={() => (fromTrustAI(farmer) ? placeTrustAICall(farmer, farmer.action) : placeCall(farmer, farmer.action))}
                    disabled={(!fromTrustAI(farmer) && farmer.action.disabled) || calling[farmer.farmer_id]}
                    aria-label={`Call ${farmer.farmer_name}`}
                    className="h-8 w-8 rounded-xl bg-emerald-50 border border-emerald-200/80 text-trust-green inline-flex items-center justify-center disabled:opacity-40 cursor-pointer"
                  >
                    <PhoneIcon className={`w-3.5 h-3.5 ${calling[farmer.farmer_id] ? 'animate-pulse' : ''}`} />
                  </button>
                  <button type="button" onClick={() => setActionFarmer(farmer)} aria-label={`Actions for ${farmer.farmer_name}`} className="h-8 w-6 text-teal-600/40 inline-flex items-center justify-center cursor-pointer">
                    <ChevronRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>

      {editing && (
        <FarmerFormModal
          farmer={editing === 'new' ? null : editing}
          farmers={farmers}
          onClose={() => setEditing(null)}
          onSaved={(saved) => {
            onImported?.();
            if (saved && saved.located === false) setSaveWarning(saved);
          }}
        />
      )}

      {actionFarmer && (() => {
        const af = farmerStats.find((x) => x.farmer_id === actionFarmer.farmer_id) || actionFarmer;
        const isTA = fromTrustAI(af);
        return (
          <div className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/40 backdrop-blur-xs" onClick={() => setActionFarmer(null)}>
            <div
              className="w-full bg-white rounded-t-2xl border-t border-slate-200 p-4 space-y-3 shadow-2xl"
              style={{ paddingBottom: 'max(1.25rem, env(safe-area-inset-bottom))' }}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="flex items-center justify-between gap-3 pb-2 border-b border-slate-100">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-xl bg-teal-600/15 text-trust-navy flex items-center justify-center font-bold text-sm shrink-0">
                    {String(af.farmer_name || 'F').charAt(0)}
                  </div>
                  <div className="min-w-0">
                    <div className="font-bold text-sm text-trust-navy truncate">{af.farmer_name}</div>
                    <div className="text-xs text-slate-500 font-mono">{maskPhoneNumber(af.phone_number || af.phone)} · {af.farmer_id}</div>
                    <div className="text-[11px] text-slate-400">{[af.village, af.district, normalizeLanguage(af.primary_language || af.preferred_language)].filter(Boolean).join(' · ')}</div>
                  </div>
                </div>
                <button type="button" onClick={() => setActionFarmer(null)} aria-label="Close" className="p-2 rounded-xl text-slate-400 hover:bg-slate-100 cursor-pointer">
                  <X className="w-5 h-5" />
                </button>
              </div>
              <div className="grid grid-cols-1 gap-2">
                <button
                  type="button"
                  onClick={() => {
                    setActionFarmer(null);
                    if (isTA) placeTrustAICall(af, af.action);
                    else placeCall(af, af.action);
                  }}
                  disabled={(!isTA && af.action.disabled) || calling[af.farmer_id]}
                  className="h-10 px-4 rounded-xl bg-trust-navy text-white text-xs font-bold inline-flex items-center justify-center gap-2 disabled:opacity-40 cursor-pointer"
                >
                  <PhoneIcon className="w-4 h-4" />
                  <span>{af.action.label || 'Call Farmer Now'}</span>
                </button>
                <button
                  type="button"
                  onClick={() => { setActionFarmer(null); onSelectFarmer(af.farmer_name); }}
                  className="h-10 px-4 rounded-xl bg-slate-100 text-slate-800 text-xs font-semibold inline-flex items-center justify-center gap-2 cursor-pointer"
                >
                  <PhoneCall className="w-4 h-4" />
                  <span>View Call Logs ({af.totalCalls})</span>
                </button>
                {!isTA && (
                  <div className="grid grid-cols-3 gap-2">
                    <button type="button" onClick={() => { setActionFarmer(null); setEditing(af); }} className="h-9 rounded-xl border border-slate-200 bg-white text-slate-700 text-xs font-semibold inline-flex items-center justify-center gap-1 cursor-pointer">
                      <Pencil className="w-3.5 h-3.5" /> Edit
                    </button>
                    <button type="button" onClick={() => { setActionFarmer(null); toggleActive(af); }} className="h-9 rounded-xl border border-slate-200 bg-white text-slate-700 text-xs font-semibold inline-flex items-center justify-center gap-1 cursor-pointer">
                      <UserCheck className="w-3.5 h-3.5" /> {af.active === 'No' ? 'Activate' : 'Pause'}
                    </button>
                    <button type="button" onClick={() => { setActionFarmer(null); handleDeleteFarmer(af); }} className="h-9 rounded-xl border border-rose-200 bg-rose-50 text-rose-700 text-xs font-semibold inline-flex items-center justify-center gap-1 cursor-pointer">
                      <Trash2 className="w-3.5 h-3.5" /> Delete
                    </button>
                  </div>
                )}
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
};
