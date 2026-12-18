import React from 'react';
import { RefreshCw, Play, Clock, LogOut, Menu, Smartphone, ChevronRight } from 'lucide-react';
import CancelQueueButton from './CancelQueueButton';

export const Header = ({ 
  onRefresh,
  refreshing = false,
  syncStatus: _syncStatus, 
  isBackendOnline = true,
  activeTab,
  onTriggerDemo,
  triggeringDemo,
  autoDispatcher,
  onToggleAutoDispatcher,
  onOpenSidebar,
  sidebarOpen = false,
  onLogout,
  onSwitchToMobile,
}) => {
  const getTabTitle = () => {
    switch (activeTab) {
      case 'farmers':
        return 'Farmer Profiles Directory';
      case 'cost':
        return 'Cost and Analytics';
      case 'system':
        return 'System Status';
      case 'settings':
        return 'Settings';
      case 'overview':
      default:
        return 'Call Overview';
    }
  };

  const getMobileTitle = () => {
    switch (activeTab) {
      case 'farmers':
        return 'Farmers';
      case 'cost':
        return 'Cost & Analytics';
      case 'system':
        return 'System';
      case 'settings':
        return 'Settings';
      case 'overview':
      default:
        return 'Calls';
    }
  };

  const isAutoEnabled = autoDispatcher?.enabled ?? false;
  const isLive = Boolean(autoDispatcher?.live);
  const dailyTime = (autoDispatcher?.scheduledTime || '09:00 AM').replace(' IST', '').replace(/^0/, '');

  const autoBtn = (
    <button
      onClick={onToggleAutoDispatcher}
      className={`ui-press h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 border text-xs font-semibold cursor-pointer ${ isAutoEnabled ? 'bg-emerald-50/80 border-emerald-200 text-emerald-800 hover:bg-emerald-100' : 'bg-slate-100 border-slate-200 text-slate-600 hover:bg-slate-200' }`}
      title={`Toggle Automated ${dailyTime} IST Daily Dispatcher`}
    >
      <Clock className={`w-3.5 h-3.5 ${isAutoEnabled ? 'text-emerald-600' : 'text-slate-400'}`} />
      <span className="hidden md:inline">Auto Dispatcher ({dailyTime}):</span>
      <span className="md:hidden">Auto:</span>
      <span className={`inline-flex items-center gap-1 font-bold ${isAutoEnabled ? 'text-emerald-700' : 'text-slate-500'}`}>
        <span className={`w-1.5 h-1.5 rounded-full ${isAutoEnabled ? 'bg-emerald-600 animate-pulse' : 'bg-slate-400'}`} />
        {isAutoEnabled ? 'Active' : 'Paused'}
      </span>
    </button>
  );

  const sendBtn = (
    <button
      onClick={onTriggerDemo}
      disabled={triggeringDemo || !isBackendOnline}
      className={`ui-press h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 text-xs font-semibold shadow-xs cursor-pointer ${ !isBackendOnline ? 'bg-slate-300 text-slate-500 cursor-not-allowed opacity-60' : 'bg-trust-navy hover:bg-slate-800 text-white disabled:opacity-50' }`}
      title={
        !isBackendOnline
          ? "The backend API is offline. Start it with 'npm run backend'."
          : isLive
            ? "Send today's calls now to every eligible farmer (real calls)"
            : "Send today's calls now (simulated: no real calls are placed)"
      }
    >
      {triggeringDemo ? (
        <>
          <RefreshCw className="w-3.5 h-3.5 animate-spin text-white" />
          <span>Sending...</span>
        </>
      ) : (
        <>
          <Play className={`w-3.5 h-3.5 fill-current ${isBackendOnline ? 'text-emerald-400' : 'text-slate-400'}`} />
          <span>Send now<span className="hidden sm:inline">{isLive ? '' : ' (simulated)'}</span></span>
        </>
      )}
    </button>
  );

  return (
    <header
      className="w-full shrink-0 bg-white/95 backdrop-blur border-b border-slate-200/80 px-3 sm:px-4 lg:px-6 py-2.5 sm:py-3 sticky top-0 z-40 shadow-2xs"
      style={{ paddingTop: 'max(0.625rem, env(safe-area-inset-top))' }}
    >
      <div className="w-full flex flex-wrap items-center justify-between gap-2 sm:gap-3">
        {/* Left: ≡ Toggle + Agrythm Logo + Active Tab Title + Live Sync */}
        <div className="flex items-center gap-2 sm:gap-2.5 min-w-0">
          {onOpenSidebar && (
            <button
              type="button"
              onClick={onOpenSidebar}
              aria-label={sidebarOpen ? 'Collapse navigation sidebar' : 'Open navigation sidebar'}
              aria-expanded={Boolean(sidebarOpen)}
              title={sidebarOpen ? 'Collapse menu' : 'Expand menu'}
              className="sm:hidden h-9 w-9 rounded-xl hover:bg-slate-100 text-slate-700 inline-flex items-center justify-center shrink-0 cursor-pointer transition-colors"
            >
              <Menu className="w-5 h-5" />
            </button>
          )}

          <div className="flex items-center gap-2 shrink-0">
            <img
              src="/agrythm-logo.png"
              alt="Agrythm Logo"
              className="w-8 h-8 object-contain rounded-lg p-0.5 bg-slate-50 border border-slate-200/80 shadow-2xs shrink-0"
            />
            <span className="font-extrabold text-slate-900 text-sm sm:text-base tracking-tight">
              Agrythm
            </span>
          </div>

          <ChevronRight className="hidden sm:block w-3.5 h-3.5 text-slate-300 shrink-0" aria-hidden="true" />

          <div className="min-w-0 flex items-center gap-2">
            <h1 className="text-sm sm:text-base font-bold text-slate-800 leading-tight truncate">
              <span className="sm:hidden">{getMobileTitle()}</span>
              <span className="hidden sm:inline">{getTabTitle()}</span>
            </h1>
            {isBackendOnline ? (
              <>
                <span
                  className="sm:hidden w-2 h-2 rounded-full bg-trust-green animate-pulse shrink-0"
                  title="Live Sync"
                  aria-label="Live Sync"
                />
                <span className="hidden sm:inline-flex items-center gap-1 text-[10px] font-semibold bg-emerald-50 text-trust-green px-2 py-0.5 rounded-full border border-emerald-200 shrink-0">
                  <span className="w-1.5 h-1.5 rounded-full bg-trust-green animate-pulse" />
                  Live Sync
                </span>
              </>
            ) : (
              <>
                <span
                  className="sm:hidden w-2 h-2 rounded-full bg-amber-500 animate-pulse shrink-0"
                  title="Waking up"
                  aria-label="Waking up"
                />
                <span className="hidden sm:inline-flex items-center gap-1 text-[10px] font-bold bg-amber-50 text-amber-800 px-2 py-0.5 rounded-full border border-amber-200 shadow-2xs shrink-0">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                  Waking up…
                </span>
              </>
            )}
          </div>
        </div>

        {/* Compact right controls when < sm */}
        <div className="sm:hidden flex items-center gap-1 shrink-0">
          {onSwitchToMobile && (
            <button
              type="button"
              onClick={onSwitchToMobile}
              aria-label="Open Mobile View"
              title="Mobile View"
              className="h-9 px-2.5 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-700 inline-flex items-center gap-1 text-xs font-semibold shrink-0 cursor-pointer"
            >
              <Smartphone className="w-3.5 h-3.5" />
              <span>Mobile</span>
            </button>
          )}
          {onRefresh && (
            <button
              type="button"
              onClick={onRefresh}
              disabled={refreshing}
              aria-label="Refresh dashboard"
              title="Refresh"
              className="h-9 w-9 rounded-xl hover:bg-slate-100 text-slate-700 inline-flex items-center justify-center shrink-0 cursor-pointer disabled:opacity-50"
            >
              <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin' : ''}`} />
            </button>
          )}
        </div>

        {/* Desktop/tablet right controls */}
        <div className="hidden sm:flex flex-wrap items-center gap-2 sm:gap-3">
          {autoBtn}
          {sendBtn}
          <CancelQueueButton disabled={!isBackendOnline} />
          {onSwitchToMobile && (
            <button
              type="button"
              onClick={onSwitchToMobile}
              className="ui-press h-9 px-3 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 bg-slate-100 hover:bg-slate-200 text-slate-700 text-xs font-semibold cursor-pointer"
              title="Open dedicated Mobile App view"
            >
              <Smartphone className="w-3.5 h-3.5" />
              <span className="hidden md:inline">Mobile View</span>
            </button>
          )}
          {onLogout && (
            <button
              onClick={onLogout}
              className="ui-press h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 bg-slate-100 hover:bg-rose-50 hover:text-rose-700 text-slate-700 text-xs font-semibold cursor-pointer"
              title="Sign out of admin session"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Logout</span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
};
