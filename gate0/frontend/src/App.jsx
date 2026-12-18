import React, { useState, useEffect } from 'react';
import {
  Sidebar,
  Header,
  TopFilterBar,
  KpiMetrics,
  CallHistoryTable,
  CallDetailDrawer,
  FarmerDirectory,
  SystemStatusView,
  SettingsView,
  CostAnalyticsView,
  ConfirmHost,
  ServerBanner,
  LoginScreen,
  SignInStatus,
} from './components';
import { MobileDashboard } from './mobile/MobileDashboard';
import { useVoiceAgentData, useServerWake, useViewportMode } from './hooks';
import { getSessionToken, getAdminUser, logoutAdmin, loginAdmin, callFarmer } from './utils';

/** Full Desktop Website Dashboard shell (completely separate from MobileDashboard). */
function WebsiteDashboard({ data, onLogout, signingIn = false, signIn = null, onSwitchToMobile }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const {
    farmers,
    callLogs,
    filteredCallLogs,
    refreshing,
    triggeringDemo,
    syncStatus,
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

  const handleSelectFarmerFromDirectory = (farmerName) => {
    setSearchQuery(farmerName);
    setActiveTab('overview');
  };

  const handleCallBackFarmer = async (call) => {
    const fid = call.farmer_id;
    if (!fid) return;
    await callFarmer(fid, 'retry');
    [1500, 3500].forEach((ms) => setTimeout(() => fetchAllData(false), ms));
  };

  return (
    <div className="min-h-screen sm:h-screen sm:overflow-hidden bg-[#F5F7FA] text-slate-900 flex flex-col font-sans antialiased">
      {/* Top Header with ≡ Toggle + Agrythm Logo */}
      <Header
        onRefresh={signingIn ? () => {} : () => fetchAllData(false)}
        refreshing={refreshing}
        syncStatus={syncStatus}
        isBackendOnline={isBackendOnline && hasConnected}
        activeTab={activeTab}
        onTriggerDemo={signingIn ? () => {} : triggerDemo}
        triggeringDemo={triggeringDemo}
        autoDispatcher={autoDispatcher}
        onToggleAutoDispatcher={signingIn ? () => {} : toggleAutoDispatcher}
        onOpenSidebar={() => setSidebarOpen((o) => !o)}
        sidebarOpen={sidebarOpen}
        onLogout={onLogout}
        onSwitchToMobile={onSwitchToMobile}
      />

      {/* Body: Collapsible Left Rail + Scrollable Content */}
      <div className="flex-1 flex min-w-0 sm:min-h-0 sm:overflow-hidden">
        <Sidebar
          activeTab={activeTab}
          setActiveTab={setActiveTab}
          isOpen={sidebarOpen}
          setIsOpen={setSidebarOpen}
          loggedInUser={signIn?.username || getAdminUser()}
          autoDispatcher={autoDispatcher}
          onToggleAutoDispatcher={signingIn ? () => {} : toggleAutoDispatcher}
          onTriggerDemo={signingIn ? () => {} : triggerDemo}
          triggeringDemo={triggeringDemo}
          isBackendOnline={isBackendOnline && hasConnected}
          onSwitchToMobile={onSwitchToMobile}
        />

        <div className="flex-1 min-w-0 sm:overflow-y-auto">
          <main className="max-w-7xl w-full mx-auto px-3 sm:px-6 lg:px-8 py-3 sm:py-6 md:py-8 space-y-3 sm:space-y-6">
          {signingIn ? (
            <SignInStatus username={signIn?.username} info={signIn?.info} onCancel={onLogout} />
          ) : (
            <ServerBanner
              isOnline={isBackendOnline}
              loading={loading}
              hasConnected={hasConnected}
              waitingSince={waitingSince}
              onRetry={() => fetchAllData(false)}
            />
          )}

          {activeTab === 'overview' && (
            <div key="overview" className="space-y-3 sm:space-y-6 ui-view-enter">
              <KpiMetrics
                metrics={summaryMetrics}
                loading={!hasConnected}
                statusFilter={statusFilter}
                setStatusFilter={setStatusFilter}
              />

              <TopFilterBar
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
                totalCount={callLogs.length}
                filteredCount={filteredCallLogs.length}
                resetFilters={resetFilters}
                availableDistricts={availableDistricts}
                availableLanguages={availableLanguages}
              />

              <CallHistoryTable
                callLogs={filteredCallLogs}
                onSelectCall={(call) => setSelectedCall(call)}
                selectedCallId={selectedCall?.call_id}
                onResetFilters={resetFilters}
                isFiltered={isFiltered}
                isBackendOnline={isBackendOnline}
                loading={!hasConnected}
                refreshing={refreshing}
                onRefresh={() => fetchAllData(false)}
                onCallBack={handleCallBackFarmer}
              />
            </div>
          )}

          {activeTab === 'farmers' && (
            <div key="farmers" className="ui-view-enter">
              <FarmerDirectory
                farmers={farmers}
                callLogs={callLogs}
                onSelectFarmer={handleSelectFarmerFromDirectory}
                onImported={() => fetchAllData(false)}
                isLive={Boolean(autoDispatcher?.live)}
              />
            </div>
          )}

          {activeTab === 'cost' && (
            <div key="cost" className="ui-view-enter">
              <CostAnalyticsView
                isBackendOnline={isBackendOnline}
                callLogs={callLogs}
                farmers={farmers}
                summaryMetrics={summaryMetrics}
                autoDispatcher={autoDispatcher}
                onSelectCall={(call) => setSelectedCall(call)}
                onFilterDistrict={(dist) => {
                  setDistrictFilter(dist);
                  setActiveTab('overview');
                }}
              />
            </div>
          )}

          {activeTab === 'system' && (
            <div key="system" className="ui-view-enter">
              <SystemStatusView
                isBackendOnline={isBackendOnline}
                onOpenSettings={() => setActiveTab('settings')}
              />
            </div>
          )}

          {activeTab === 'settings' && !signingIn && (
            <div key="settings" className="ui-view-enter">
              <SettingsView
                autoDispatcher={autoDispatcher}
                onToggleAutoDispatcher={toggleAutoDispatcher}
                onSaved={() => fetchAllData(false)}
              />
            </div>
          )}
        </main>
        </div>
      </div>

      <ConfirmHost />

      {selectedCall && (
        <CallDetailDrawer
          call={callLogs.find((c) => c.call_id === selectedCall.call_id) || selectedCall}
          onClose={() => setSelectedCall(null)}
          onCallBack={handleCallBackFarmer}
          onRefreshData={() => fetchAllData(false)}
          allCalls={callLogs}
          onSelectCall={setSelectedCall}
        />
      )}
    </div>
  );
}

function AuthenticatedShell({ onLogout, signingIn = false, signIn = null }) {
  const data = useVoiceAgentData({ enabled: !signingIn });
  const { isMobileView, switchToMobile, switchToWebsite } = useViewportMode();

  if (isMobileView) {
    return (
      <MobileDashboard
        data={data}
        onLogout={onLogout}
        signingIn={signingIn}
        signIn={signIn}
        onSwitchToWebsite={switchToWebsite}
      />
    );
  }

  return (
    <WebsiteDashboard
      data={data}
      onLogout={onLogout}
      signingIn={signingIn}
      signIn={signIn}
      onSwitchToMobile={switchToMobile}
    />
  );
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function App() {
  const [sessionToken, setSessionToken] = useState(() => getSessionToken());
  const [pending, setPending] = useState(null);
  const [loginError, setLoginError] = useState('');

  useEffect(() => {
    const handleAuth = () => {
      setSessionToken(getSessionToken());
    };
    window.addEventListener('gate0-auth-change', handleAuth);
    window.addEventListener('gate0-unauthorized', handleAuth);
    return () => {
      window.removeEventListener('gate0-auth-change', handleAuth);
      window.removeEventListener('gate0-unauthorized', handleAuth);
    };
  }, []);

  const wake = useServerWake(!sessionToken);
  const [retrying, setRetrying] = useState(false);

  useEffect(() => {
    if (!pending || wake.server !== 'ready') return undefined;
    let stopped = false;
    (async () => {
      for (let attempt = 0; ; attempt += 1) {
        try {
          await loginAdmin(pending.username, pending.password);
          if (!stopped) setPending(null);
          return;
        } catch (err) {
          if (stopped) return;
          if (err.transient && attempt < 10) {
            setRetrying(true);
            await wait(3000);
            continue;
          }
          setRetrying(false);
          setPending(null);
          setLoginError(err.transient ? 'The server did not answer. Check that the Render service shows Live, then try again.' : (err.message || 'Invalid username or password.'));
          return;
        }
      }
    })();
    return () => { stopped = true; };
  }, [pending, wake.server]);

  const info = {
    phase: wake.server === 'unconfigured' ? 'unconfigured' : (wake.server === 'ready' && !retrying ? 'signing' : 'waking'),
    seconds: wake.seconds,
    last: wake.last,
  };

  const signIn = (username, password) => {
    setLoginError('');
    setRetrying(false);
    setPending({ username, password });
  };

  if (!sessionToken && !pending) {
    return <LoginScreen onSignIn={signIn} initialError={loginError} wake={wake} />;
  }

  const signingIn = !sessionToken;
  return (
    <AuthenticatedShell
      onLogout={signingIn ? () => setPending(null) : logoutAdmin}
      signingIn={signingIn}
      signIn={signingIn ? { username: pending?.username, info } : null}
    />
  );
}

export default App;
