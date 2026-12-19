import React from 'react';
import {
  PhoneCall,
  Users,
  ShieldCheck,
  IndianRupee,
  X,
  LogOut,
  Sprout,
  Settings,
  UserCog,
  MessageCircleQuestionMark
} from 'lucide-react';
import { MOCK_TRUST_AI_URL } from '../utils/constants';

export const Sidebar = ({
  activeTab,
  setActiveTab,
  isOpen,
  setIsOpen,
  onLogout,
}) => {
  const navItems = [
    {
      id: 'overview',
      label: 'Call Logs',
      icon: PhoneCall,
      badge: 'Live',
    },
    {
      id: 'farmers',
      label: 'Farmer Directory',
      icon: Users,
    },
    {
      id: 'people',
      label: 'Agronomists & FPOs',
      icon: UserCog,
    },
    {
      id: 'consultation',
      label: 'Consultation',
      icon: MessageCircleQuestionMark,
    },
    {
      id: 'cost',
      label: 'Cost Analytics',
      icon: IndianRupee,
    },
    {
      id: 'system',
      label: 'System Status',
      icon: ShieldCheck,
    },
    {
      id: 'settings',
      label: 'Settings',
      icon: Settings,
    },
    {
      id: 'mock-trust-ai',
      label: 'Mock Trust AI',
      icon: Sprout,
      href: MOCK_TRUST_AI_URL,
    },
  ];

  return (
    <>
      {/* Mobile backdrop */}
      {isOpen && (
        <div
          onClick={() => setIsOpen(false)}
          className="fixed inset-0 bg-slate-900/40 backdrop-blur-sm z-40 lg:hidden"
        />
      )}

      {/* Sidebar container */}
      <aside
        className={`fixed top-0 bottom-0 left-0 z-50 w-72 bg-white border-r border-slate-200/80 flex flex-col transition-transform duration-300 ease-in-out lg:translate-x-0 lg:sticky lg:top-0 lg:h-screen lg:shrink-0 lg:z-auto ${isOpen ? 'translate-x-0' : '-translate-x-full'
          }`}
      >
        {/* Brand Header with Agrythm Logo */}
        <div className="p-5 border-b border-slate-100 flex items-center justify-between">
          <div className="flex items-center space-x-3">
            <img
              src="/agrythm-logo.png"
              alt="Agrythm Logo"
              className="w-10 h-10 object-contain rounded-xl p-0.5 bg-slate-50 border border-slate-200/80 shadow-xs"
            />
            <div>
              <div className="flex items-center gap-1.5">
                <span className="font-extrabold text-slate-900 text-base tracking-tight">
                  Agrythm Connect
                </span>
                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded-full bg-emerald-50 text-trust-green border border-emerald-200">
                  v1.0
                </span>
              </div>
              <p className="text-[11px] font-bold tracking-wider text-slate-500 uppercase mt-0.5">
                Weather Reporter System
              </p>
            </div>
          </div>

          <button
            onClick={() => setIsOpen(false)}
            className="lg:hidden p-1.5 rounded-lg text-slate-400 hover:text-slate-600 hover:bg-slate-100"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation items */}
        <nav className="flex-1 p-3 space-y-1.5 overflow-y-auto mt-2">
          <div className="px-3 py-1.5 text-[10px] font-bold tracking-wider text-slate-400 uppercase">
            Navigation Menu
          </div>

          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => {
                  if (item.href) {
                    window.open(item.href, '_blank', 'noopener');   // its own tab (user, 18 Dec 2026)
                    return;
                  }
                  setActiveTab(item.id);
                  setIsOpen(false);
                }}
                className={`w-full flex items-center justify-between px-3.5 py-2.5 rounded-xl text-left transition-all duration-150 group cursor-pointer ${isActive
                  ? 'bg-trust-navy text-white shadow-sm'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50'
                  }`}
              >
                <div className="flex items-center gap-3">
                  <Icon
                    className={`w-4 h-4 ${isActive ? 'text-white' : 'text-slate-400 group-hover:text-slate-700'
                      }`}
                  />
                  <div>
                    <div
                      className={`text-xs font-bold ${isActive ? 'text-white' : 'text-slate-800'
                        }`}
                    >
                      {item.label}
                    </div>
                  </div>
                </div>

                {item.badge && (
                  <span
                    className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${isActive
                      ? 'bg-white/20 text-white'
                      : item.badgeColor || 'bg-emerald-50 text-trust-green border border-emerald-200'
                      }`}
                  >
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        {/* Admin Profile & Logout Footer */}
        <div className="p-3 border-t border-slate-100">
          <div className="flex items-center justify-between p-2.5 rounded-xl bg-slate-50 border border-slate-200/70">
            <div className="flex items-center gap-2.5 min-w-0">
              <div className="w-8 h-8 rounded-lg bg-trust-navy text-white flex items-center justify-center font-bold text-xs shrink-0 shadow-2xs">
                A
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-xs font-bold text-slate-800 leading-snug">Administrator</div>
                <div className="text-[10px] text-slate-400 font-medium">Session Active</div>
              </div>
            </div>
            {onLogout && (
              <button
                type="button"
                onClick={onLogout}
                className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50 transition-colors cursor-pointer"
                title="Log out of console"
                aria-label="Log out"
              >
                <LogOut className="w-4 h-4" />
              </button>
            )}
          </div>
        </div>

      </aside>
    </>
  );
};
