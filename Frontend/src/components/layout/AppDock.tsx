import React, { useState, useEffect } from 'react';
import {
  Search,
  Bell,
  Settings,
  X,
  SlidersHorizontal,
  Trash2,
  Building2,
  Database,
  FileText,
  LogOut,
  ShieldCheck,
  ClipboardList,
  TrendingUp,
  Flame,
  PanelLeftOpen,
  PanelLeftClose,
} from 'lucide-react';
import { UserSession, canAccessAdminPortal, canAccessLeadTracker } from '@/types/auth';
import { getStoredSession, DEFAULT_ANONYMOUS_SESSION } from '@/services/authService';

export interface AppDockProps {
  activeNav?: string;
  onNavChange?: (navId: string) => void;
  onOpenSettings?: () => void;
  onOpenAdminPortal?: () => void;
  pendingRequestsCount?: number;
  onLogout?: () => void;
  currentUser?: UserSession | null;
  className?: string;
  defaultShowProfileMenu?: boolean;
}

interface NavItem {
  id: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  badge?: number;
  countBadge?: string;
}

const CRM_SIDEBAR_STORAGE_KEY = 'jfll_crm_sidebar_expanded';

const getInitials = (name?: string): string => {
  if (!name || !name.trim()) return 'JF';
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'JF';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
};

