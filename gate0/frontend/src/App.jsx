import React, { useState, useEffect } from 'react';
import { 
  Header, 
  TopFilterBar, 
  KpiMetrics, 
  CallHistoryTable, 
  CallDetailDrawer, 
  FarmerDirectory, 
  ConsultationView,
  SystemStatusView,
  SettingsView,
  CostAnalyticsView,
  ConfirmHost,
  ServerBanner,
  LoginScreen,
  SignInStatus
} from './components';
import { DashboardShell, useDashboardAppearance, PAGE_TITLES } from './components/DashboardShell';
import { OverviewDashboard, CallSchedule } from './components/OverviewDashboard';
import { SettingsLayout } from './components/SettingsLayout';
import { useVoiceAgentData, useServerWake } from './hooks';
import { getSessionToken, logoutAdmin, loginAdmin, callFarmer } from './utils';

// signingIn: the dashboard is on screen but the sign-in is still finishing in the background (the server may be asleep): nothing is
// requested and the buttons that need the server do nothing until it is done.
function Dashboard({ onLogout, signingIn = false, signIn = null }) {
  const [appearance, setAppearance] = useDashboardAppearance();
  const embeddedPreview = new URLSearchParams(window.location.search).get('dashboardPreview') === 'mobile';

  const {
    farmers,
    callLogs,
    deletedCallLogs,
    filteredCallLogs,
    refreshing,
    triggeringDemo,
    lastSynced,
    missed,
    loading,
    isBackendOnline,
    hasConnected,
    waitingSince,
    errorMessage: _errorMessage,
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
  } = useVoiceAgentData({ enabled: !signingIn });

  useEffect(() => {
    if (embeddedPreview) {
      const tab = new URLSearchParams(window.location.search).get('tab');
      if (tab && PAGE_TITLES[tab] && tab !== 'mock-trust-ai') setActiveTab(tab);
    }
  }, [embeddedPreview, setActiveTab]);
  const navigate = tab => {
    if (tab === 'overview' && activeTab !== 'overview') resetFilters();
    setActiveTab(tab);
  };
  const onPeriod = period => {
    resetFilters();
    if (period === 'twoDays') { setDateFilter('twoDays'); setCustomDate(''); }
  };
  const drill = status => { setStatusFilter(status); setActiveTab('calls'); };
  const onPending = status => { setStatusFilter(status); setActiveTab('calls'); };

  // Check if any filter is active
  const isFiltered = Boolean(searchQuery || dateFilter !== 'today' || districtFilter !== 'all' || languageFilter !== 'all' || statusFilter !== 'all');

  // Handle clicking "View Call Logs" from Farmer Directory
  const handleSelectFarmerFromDirectory = (farmerName) => {
    resetFilters();
    setSearchQuery(farmerName);
    setDateFilter('all');
    setCustomDate('');
    setStatusFilter('all');
    setActiveTab('calls');
  };

  const handleCallBackFarmer = async (call) => {
    const fid = call.farmer_id;
    if (!fid) return;
    await callFarmer(fid, 'retry');
    [1500, 3500].forEach((ms) => setTimeout(() => fetchAllData(false), ms));
  };

  return (
    <DashboardShell activeTab={activeTab} navigate={navigate} onLogout={onLogout} appearance={appearance}
      metrics={summaryMetrics} onPending={onPending} isConnected={isBackendOnline && hasConnected} lastSynced={lastSynced}
      embeddedPreview={embeddedPreview || signingIn}>
          {/* Waking up / offline banner */}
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
            <OverviewDashboard calls={callLogs} metrics={summaryMetrics} period={dateFilter} onPeriod={onPeriod}
              onDrill={drill} onNavigate={navigate} onSelectCall={setSelectedCall} onRefresh={()=>fetchAllData(false)}
              refreshing={refreshing} connected={hasConnected} />
          )}
          {activeTab === 'schedule' && <CallSchedule calls={callLogs} onSelectCall={setSelectedCall} />}
          {activeTab === 'calls' && (
            <>
              <Header isBackendOnline={isBackendOnline && hasConnected && !signingIn}
                onTriggerDemo={signingIn ? () => {} : triggerDemo} triggeringDemo={triggeringDemo}
                autoDispatcher={autoDispatcher} onToggleAutoDispatcher={signingIn ? () => {} : toggleAutoDispatcher} />
              {/* KPI Metrics */}
              <KpiMetrics
                metrics={summaryMetrics}
                loading={!hasConnected}
                statusFilter={statusFilter}
                setStatusFilter={setStatusFilter}
              />

              {/* Filters, below the summary cards */}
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

              {/* Call History Table */}
              <CallHistoryTable
                callLogs={filteredCallLogs}
                onSelectCall={(call) => setSelectedCall(call)}
                selectedCallId={selectedCall?.call_id}
                onResetFilters={resetFilters}
                isFiltered={isFiltered}
                isBackendOnline={isBackendOnline}
                loading={!hasConnected}
                refreshing={refreshing}
                lastSynced={lastSynced}
                missed={missed}
                onRefresh={() => fetchAllData(false)}
                onCallBack={handleCallBackFarmer}
              />
            </>
          )}

          {activeTab === 'farmers' && (
            <FarmerDirectory
              farmers={farmers}
              callLogs={callLogs}
              onSelectFarmer={handleSelectFarmerFromDirectory}
              onImported={() => fetchAllData(false)}
              isLive={Boolean(autoDispatcher?.live)}
            />
          )}

          {activeTab === 'consultation' && !signingIn && <ConsultationView onFarmersChanged={() => fetchAllData(false)} />}

          {activeTab === 'cost' && (
            <CostAnalyticsView isBackendOnline={isBackendOnline} callLogs={deletedCallLogs.length ? [...callLogs, ...deletedCallLogs] : callLogs} />
          )}

          {activeTab === 'system' && (
            <SystemStatusView isBackendOnline={isBackendOnline} />
          )}

          {activeTab === 'settings' && (
            <SettingsLayout appearance={appearance} setAppearance={setAppearance}>
            {!signingIn && <SettingsView
              autoDispatcher={autoDispatcher}
              onToggleAutoDispatcher={toggleAutoDispatcher}
              onSaved={() => fetchAllData(false)}
            />}
            </SettingsLayout>
          )}
      <ConfirmHost />

      {/* Slide-over Inspection Drawer for Call Details */}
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
    </DashboardShell>
  );
}

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function App() {
  const [sessionToken, setSessionToken] = useState(() => getSessionToken());
  const [pending, setPending] = useState(null);          // { username, password } while the sign-in finishes in the background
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

  // Mock Trust AI sent the person here to sign in: back to it afterwards. Only to that page of this site, never elsewhere.
  useEffect(() => {
    const next = new URLSearchParams(window.location.search).get('next') || '';
    if (sessionToken && /^\/mock-trust-ai(\.html)?(#edit=[\w-]+)?$/.test(next)) window.location.replace(next);
  }, [sessionToken]);

  // The one wake-up of the server: it starts when the sign-in page opens and goes on while the sign-in waits (never a second wake).
  const wake = useServerWake(!sessionToken);
  const [retrying, setRetrying] = useState(false);       // the server went back to sleep between the wake and the sign-in

  // The sign-in itself: once the server has answered, check the details; a start-up error right after is tried again, a wrong
  // password is not. The person is already looking at the dashboard meanwhile.
  useEffect(() => {
    if (!pending || wake.server !== 'ready') return undefined;
    let stopped = false;
    (async () => {
      for (let attempt = 0; ; attempt += 1) {
        try {
          await loginAdmin(pending.username, pending.password);       // stores the session: the dashboard then starts loading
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

  // what the banner on the dashboard shows while the sign-in is finishing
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
    <Dashboard
      onLogout={signingIn ? () => setPending(null) : logoutAdmin}
      signingIn={signingIn}
      signIn={signingIn ? { username: pending?.username, info } : null}
    />
  );
}

export default App;

