import React, { useState } from 'react';
import {
  PhoneCall,
  Users,
  IndianRupee,
  Settings,
  ShieldCheck,
  Sprout,
  Menu,
  RefreshCw,
  X,
  Clock,
  Play,
  LogOut,
  Monitor,
} from 'lucide-react';
import { MOCK_TRUST_AI_URL } from '../utils/constants';
import { callFarmer } from '../utils';
import CancelQueueButton from '../components/CancelQueueButton';
import { ServerBanner, SignInStatus, SystemStatusView, CostAnalyticsView, CallDetailDrawer, ConfirmHost } from '../components';
import { MobileCallsView } from './MobileCallsView';
import { MobileFarmersView } from './MobileFarmersView';
import { MobileSettingsView } from './MobileSettingsView';

const BOTTOM_TABS = [
  { id: 'overview', label: 'Calls', icon: PhoneCall },
  { id: 'farmers', label: 'Farmers', icon: Users },
  { id: 'cost', label: 'Cost', icon: IndianRupee },
  { id: 'settings', label: 'Settings', icon: Settings },
];

const TITLES = {
  overview: 'Calls',
  farmers: 'Farmers',
  cost: 'Cost & Analytics',
  system: 'System',
  settings: 'Settings',
};

/** Dedicated Phone-App Shell completely separate from the Website Dashboard. */
export const MobileDashboard = ({
  data,
  onLogout,
  signingIn = false,
  signIn = null,
  onSwitchToWebsite,
}) => {
  const [drawerOpen, setDrawerOpen] = useState(false);

  const {
    farmers,
    callLogs,
    filteredCallLogs,
    refreshing,
    triggeringDemo,
    loading,
    isBackendOnline,
    hasConnected,
    waitingSince,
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
  } = data;

  const isFiltered = Boolean(searchQuery || dateFilter !== 'all' || districtFilter !== 'all' || languageFilter !== 'all' || statusFilter !== 'all');
  const isAutoEnabled = autoDispatcher?.enabled ?? false;
  const isLive = Boolean(autoDispatcher?.live);
  const dailyTime = (autoDispatcher?.scheduledTime || '09:00 AM').replace(' IST', '').replace(/^0/, '');

  const handleSelectFarmerFromDirectory = (farmerName) => {
    setSearchQuery(farmerName);
    setActiveTab('overview');
  };

  return (
    <div className="min-h-screen bg-[#F5F7FA] text-slate-900 flex flex-col font-sans antialiased">
      {/* Compact Phone Header */}
      <header
        className="w-full bg-white/95 backdrop-blur border-b border-slate-200/80 px-3 py-2.5 sticky top-0 z-30 shadow-2xs"
        style={{ paddingTop: 'max(0.625rem, env(safe-area-inset-top))' }}
      >
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              onClick={() => setDrawerOpen(true)}
              aria-label="Open menu"
              className="h-9 w-9 rounded-xl hover:bg-slate-100 text-slate-700 inline-flex items-center justify-center shrink-0 cursor-pointer"
            >
              <Menu className="w-5 h-5" />
            </button>
            <h1 className="text-xs font-bold text-trust-navy truncate">{TITLES[activeTab] || 'Calls'}</h1>
            <span
              className={`w-2 h-2 rounded-full shrink-0 ${isBackendOnline && hasConnected ? 'bg-trust-green animate-pulse' : 'bg-amber-500 animate-pulse'}`}
              title={isBackendOnline && hasConnected ? 'Live Sync' : 'Waking up'}
            />
          </div>
          <button
            type="button"
            onClick={signingIn ? () => {} : () => fetchAllData(false)}
            disabled={refreshing}
            aria-label="Refresh"
            className="h-9 w-9 rounded-xl hover:bg-slate-100 text-slate-700 inline-flex items-center justify-center shrink-0 cursor-pointer disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </header>

      {/* Slide-out Phone Menu */}
      {drawerOpen && (
        <div onClick={() => setDrawerOpen(false)} className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-40" />
      )}
      <aside className={`fixed top-0 bottom-0 left-0 z-50 w-72 bg-white border-r border-slate-200/80 flex flex-col transition-transform duration-300 ${drawerOpen ? 'translate-x-0' : '-translate-x-full'}`}>
        <div className="p-4 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <img src="/agrythm-logo.png" alt="Agrythm" className="w-9 h-9 rounded-xl object-contain bg-slate-50 border border-slate-200/80 p-0.5" />
            <div>
              <div className="text-sm font-extrabold text-trust-navy">Agrythm Connect</div>
              <div className="text-[10px] font-semibold text-slate-400 uppercase">Mobile App</div>
            </div>
          </div>
          <button type="button" onClick={() => setDrawerOpen(false)} className="p-1.5 rounded-lg text-slate-400 hover:bg-slate-100 cursor-pointer">
            <X className="w-5 h-5" />
          </button>
        </div>

        <nav className="flex-1 p-3 space-y-3 overflow-y-auto">
          <div className="space-y-1">
            <div className="px-3 text-[10px] font-bold tracking-wider text-slate-400 uppercase">Navigation</div>
            {[
              { id: 'overview', label: 'Calls', icon: PhoneCall },
              { id: 'farmers', label: 'Farmers', icon: Users },
              { id: 'cost', label: 'Cost & Analytics', icon: IndianRupee },
              { id: 'system', label: 'System Status', icon: ShieldCheck },
              { id: 'settings', label: 'Settings', icon: Settings },
              { id: 'mock-trust-ai', label: 'Mock Trust AI', icon: Sprout, href: MOCK_TRUST_AI_URL },
            ].map((item) => {
              const Icon = item.icon;
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => {
                    if (item.href) { window.location.assign(item.href); return; }
                    setActiveTab(item.id);
                    setDrawerOpen(false);
                  }}
                  className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-xl text-xs font-semibold cursor-pointer ${
                    active ? 'bg-trust-navy text-white' : 'text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </div>

          <div className="pt-2 border-t border-slate-100 space-y-2">
            <div className="px-3 text-[10px] font-bold tracking-wider text-slate-400 uppercase">Call Controls</div>
            <button
              type="button"
              onClick={signingIn ? () => {} : toggleAutoDispatcher}
              className={`w-full h-10 px-3 rounded-xl inline-flex items-center justify-between border text-xs font-semibold cursor-pointer ${
                isAutoEnabled ? 'bg-emerald-50/80 border-emerald-200 text-emerald-900' : 'bg-slate-50 border-slate-200 text-slate-700'
              }`}
            >
              <span className="inline-flex items-center gap-2"><Clock className="w-4 h-4" />Auto ({dailyTime})</span>
              <span className="font-bold">{isAutoEnabled ? 'Active' : 'Paused'}</span>
            </button>
            <button
              type="button"
              onClick={() => { if (!signingIn) triggerDemo(); setDrawerOpen(false); }}
              disabled={triggeringDemo || !(isBackendOnline && hasConnected)}
              className="w-full h-10 px-3 rounded-xl inline-flex items-center justify-center gap-2 bg-trust-navy text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
            >
              <Play className="w-3.5 h-3.5 fill-current text-emerald-400" />
              <span>{triggeringDemo ? 'Sending...' : `Send today's calls${isLive ? '' : ' (simulated)'}`}</span>
            </button>
            <div className="flex [&>button]:w-full">
              <CancelQueueButton disabled={!(isBackendOnline && hasConnected)} />
            </div>
          </div>

          {onSwitchToWebsite && (
            <div className="pt-2 border-t border-slate-100">
              <button
                type="button"
                onClick={() => { setDrawerOpen(false); onSwitchToWebsite(); }}
                className="w-full h-9 px-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-trust-navy text-xs font-semibold inline-flex items-center justify-center gap-2 cursor-pointer"
              >
                <Monitor className="w-3.5 h-3.5" />
                <span>Switch to Website View</span>
              </button>
            </div>
          )}
        </nav>

        <div className="p-3 border-t border-slate-100" style={{ paddingBottom: 'max(0.75rem, env(safe-area-inset-bottom))' }}>
          <div className="flex items-center justify-between p-2.5 rounded-xl bg-slate-50 border border-slate-200/70">
            <div className="flex items-center gap-2.5">
              <div className="w-8 h-8 rounded-lg bg-trust-navy text-white flex items-center justify-center font-bold text-xs">A</div>
              <div>
                <div className="text-xs font-bold text-slate-800">Administrator</div>
                <div className="text-[10px] text-slate-400">Session Active</div>
              </div>
            </div>
            {onLogout && (
              <button type="button" onClick={onLogout} aria-label="Log out" className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 cursor-pointer">
                <LogOut className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>
      </aside>

      {/* Main Mobile Content */}
      <main className="flex-1 w-full max-w-xl mx-auto px-2 py-2 pb-24 space-y-2 text-xs">
        {signingIn ? (
          <SignInStatus username={signIn?.username} info={signIn?.info} onCancel={onLogout} />
        ) : (
          <ServerBanner isOnline={isBackendOnline} loading={loading} hasConnected={hasConnected} waitingSince={waitingSince} onRetry={() => fetchAllData(false)} />
        )}

        {activeTab === 'overview' && (
          <MobileCallsView
            callLogs={filteredCallLogs}
            totalCount={callLogs.length}
            filteredCount={filteredCallLogs.length}
            metrics={summaryMetrics}
            loading={!hasConnected}
            refreshing={refreshing}
            isBackendOnline={isBackendOnline}
            isFiltered={isFiltered}
            selectedCallId={selectedCall?.call_id}
            onSelectCall={(c) => setSelectedCall(c)}
            searchQuery={searchQuery}
            setSearchQuery={setSearchQuery}
            dateFilter={dateFilter}
            setDateFilter={setDateFilter}
            customDate={customDate}
            setCustomDate={setCustomDate}
            districtFilter={districtFilter}
            setDistrictFilter={setDistrictFilter}
            languageFilter={languageFilter}
            setLanguageFilter={setLanguageFilter}
            statusFilter={statusFilter}
            setStatusFilter={setStatusFilter}
            resetFilters={resetFilters}
            availableDistricts={availableDistricts}
            availableLanguages={availableLanguages}
          />
        )}

        {activeTab === 'farmers' && (
          <MobileFarmersView
            farmers={farmers}
            callLogs={callLogs}
            onSelectFarmer={handleSelectFarmerFromDirectory}
            onImported={() => fetchAllData(false)}
            isLive={Boolean(autoDispatcher?.live)}
          />
        )}

        {activeTab === 'cost' && (
          <CostAnalyticsView
            isBackendOnline={isBackendOnline}
            callLogs={callLogs}
            farmers={farmers}
            summaryMetrics={summaryMetrics}
            autoDispatcher={autoDispatcher}
            dataLoading={!hasConnected}
            onSelectCall={(call) => setSelectedCall(call)}
            onFilterDistrict={(dist) => { setDistrictFilter(dist); setActiveTab('overview'); }}
            onFilterStatus={(st) => { setStatusFilter(st); setActiveTab('overview'); }}
          />
        )}

        {activeTab === 'system' && <SystemStatusView isBackendOnline={isBackendOnline} />}

        {activeTab === 'settings' && !signingIn && (
          <MobileSettingsView
            autoDispatcher={autoDispatcher}
            onToggleAutoDispatcher={toggleAutoDispatcher}
            onSaved={() => fetchAllData(false)}
          />
        )}
      </main>

      {/* Floating 4-tab Phone Bottom Dock */}
      <nav
        className="fixed bottom-2.5 inset-x-2.5 mx-auto max-w-md z-40 rounded-2xl bg-white/95 backdrop-blur-xl border border-slate-200/80 shadow-xl grid grid-cols-4 px-1 py-1"
        style={{ marginBottom: 'env(safe-area-inset-bottom)' }}
        aria-label="Mobile navigation"
      >
        {BOTTOM_TABS.map(({ id, label, icon: Icon }) => {
          const active = activeTab === id;
          return (
            <button
              key={id}
              type="button"
              onClick={() => setActiveTab(id)}
              aria-current={active ? 'page' : undefined}
              className={`flex flex-col items-center justify-center gap-0.5 py-1 text-xs font-semibold cursor-pointer ${
                active ? 'text-trust-navy' : 'text-slate-400'
              }`}
            >
              <span className={`px-3.5 py-1 rounded-xl transition-colors ${active ? 'bg-trust-navy/10' : ''}`}>
                <Icon className={`w-[18px] h-[18px] ${active ? 'text-trust-navy' : 'text-slate-400'}`} />
              </span>
              <span>{label}</span>
            </button>
          );
        })}
      </nav>

      <ConfirmHost />

      {selectedCall && (
        <CallDetailDrawer
          call={callLogs.find((c) => c.call_id === selectedCall.call_id) || selectedCall}
          onClose={() => setSelectedCall(null)}
          onCallBack={async (call) => {
            if (!call.farmer_id) return;
            await callFarmer(call.farmer_id, 'retry');
            [1500, 3500].forEach((ms) => setTimeout(() => fetchAllData(false), ms));
          }}
          onRefreshData={() => fetchAllData(false)}
          allCalls={callLogs}
          onSelectCall={setSelectedCall}
        />
      )}
    </div>
  );
};
