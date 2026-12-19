import React from 'react';
import { RefreshCw, Play, Clock, LogOut } from 'lucide-react';
import CancelQueueButton from './CancelQueueButton';

export const Header = ({ 
  syncStatus: _syncStatus, 
  isBackendOnline = true,
  activeTab,
  onTriggerDemo,
  triggeringDemo,
  autoDispatcher,
  onToggleAutoDispatcher,
  onLogout
}) => {
  const getTabTitle = () => {
    switch (activeTab) {
      case 'people':
        return 'Agronomists & FPOs';
      case 'consultation':
        return 'Consultation';
      case 'farmers':
        return 'Farmer Profiles Directory';
      case 'cost':
        return 'Cost Analytics';
      case 'system':
        return 'System Status';
      case 'settings':
        return 'Settings';
      case 'overview':
      default:
        return 'Call Overview';
    }
  };

  const isAutoEnabled = autoDispatcher?.enabled ?? false;
  const isLive = Boolean(autoDispatcher?.live);
  const dailyTime = (autoDispatcher?.scheduledTime || '09:00 AM').replace(' IST', '').replace(/^0/, '');

  return (
    <header className="w-full bg-white border-b border-slate-200/80 px-4 sm:px-6 lg:px-8 py-3 sm:sticky sm:top-0 z-30 shadow-2xs">
      <div className="max-w-7xl mx-auto flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        {/* Left: Mobile Toggle & Active Title */}
        <div className="flex items-center gap-3">

          <img
            src="/agrythm-logo.png"
            alt="Agrythm Logo"
            className="w-8 h-8 object-contain rounded-lg p-0.5 bg-slate-50 border border-slate-200/80 shadow-2xs lg:hidden"
          />

          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-base sm:text-lg font-bold text-slate-900 leading-tight">
                {getTabTitle()}
              </h1>
              {isBackendOnline ? (
                <span className="hidden sm:inline-flex items-center gap-1 text-[10px] font-semibold bg-emerald-50 text-trust-green px-2 py-0.5 rounded-full border border-emerald-200">
                  <span className="w-1.5 h-1.5 rounded-full bg-trust-green animate-pulse" />
                  Live Sync
                </span>
              ) : (
                <span className="hidden sm:inline-flex items-center gap-1 text-[10px] font-bold bg-amber-50 text-amber-800 px-2 py-0.5 rounded-full border border-amber-200 shadow-2xs">
                  <span className="w-1.5 h-1.5 rounded-full bg-amber-500 animate-pulse" />
                  Waking up…
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Right: Triggers, Controls & Status */}
        <div className="flex flex-wrap items-center gap-2 sm:gap-3">
          {/* Auto Dispatcher (daily calls) Indicator / Toggle */}
          <button
            onClick={onToggleAutoDispatcher}
            className={`h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 border text-xs font-semibold transition-all cursor-pointer ${ isAutoEnabled ? 'bg-emerald-50/80 border-emerald-200 text-emerald-800 hover:bg-emerald-100' : 'bg-slate-100 border-slate-200 text-slate-600 hover:bg-slate-200' }`}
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

          {/* Start Demo Button */}
          <button
            onClick={onTriggerDemo}
            disabled={triggeringDemo || !isBackendOnline}
            className={`h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 text-xs font-semibold transition-all shadow-xs cursor-pointer active:scale-95 ${ !isBackendOnline ? 'bg-slate-300 text-slate-500 cursor-not-allowed opacity-60' : 'bg-trust-navy hover:bg-slate-800 text-white disabled:opacity-50' }`}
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

          <CancelQueueButton disabled={!isBackendOnline} />

          {/* Logout Button */}
          {onLogout && (
            <button
              onClick={onLogout}
              className="h-9 px-3.5 rounded-xl justify-center whitespace-nowrap inline-flex items-center gap-1.5 bg-slate-100 hover:bg-rose-50 hover:text-rose-700 text-slate-700 text-xs font-semibold transition-colors cursor-pointer"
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