export const AppDock: React.FC<AppDockProps> = ({
  activeNav = 'search',
  onNavChange,
  onOpenSettings,
  onOpenAdminPortal,
  pendingRequestsCount = 0,
  onLogout,
  currentUser,
  className = '',
  defaultShowProfileMenu = false,
}) => {
  const resolvedUser: UserSession = currentUser || getStoredSession() || DEFAULT_ANONYMOUS_SESSION;
  const userFirstName = resolvedUser.name?.trim().split(/\s+/)[0] || 'User';
  const isAdmin = canAccessAdminPortal(resolvedUser);
  const hasTrackerAccess = canAccessLeadTracker(resolvedUser);
  const [showNotifications, setShowNotifications] = useState(false);
  const [showProfileMenu, setShowProfileMenu] = useState(defaultShowProfileMenu);
  const [isExpanded, setIsExpanded] = useState<boolean>(() => {
    try {
      if (typeof window !== 'undefined' && window.localStorage) {
        return window.localStorage.getItem(CRM_SIDEBAR_STORAGE_KEY) === 'true';
      }
    } catch {
      // Ignore storage access errors
    }
    return false;
  });

  const toggleExpanded = () => {
    setIsExpanded((prev) => {
      const next = !prev;
      try {
        if (typeof window !== 'undefined' && window.localStorage) {
          window.localStorage.setItem(CRM_SIDEBAR_STORAGE_KEY, String(next));
        }
      } catch {
        // Ignore storage access errors
      }
      return next;
    });
  };
  const [notifications, setNotifications] = useState([
    {
      id: '1',
      title: 'Database Updated',
      desc: '35 new verified leads added for Los Angeles.',
      time: '10m ago',
      read: false,
    },
    {
      id: '2',
      title: 'CSV Export Ready',
      desc: 'Export downloaded successfully.',
      time: '1h ago',
      read: true,
    },
    {
      id: '3',
      title: 'Job Change Alerts',
      desc: '237 prospects changed roles recently.',
      time: '1d ago',
      read: true,
    },
  ]);

  const unreadCount = notifications.filter((n) => !n.read).length;

  const markAllRead = () => {
    setNotifications((prev) => prev.map((n) => ({ ...n, read: true })));
  };

  const clearNotification = (id: string) => {
    setNotifications((prev) => prev.filter((n) => n.id !== id));
  };

  // Close notifications or profile menu on Escape key
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (showNotifications) setShowNotifications(false);
        if (showProfileMenu) setShowProfileMenu(false);
      }
    };
    if (showNotifications || showProfileMenu) {
      window.addEventListener('keydown', handleKeyDown);
      return () => window.removeEventListener('keydown', handleKeyDown);
    }
  }, [showNotifications, showProfileMenu]);

  // CRM left sidebar navigation items covering all dashboard sections
  const PRIMARY_NAV_ITEMS: NavItem[] = [
    ...(isAdmin ? [{ id: 'jfll-customers', label: 'JFLL Customers', icon: Building2, countBadge: '2.7k' }] : []),
    { id: 'apollo', label: 'Apollo', icon: Search, countBadge: '15.5M' },
    { id: 'datamyne', label: 'DataMyne', icon: Database, countBadge: '37.3k' },
    ...(hasTrackerAccess ? [{ id: 'tracker', label: 'Lead Tracker', icon: ClipboardList, countBadge: 'Active' }] : []),
    { id: 'commodity-radar', label: 'Commodity Radar', icon: TrendingUp, countBadge: 'Nov Peak' },
    { id: 'hot-leads', label: 'Hot Leads', icon: Flame, countBadge: '₹46.8Cr' },
    { id: 'report', label: 'Client Reports', icon: FileText },
  ];

  const MOBILE_NAV_LABELS: Record<string, string> = {
    'jfll-customers': 'Customers',
    apollo: 'Apollo',
    datamyne: 'DataMyne',
    tracker: 'Tracker',
    'commodity-radar': 'Radar',
    'hot-leads': 'Hot Leads',
    report: 'Reports',
  };

  return (
    <>
      {/* 1. Desktop Collapsible CRM Left Sidebar (64px icon rail <-> 220px labeled sidebar) */}
      <aside
        className={`hidden md:flex ${isExpanded ? 'w-56' : 'w-16'} h-screen flex-shrink-0 bg-dock flex-col justify-between py-3.5 z-30 select-none border-r border-[#172244]/60 relative transition-all duration-200 ${className}`}
        aria-label="Application Dock Navigation"
      >
        {/* Top Section: Brand Logo, Collapse Toggle & Navigation */}
        <div className={`flex flex-col ${isExpanded ? 'items-stretch' : 'items-center'} w-full space-y-4 overflow-y-auto no-scrollbar`}>
          <div className={`flex items-center ${isExpanded ? 'justify-between px-3' : 'justify-center'} w-full gap-2`}>
            <button
              onClick={() => onNavChange?.('apollo')}
              className="w-10 h-10 rounded-xl bg-white p-1 border border-slate-700/80 flex items-center justify-center shadow-md hover:border-apollo-400/50 hover:shadow-apollo-500/20 transition-all duration-200 group focus:outline-none focus:ring-2 focus:ring-apollo-400 shrink-0"
              title="Jet Freight Logistics - Sourcing Portal"
              aria-label="Jet Freight Home"
            >
              <img
                src="/assets/jfll-logo.jpeg"
                alt="Jet Freight Logistics"
                className="w-full h-full object-contain"
              />
            </button>
            {isExpanded && (
              <div className="min-w-0 flex-1">
                <div className="text-xs font-bold text-white truncate">JFLL LeadForge</div>
                <div className="text-[10px] text-slate-400 truncate">CRM Navigation</div>
              </div>
            )}
            <button
              type="button"
              onClick={toggleExpanded}
              title={isExpanded ? 'Collapse CRM sidebar' : 'Expand CRM sidebar'}
              aria-label={isExpanded ? 'Collapse CRM sidebar' : 'Expand CRM sidebar'}
              className="w-7 h-7 rounded-md flex items-center justify-center text-slate-400 hover:text-white hover:bg-dock-hover transition-colors shrink-0 cursor-pointer"
            >
              {isExpanded ? <PanelLeftClose className="w-4 h-4" /> : <PanelLeftOpen className="w-4 h-4" />}
            </button>
          </div>

          {/* Primary Functional Navigation */}
          <nav
            className={`flex flex-col ${isExpanded ? 'items-stretch px-2.5' : 'items-center px-2'} space-y-1.5 w-full`}
            aria-label="Main Navigation"
          >
            {PRIMARY_NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const isActive =
                item.id === 'apollo'
                  ? activeNav === 'apollo' || activeNav === 'search' || activeNav === 'companies' || activeNav === 'people' || activeNav === 'home'
                  : activeNav === item.id;

              return (
                <button
                  key={item.id}
                  onClick={() => onNavChange?.(item.id)}
                  title={item.label}
                  aria-label={item.label}
                  aria-current={isActive ? 'page' : undefined}
                  className={`${
                    isExpanded ? 'w-full px-2.5 justify-between' : 'w-10 justify-center'
                  } h-10 rounded-lg flex items-center transition-all duration-150 relative group focus:outline-none focus:ring-2 focus:ring-apollo-400 cursor-pointer ${
                    isActive
                      ? 'bg-apollo-500/20 text-[#3890FE] border border-apollo-500/30 shadow-sm'
                      : 'text-slate-400 hover:text-slate-100 hover:bg-dock-hover'
                  }`}
                >
                  <span className="flex items-center gap-2.5 min-w-0">
                    <Icon
                      className={`w-5 h-5 shrink-0 transition-transform duration-150 ${
                        isActive ? 'scale-105 stroke-[2.25]' : 'group-hover:scale-105'
                      }`}
                    />
                    {isExpanded && (
                      <span className="text-xs font-semibold truncate">{item.label}</span>
                    )}
                  </span>

                  {isExpanded && item.countBadge && (
                    <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800/80 text-slate-300 shrink-0">
                      {item.countBadge}
                    </span>
                  )}

                  {item.badge && item.badge > 0 && (
                    <span className="absolute top-1 right-1 px-1 min-w-[14px] h-[14px] rounded-full bg-apollo text-[9px] font-bold text-white flex items-center justify-center">
                      {item.badge}
                    </span>
                  )}

                  {/* Active indicator pill on left */}
                  {isActive && (
                    <span className="absolute -left-2 top-2 bottom-2 w-1 bg-apollo rounded-r" />
                  )}

                  {/* Hover Tooltip */}
                  <span className="absolute left-14 px-2 py-1 bg-slate-900 text-white text-xs font-medium rounded shadow-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-50 border border-slate-700/60">
                    {item.label}
                  </span>
                </button>
              );
            })}
          </nav>
        </div>

        {/* Bottom Section: Live Status, Notifications, Settings & User Profile */}
        <div className="flex flex-col items-center space-y-2 w-full px-2">
          {/* Live Network Status Ring Indicator */}
          <div
            className="w-10 h-10 rounded-lg flex items-center justify-center text-slate-400 hover:text-white transition-colors relative group"
            title="Lead Database: Live & Connected"
            aria-label="Status: Connected"
          >
            <div className="relative w-6 h-6 flex items-center justify-center">
              <svg
                className="w-5 h-5 -rotate-90 text-emerald-400"
                viewBox="0 0 24 24"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
              >
                <circle
                  cx="12"
                  cy="12"
                  r="9"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeOpacity="0.2"
                  className="text-slate-600"
                />
                <circle
                  cx="12"
                  cy="12"
                  r="9"
                  stroke="currentColor"
                  strokeWidth="2.5"
                  strokeDasharray="28 60"
                  strokeLinecap="round"
                />
              </svg>
              <span className="absolute w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
            </div>

            <span className="absolute left-14 px-2 py-1 bg-slate-900 text-white text-xs font-medium rounded shadow-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-50 border border-slate-700/60">
              Database: Connected & Live
            </span>
          </div>

          {/* Notifications (Bell with alert popover) */}
          <div className="relative">
            <button
              onClick={() => {
                setShowNotifications(!showNotifications);
                setShowProfileMenu(false);
              }}
              className={`w-10 h-10 rounded-lg flex items-center justify-center transition-colors relative group focus:outline-none focus:ring-2 focus:ring-apollo-400 ${
                showNotifications ? 'bg-dock-hover text-white' : 'text-slate-400 hover:text-slate-100 hover:bg-dock-hover'
              }`}
              title="Notifications"
              aria-label="Notifications"
            >
              <Bell className="w-5 h-5" />
              {unreadCount > 0 && (
                <span className="absolute top-2.5 right-2.5 w-2 h-2 rounded-full bg-apollo ring-2 ring-dock" />
              )}

              <span className="absolute left-14 px-2 py-1 bg-slate-900 text-white text-xs font-medium rounded shadow-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-50 border border-slate-700/60">
                {unreadCount > 0 ? `${unreadCount} New Alerts` : 'Notifications'}
              </span>
            </button>
          </div>

          {/* Root Admin Portal (Only for Admins/Leadership) */}
          {isAdmin && onOpenAdminPortal && (
            <button
              onClick={onOpenAdminPortal}
              className="w-10 h-10 rounded-lg flex items-center justify-center text-emerald-400 hover:text-emerald-300 hover:bg-dock-hover transition-colors relative group focus:outline-none focus:ring-2 focus:ring-emerald-400 cursor-pointer"
              title="Root Admin Portal (Access & Allowlist)"
              aria-label="Root Administration Portal"
            >
              <ShieldCheck className="w-5 h-5 text-emerald-400" />
              {pendingRequestsCount > 0 && (
                <span className="absolute top-2 right-2 w-2 h-2 rounded-full bg-amber-400 ring-2 ring-dock animate-pulse" />
              )}
              <span className="absolute left-14 px-2 py-1 bg-slate-900 text-white text-xs font-medium rounded shadow-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-50 border border-slate-700/60">
                Admin Portal {pendingRequestsCount > 0 ? `(${pendingRequestsCount} pending)` : ''}
              </span>
            </button>
          )}

          {/* Settings */}
          <button
            onClick={onOpenSettings}
            className="w-10 h-10 rounded-lg flex items-center justify-center text-slate-400 hover:text-slate-100 hover:bg-dock-hover transition-colors relative group focus:outline-none focus:ring-2 focus:ring-apollo-400"
            title="Preferences & Settings"
            aria-label="Settings"
          >
            <Settings className="w-5 h-5 group-hover:rotate-45 transition-transform duration-200" />

            <span className="absolute left-14 px-2 py-1 bg-slate-900 text-white text-xs font-medium rounded shadow-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-50 border border-slate-700/60">
              Prospecting Settings
            </span>
          </button>

          {/* User Profile Avatar with Popover */}
          <div className="pt-1 relative">
            <div className="relative inline-block">
              <button
                onClick={() => {
                  setShowProfileMenu(!showProfileMenu);
                  setShowNotifications(false);
                }}
                className="relative w-8 h-8 rounded-full focus:outline-none focus:ring-2 focus:ring-apollo-400 group bg-gradient-to-br from-blue-600 to-indigo-700 text-white font-bold text-xs flex items-center justify-center border border-white/20 shadow-sm transition-transform active:scale-95 cursor-pointer"
                title={`${resolvedUser.name} (${resolvedUser.email}) · Account & Sign Out`}
                aria-label={`User Account for ${resolvedUser.name}`}
              >
                <span>{getInitials(resolvedUser.name)}</span>
              </button>
              <span
                className="absolute -bottom-0.5 -right-0.5 w-2.5 h-2.5 bg-emerald-500 rounded-full ring-2 ring-dock pointer-events-none z-10"
                title="Active Session"
              />

              <span className="absolute left-14 px-2 py-1 bg-slate-900 text-white text-xs font-medium rounded shadow-lg whitespace-nowrap opacity-0 pointer-events-none group-hover:opacity-100 transition-opacity z-50 border border-slate-700/60">
                {`${resolvedUser.name} · ${resolvedUser.role}`}
              </span>
            </div>
          </div>
        </div>
      </aside>

      {/* 2. Mobile Bottom Navigation Bar (md:hidden) */}
      <nav
        className="md:hidden fixed bottom-0 left-0 right-0 h-14 bg-dock border-t border-[#172244] z-40 flex items-center justify-around px-2 select-none shadow-[0_-4px_12px_rgba(0,0,0,0.15)]"
        aria-label="Mobile Navigation Dock"
      >
        {PRIMARY_NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = activeNav === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onNavChange?.(item.id)}
              className={`flex flex-col items-center justify-center flex-1 py-1 min-h-[44px] transition-colors relative ${
                isActive ? 'text-[#3890FE]' : 'text-slate-400 hover:text-slate-200'
              }`}
              aria-label={item.label}
              aria-current={isActive ? 'page' : undefined}
            >
              <Icon className="w-5 h-5" />
              <span className="text-[10px] font-medium tracking-tight mt-0.5 truncate max-w-[64px]">
                {MOBILE_NAV_LABELS[item.id] || item.label}
              </span>
              {item.badge && item.badge > 0 && (
                <span className="absolute top-1 right-2 px-1 min-w-[12px] h-[12px] rounded-full bg-apollo text-[8px] font-bold text-white flex items-center justify-center">
                  {item.badge}
                </span>
              )}
            </button>
          );
        })}

        {/* Mobile Settings Icon */}
        <button
          onClick={onOpenSettings}
          className="flex flex-col items-center justify-center flex-1 py-1 min-h-[44px] text-slate-400 hover:text-slate-200"
          aria-label="Prospecting Settings"
        >
          <Settings className="w-5 h-5" />
          <span className="text-[10px] font-medium tracking-tight mt-0.5">Settings</span>
        </button>

        {/* Mobile Profile Icon */}
        <button
          onClick={() => {
            setShowProfileMenu(!showProfileMenu);
            setShowNotifications(false);
          }}
          className="flex flex-col items-center justify-center flex-1 py-1 min-h-[44px] text-slate-400 hover:text-slate-200 relative cursor-pointer"
          aria-label={`User Account for ${resolvedUser.name}`}
        >
          <div className="w-6 h-6 rounded-full bg-gradient-to-br from-blue-600 to-indigo-700 text-white font-bold text-[10px] flex items-center justify-center border border-white/20 shadow-xs">
            {getInitials(resolvedUser.name)}
          </div>
          <span className="text-[10px] font-medium tracking-tight mt-0.5 truncate max-w-[60px]">
            {userFirstName}
          </span>
        </button>
      </nav>

      {/* Shared Popovers: Notifications & Profile with Mobile Backdrop */}
      {showNotifications && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-start justify-center sm:justify-start pointer-events-none">
          <div
            className="fixed inset-0 bg-slate-950/40 backdrop-blur-xs pointer-events-auto"
            onClick={() => setShowNotifications(false)}
          />
          <div className="pointer-events-auto w-full max-w-sm sm:w-80 bg-white rounded-t-2xl sm:rounded-xl shadow-2xl border border-slate-200 z-50 overflow-hidden text-slate-800 animate-in fade-in slide-in-from-bottom-4 sm:slide-in-from-left-2 duration-150 mb-14 sm:mb-0 sm:ml-16 sm:mt-auto sm:mb-16">
            <div className="px-4 py-3 bg-slate-50 border-b border-slate-100 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="font-semibold text-xs text-slate-900">Activity & Alerts</span>
                {unreadCount > 0 && (
                  <span className="px-1.5 py-0.5 text-[10px] font-bold bg-apollo/10 text-apollo rounded-full">
                    {unreadCount} new
                  </span>
                )}
              </div>
              <div className="flex items-center gap-2">
                {unreadCount > 0 && (
                  <button
                    onClick={markAllRead}
                    className="text-[11px] text-apollo hover:underline font-medium min-h-[44px] flex items-center"
                  >
                    Mark all read
                  </button>
                )}
                <button
                  onClick={() => setShowNotifications(false)}
                  className="p-1.5 text-slate-400 hover:text-slate-600 rounded-lg min-h-[44px] min-w-[44px] flex items-center justify-center cursor-pointer"
                  aria-label="Close notifications"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            <div className="max-h-72 overflow-y-auto divide-y divide-slate-100">
              {notifications.length === 0 ? (
                <div className="py-8 text-center text-xs text-slate-500">
                  No new notifications
                </div>
              ) : (
                notifications.map((n) => (
                  <div
                    key={n.id}
                    className={`p-3 text-xs hover:bg-slate-50/80 transition-colors flex items-start justify-between gap-2 ${
                      !n.read ? 'bg-blue-50/30' : ''
                    }`}
                  >
                    <div className="flex-1">
                      <div className="flex items-center gap-1.5 font-medium text-slate-900">
                        {!n.read && <span className="w-1.5 h-1.5 rounded-full bg-apollo shrink-0" />}
                        {n.title}
                      </div>
                      <p className="text-slate-600 text-[11px] mt-0.5">{n.desc}</p>
                      <span className="text-[10px] text-slate-500 mt-1 block">{n.time}</span>
                    </div>
                    <button
                      onClick={() => clearNotification(n.id)}
                      className="text-slate-400 hover:text-slate-600 p-2 rounded min-h-[44px] min-w-[44px] flex items-center justify-center cursor-pointer"
                      title="Dismiss"
                      aria-label="Dismiss notification"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {showProfileMenu && (
        <div className="fixed inset-0 z-50 flex items-end sm:items-start justify-center sm:justify-start pointer-events-none">
          <div
            className="fixed inset-0 bg-slate-950/40 backdrop-blur-xs pointer-events-auto"
            onClick={() => setShowProfileMenu(false)}
            aria-hidden="true"
          />
          <div className="pointer-events-auto w-full max-w-sm sm:w-72 bg-white rounded-t-2xl sm:rounded-xl shadow-2xl border border-slate-200 z-50 p-4 sm:p-3 text-slate-800 text-xs animate-in fade-in slide-in-from-bottom-4 sm:slide-in-from-left-2 duration-150 mb-14 sm:mb-0 sm:ml-16 sm:mt-auto sm:mb-16">
            <div className="flex items-center gap-2.5 pb-3 border-b border-slate-100">
              <div className="w-10 h-10 rounded-full bg-gradient-to-br from-blue-600 to-indigo-700 text-white font-bold text-sm flex items-center justify-center shrink-0 border border-white/20 shadow-xs">
                {getInitials(resolvedUser.name)}
              </div>
              <div className="min-w-0 flex-1">
                <div className="font-semibold text-slate-900 truncate text-xs">{resolvedUser.name}</div>
                <div className="text-[11px] text-slate-500 truncate" title={resolvedUser.email}>{resolvedUser.email}</div>
              </div>
              <button
                onClick={() => setShowProfileMenu(false)}
                className="sm:hidden p-1 text-slate-400 hover:text-slate-600 rounded cursor-pointer"
                aria-label="Close profile menu"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="py-2.5 space-y-1.5">
              <div className="flex items-center justify-between py-1 px-1.5 text-slate-600 rounded">
                <span>Role</span>
                <span className="font-semibold text-slate-900 bg-slate-100 px-1.5 py-0.5 rounded text-[10px]">
                  {resolvedUser.role || 'Authorized Personnel'}
                </span>
              </div>
              <div className="flex items-center justify-between py-1 px-1.5 text-slate-600 rounded">
                <span>Workspace</span>
                <span className="font-medium text-slate-700">Jet Freight Logistics</span>
              </div>
            </div>

            {isAdmin && onOpenAdminPortal && (
              <div className="pb-2.5">
                <button
                  onClick={() => {
                    setShowProfileMenu(false);
                    onOpenAdminPortal();
                  }}
                  className="w-full py-1.5 px-2 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 rounded-lg font-semibold text-xs transition-colors flex items-center justify-between cursor-pointer border border-emerald-200"
                >
                  <div className="flex items-center gap-1.5">
                    <ShieldCheck className="w-3.5 h-3.5 text-emerald-600" />
                    <span>Root Admin Portal</span>
                  </div>
                  {pendingRequestsCount > 0 ? (
                    <span className="px-1.5 py-0.5 rounded-full bg-amber-500 text-white text-[10px] font-bold">
                      {pendingRequestsCount}
                    </span>
                  ) : null}
                </button>
              </div>
            )}

            <div className="pt-2.5 border-t border-slate-100 space-y-2">
              <div className="flex items-center justify-between">
                <button
                  onClick={() => {
                    setShowProfileMenu(false);
                    onOpenSettings?.();
                  }}
                  className="text-slate-600 hover:text-slate-900 font-medium flex items-center gap-1.5 min-h-[36px] cursor-pointer"
                >
                  <SlidersHorizontal className="w-3.5 h-3.5" />
                  <span>Preferences</span>
                </button>
                <span className="text-[10px] text-slate-400 font-mono truncate max-w-[120px]">
                  {resolvedUser.email}
                </span>
              </div>
              <button
                onClick={() => {
                  setShowProfileMenu(false);
                  onLogout?.();
                }}
                className="w-full py-2 px-3 bg-red-50 hover:bg-red-100 text-red-700 border border-red-200/80 rounded-lg font-semibold text-xs transition-colors flex items-center justify-center gap-1.5 cursor-pointer shadow-2xs"
                title={`Sign out ${resolvedUser.name} (${resolvedUser.email})`}
              >
                <LogOut className="w-3.5 h-3.5 text-red-600" />
                <span>{`Sign out (${userFirstName})`}</span>
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
};
export default AppDock;
