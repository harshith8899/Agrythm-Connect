import React from 'react';
import {
  PanelLeftOpen,
  PanelLeftClose,
  PhoneCall,
  Users,
  ShieldCheck,
  IndianRupee,
  Play,
  Clock,
  RefreshCw,
  X,
  Sprout,
  Settings,
  Smartphone,
} from 'lucide-react';
import { MOCK_TRUST_AI_URL } from '../utils/constants';
import { getAdminUser } from '../utils';
import CancelQueueButton from './CancelQueueButton';

export const Sidebar = ({
  activeTab,
  setActiveTab,
  isOpen,
  setIsOpen,
  loggedInUser,
  autoDispatcher,
  onToggleAutoDispatcher,
  onTriggerDemo,
  triggeringDemo = false,
  isBackendOnline = true,
  onSwitchToMobile,
}) => {
  const isAutoEnabled = autoDispatcher?.enabled ?? false;
  const isLive = Boolean(autoDispatcher?.live);
  const dailyTime = (autoDispatcher?.scheduledTime || '09:00 AM').replace(' IST', '').replace(/^0/, '');
  const displayUser = String(loggedInUser || getAdminUser() || 'Admin').trim() || 'Admin';
  const userInitial = displayUser.charAt(0).toUpperCase();

  // Exact navigation order:
  // Call logs, Farmer directory, Cost & analytics, Settings, System status, Mock trust ai
  const navItems = [
    {
      id: 'overview',
      group: 'Operations',
      label: 'Call Logs',
      icon: PhoneCall,
      badge: 'Live',
    },
    {
      id: 'farmers',
      group: 'Operations',
      label: 'Farmer Directory',
      icon: Users,
    },
    {
      id: 'cost',
      group: 'Operations',
      label: 'Cost & Analytics',
      icon: IndianRupee,
    },
    {
      id: 'settings',
      group: 'Admin & Tools',
      label: 'Settings',
      icon: Settings,
    },
    {
      id: 'system',
      group: 'Admin & Tools',
      label: 'System Status',
      icon: ShieldCheck,
    },
    {
      id: 'mock-trust-ai',
      group: 'Admin & Tools',
      label: 'Mock Trust AI',
      icon: Sprout,
      href: MOCK_TRUST_AI_URL,
    },
  ];

  const handleSelectItem = (item) => {
    if (item.href) {
      window.location.assign(item.href);
      return;
    }
    setActiveTab(item.id);
    if (typeof window !== 'undefined' && window.innerWidth < 640) {
      setIsOpen(false);
    }
  };

  return (
    <>
      {/* Narrow-viewport drawer backdrop (< 640px) */}
      {isOpen && (
        <div
          onClick={() => setIsOpen(false)}
          className="fixed inset-0 bg-slate-900/35 backdrop-blur-[1px] z-40 sm:hidden"
        />
      )}

      {/* Desktop floating pill rail wrapper / mobile drawer wrapper */}
      <div
        className={`sm:py-3 sm:pl-3 sm:flex sm:h-full sm:shrink-0 ${
          isOpen ? 'z-50' : ''
        }`}
      >
        <aside
          aria-label="Primary Navigation"
          className={`fixed top-14 bottom-0 left-0 z-50 bg-white border border-slate-200/85 flex flex-col transition-all duration-200 ease-in-out sm:static sm:top-auto sm:bottom-auto sm:h-full sm:translate-x-0 sm:z-auto ${
            isOpen
              ? 'translate-x-0 w-64 shadow-xl sm:shadow-sm sm:rounded-3xl'
              : '-translate-x-full w-64 sm:translate-x-0 sm:w-[68px] sm:rounded-[34px] sm:shadow-sm'
          }`}
        >
          {/* Mobile-only header inside drawer */}
          <div className="sm:hidden px-4 py-3 border-b border-slate-100 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <img
                src="/agrythm-logo.png"
                alt="Agrythm Logo"
                className="w-7 h-7 object-contain rounded-lg p-0.5 bg-slate-50 border border-slate-200/80"
              />
              <span className="font-extrabold text-slate-900 text-sm tracking-tight">Agrythm</span>
            </div>
            <button
              type="button"
              onClick={() => setIsOpen(false)}
              aria-label="Close navigation sidebar"
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* FIRST ITEM ON DESKTOP RAIL: Expand button (collapsed) / Brand + Collapse (expanded) */}
          <div
            className={`hidden sm:flex items-center ${
              isOpen
                ? 'justify-between gap-2 px-3.5 pt-3.5 pb-3 border-b border-slate-100'
                : 'justify-center pt-2.5 pb-1.5'
            }`}
          >
            {isOpen && (
              <div className="flex items-center gap-2.5 min-w-0">
                <img
                  src="/agrythm-logo.png"
                  alt="Agrythm Logo"
                  className="w-8 h-8 object-contain rounded-xl p-0.5 bg-slate-50 border border-slate-200/80 shrink-0"
                />
                <div className="min-w-0">
                  <div className="text-xs font-extrabold text-slate-900 tracking-tight truncate">Agrythm</div>
                  <div className="text-[10px] font-medium text-slate-400 truncate">Operations Console</div>
                </div>
              </div>
            )}
            <button
              type="button"
              onClick={() => setIsOpen((o) => !o)}
              aria-label={isOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              aria-expanded={Boolean(isOpen)}
              title={isOpen ? 'Collapse sidebar' : 'Expand sidebar'}
              className={`ui-press inline-flex items-center justify-center rounded-full border cursor-pointer shrink-0 ${
                isOpen
                  ? 'w-8 h-8 bg-slate-100 hover:bg-slate-200/80 border-slate-200/80 text-trust-navy'
                  : 'w-12 h-12 bg-slate-100/90 hover:bg-slate-200/80 border-slate-200/90 text-trust-navy shadow-xs hover:scale-[1.04]'
              }`}
            >
              {isOpen ? <PanelLeftClose className="w-4 h-4" /> : <PanelLeftOpen className="w-5 h-5" />}
            </button>
          </div>

          {/* Navigation items: circular icons in collapsed rail, rounded pills when expanded */}
          <nav className={`flex-1 overflow-y-auto ${isOpen ? 'p-3 space-y-4' : 'px-2 py-2 space-y-2'}`}>
            {['Operations', 'Admin & Tools'].map((grp, grpIdx) => (
              <div
                key={grp}
                className={
                  isOpen
                    ? 'space-y-1'
                    : `space-y-2 flex flex-col items-center ${grpIdx > 0 ? 'pt-2 border-t border-slate-100' : ''}`
                }
              >
                {isOpen && (
                  <div className="px-3 py-1 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                    {grp}
                  </div>
                )}
                {navItems
                  .filter((item) => item.group === grp)
                  .map((item) => {
                    const Icon = item.icon;
                    const isActive = activeTab === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        title={item.label}
                        aria-label={item.label}
                        onClick={() => handleSelectItem(item)}
                        className={`ui-press relative flex items-center group cursor-pointer ${
                          isOpen
                            ? 'w-full justify-between px-3.5 py-2.5 rounded-full text-left'
                            : 'w-11 h-11 justify-center rounded-full hover:scale-[1.05]'
                        } ${
                          isActive
                            ? 'bg-trust-navy text-white shadow-sm'
                            : isOpen
                              ? 'text-slate-600 hover:text-slate-900 hover:bg-slate-100/90 hover:translate-x-0.5'
                              : 'bg-slate-50 border border-slate-200/70 text-slate-600 hover:text-slate-900 hover:bg-slate-100 hover:border-slate-300'
                        }`}
                      >
                        <div className={`flex items-center ${isOpen ? 'gap-3 min-w-0' : 'justify-center'}`}>
                          <Icon
                            className={`w-4 h-4 shrink-0 transition-transform duration-150 group-hover:scale-110 ${
                              isActive ? 'text-white' : 'text-slate-600 group-hover:text-slate-900'
                            }`}
                          />
                          {isOpen && (
                            <span className={`text-xs font-bold truncate ${isActive ? 'text-white' : 'text-slate-800'}`}>
                              {item.label}
                            </span>
                          )}
                        </div>

                        {isOpen && item.badge && (
                          <span
                            className={`text-[10px] font-bold px-2 py-0.5 rounded-full shrink-0 ${
                              isActive
                                ? 'bg-white/20 text-white'
                                : 'bg-emerald-50 text-trust-green border border-emerald-200'
                            }`}
                          >
                            {item.badge}
                          </span>
                        )}

                        {!isOpen && item.badge && (
                          <span
                            aria-hidden="true"
                            className="absolute top-1.5 right-1.5 w-2 h-2 rounded-full bg-amber-500 ring-2 ring-white"
                          />
                        )}
                      </button>
                    );
                  })}
              </div>
            ))}

            {/* Narrow-screen Call Controls inside mobile drawer */}
            {isOpen && (
              <div className="sm:hidden pt-3 border-t border-slate-100 space-y-2">
                <div className="px-3 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
                  Call Controls
                </div>
                <button
                  type="button"
                  onClick={onToggleAutoDispatcher}
                  className={`w-full h-10 px-3 rounded-xl inline-flex items-center justify-between border text-xs font-semibold cursor-pointer ${
                    isAutoEnabled ? 'bg-emerald-50/80 border-emerald-200 text-emerald-900' : 'bg-slate-50 border-slate-200 text-slate-700'
                  }`}
                >
                  <span className="inline-flex items-center gap-2">
                    <Clock className={`w-4 h-4 ${isAutoEnabled ? 'text-trust-green' : 'text-slate-400'}`} />
                    <span>Auto ({dailyTime})</span>
                  </span>
                  <span className={`font-bold ${isAutoEnabled ? 'text-trust-green' : 'text-slate-500'}`}>
                    {isAutoEnabled ? 'Active' : 'Paused'}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    onTriggerDemo?.();
                    setIsOpen(false);
                  }}
                  disabled={triggeringDemo || !isBackendOnline}
                  className="w-full h-10 px-3 rounded-xl inline-flex items-center justify-center gap-2 bg-trust-navy text-white text-xs font-semibold disabled:opacity-50 cursor-pointer"
                >
                  {triggeringDemo ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4 fill-current text-emerald-400" />}
                  <span>{triggeringDemo ? 'Sending...' : `Send today's calls${isLive ? '' : ' (simulated)'}`}</span>
                </button>

                <div className="flex [&>button]:w-full">
                  <CancelQueueButton disabled={!isBackendOnline} />
                </div>

                {onSwitchToMobile && (
                  <button
                    type="button"
                    onClick={() => {
                      setIsOpen(false);
                      onSwitchToMobile();
                    }}
                    className="w-full h-9 px-3 rounded-xl bg-slate-100 hover:bg-slate-200 text-trust-navy text-xs font-semibold inline-flex items-center justify-center gap-2 cursor-pointer"
                  >
                    <Smartphone className="w-3.5 h-3.5" />
                    <span>Switch to Mobile View</span>
                  </button>
                )}
              </div>
            )}
          </nav>

          {/* Bottom Logged-in User Mention */}
          <div
            className="p-2.5 border-t border-slate-100"
            style={{ paddingBottom: 'max(0.75rem, env(safe-area-inset-bottom))' }}
          >
            {isOpen ? (
              <div className="flex items-center gap-2.5 px-2.5 py-2 rounded-2xl bg-slate-50 border border-slate-200/70 min-w-0">
                <div className="w-7 h-7 rounded-full bg-trust-navy text-white flex items-center justify-center font-bold text-[11px] shrink-0">
                  {userInitial}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="text-[10px] text-slate-400 font-medium leading-none">Logged in as</div>
                  <div className="text-xs font-bold text-slate-800 truncate mt-0.5">{displayUser}</div>
                </div>
              </div>
            ) : (
              <div
                title={`Logged in as ${displayUser}`}
                className="flex flex-col items-center gap-1 py-0.5"
              >
                <div className="w-8 h-8 rounded-full bg-trust-navy text-white flex items-center justify-center font-bold text-xs shadow-2xs">
                  {userInitial}
                </div>
                <span className="text-[10px] text-slate-500 font-medium truncate max-w-[52px] text-center leading-tight">
                  {displayUser}
                </span>
              </div>
            )}
          </div>
        </aside>
      </div>
    </>
  );
};
