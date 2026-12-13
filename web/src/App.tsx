import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { FormEvent } from 'react';
import { api, generateTestCases, type Application, type AuthProfile, type AuthSession, type Discovery, type Run, type TestCase } from './api';

type Section = 'overview' | 'applications' | 'test-cases' | 'runs' | 'settings';

export default function App() {
  const [section, setSection] = useState<Section>('overview');
  const [applications, setApplications] = useState<Application[]>([]);
  const [testCases, setTestCases] = useState<TestCase[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [selectedAppId, setSelectedAppId] = useState('');
  const [selectedAuthProfileId, setSelectedAuthProfileId] = useState('');
  const [authSession, setAuthSession] = useState<AuthSession | null>(null);
  const [latestDiscovery, setLatestDiscovery] = useState<Discovery | null>(null);
  const [status, setStatus] = useState<any>(null);
  const [overview, setOverview] = useState<any>(null);
  const [selectedCases, setSelectedCases] = useState<string[]>([]);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState<{ type: 'success' | 'error' | 'info'; text: string } | null>(null);
  const [form, setForm] = useState({ name: '', baseUrl: '', environment: 'development', authLoginOrigins: '' });
  const [profileForm, setProfileForm] = useState({ role: 'QA user', authenticatedPath: '/dashboard', authenticatedText: '' });
  const completedAuthSessions = useRef(new Set<string>());
  const completedDiscoveries = useRef(new Set<string>());
  const refreshRequestId = useRef(0);
  const startAutomaticDiscovery = useRef<(applicationId: string, profileId: string) => Promise<void>>(async () => undefined);

  const selectedApp = useMemo(() => applications.find((app) => app.id === selectedAppId), [applications, selectedAppId]);
  const visibleCases = useMemo(() => testCases.filter((testCase) => !selectedAppId || testCase.applicationId === selectedAppId), [testCases, selectedAppId]);
  const approvedCases = visibleCases.filter((testCase) => testCase.status === 'approved');

  const refresh = useCallback(async () => {
    const requestId = ++refreshRequestId.current;
    const [apps, cases, runList, statusData, overviewData] = await Promise.all([
      api<Application[]>('/applications'), api<TestCase[]>('/test-cases'), api<Run[]>('/runs'), api('/status'), api('/overview'),
    ]);
    if (requestId !== refreshRequestId.current) return;
    setApplications(apps); setTestCases(cases); setRuns(runList); setStatus(statusData); setOverview(overviewData);
    if (!selectedAppId && apps[0]) {
      setSelectedAppId(apps[0].id);
      setSelectedAuthProfileId(apps[0].authProfiles?.[0]?.id || '');
    }
  }, [selectedAppId]);

  useEffect(() => { refresh().catch((error) => setNotice({ type: 'error', text: error.message })); }, [refresh]);
  useEffect(() => {
    const activeRuns = runs.filter((run) => run.status === 'queued' || run.status === 'running');
    if (activeRuns.length === 0) return;
    let polling = false;
    const timer = window.setInterval(() => {
      if (polling) return;
      polling = true;
      Promise.all(activeRuns.map((run) => api<Run>(`/runs/${run.id}`)))
        .then((updates) => {
          const byId = new Map(updates.map((run) => [run.id, run]));
          setRuns((current) => current.map((run) => byId.get(run.id) || run));
        })
        .catch((error) => {
          setNotice({ type: 'error', text: error instanceof Error ? error.message : String(error) });
        })
        .finally(() => { polling = false; });
    }, 1800);
    return () => window.clearInterval(timer);
  }, [runs]);
  useEffect(() => {
    if (!authSession || !['starting', 'waiting_for_user'].includes(authSession.status)) return;
    let active = true;
    const timer = window.setInterval(async () => {
      try {
        const updated = await api<AuthSession>(`/auth-sessions/${authSession.id}`);
        if (!active) return;
        setAuthSession(updated);
        if (['completed', 'failed', 'cancelled'].includes(updated.status)) {
          window.clearInterval(timer);
          if (updated.status === 'completed') {
            api<Application>(`/applications/${updated.applicationId}`)
              .then((application) => {
                setApplications((current) => current.map((item) => item.id === application.id ? application : item));
              })
              .catch((error) => setNotice({ type: 'error', text: error.message }));
            setNotice({ type: 'info', text: 'Sign-in verified. Starting authenticated application discovery.' });
            if (!completedAuthSessions.current.has(updated.id)) {
              completedAuthSessions.current.add(updated.id);
              startAutomaticDiscovery.current(updated.applicationId, updated.profileId).catch((error) => {
                setNotice({ type: 'error', text: error instanceof Error ? error.message : String(error) });
              });
            }
          } else {
            setNotice({ type: updated.status === 'cancelled' ? 'info' : 'error', text: updated.error || `Sign-in ${updated.status}.` });
          }
        }
      } catch (error) {
        if (!active) return;
        window.clearInterval(timer);
        setNotice({ type: 'error', text: error instanceof Error ? error.message : String(error) });
      }
    }, 1000);
    return () => { active = false; window.clearInterval(timer); };
  }, [authSession?.id, authSession?.status]);

  const runAction = async (label: string, fn: () => Promise<void>, refreshAfter = true) => {
    setBusy(label); setNotice(null);
    try { await fn(); if (refreshAfter) await refresh(); }
    catch (error) { setNotice({ type: 'error', text: error instanceof Error ? error.message : String(error) }); }
    finally { setBusy(''); }
  };

  const addApplication = async (event: FormEvent) => {
    event.preventDefault();
    await runAction('Adding application', async () => {
      const created = await api<Application>('/applications', {
        method: 'POST',
        body: JSON.stringify({
          ...form,
          authLoginOrigins: form.authLoginOrigins.split(/[\s,]+/).map((origin) => origin.trim()).filter(Boolean),
        }),
      });
      setApplications((current) => [created, ...current]); setSelectedAppId(created.id);
      setSelectedAuthProfileId('');
      setForm({ name: '', baseUrl: '', environment: 'development', authLoginOrigins: '' });
      setNotice({ type: 'success', text: 'Application added. You can now start browser discovery.' });
    }, false);
  };

  const createAuthProfile = async (event: FormEvent) => {
    event.preventDefault();
    if (!selectedApp) return;
    await runAction('Creating role profile', async () => {
      const profile = await api<AuthProfile>(`/applications/${selectedApp.id}/auth-profiles`, {
        method: 'POST',
        body: JSON.stringify(profileForm),
      });
      setApplications((current) => current.map((app) => app.id === selectedApp.id
        ? { ...app, authProfiles: [...(app.authProfiles || []), profile] }
        : app));
      setSelectedAuthProfileId(profile.id);
      setProfileForm({ role: 'QA user', authenticatedPath: '/dashboard', authenticatedText: '' });
      setNotice({ type: 'success', text: 'Role profile created. Passwords are entered only in the target browser.' });
    }, false);
  };

  const startAuthLogin = async (profileId: string) => {
    if (!selectedApp) return;
    await runAction('Opening sign-in browser', async () => {
      const session = await api<AuthSession>(`/applications/${selectedApp.id}/auth-profiles/${profileId}/login`, {
        method: 'POST',
        body: '{}',
      });
      setAuthSession(session);
      setNotice({
        type: 'info',
        text: session.status === 'waiting_for_user'
          ? 'An active sign-in session was reconnected. Continue in its browser, or cancel it here to start over.'
          : 'The sign-in browser is starting. Complete sign-in there, then return here to verify and save the session.',
      });
    }, false);
  };

  const completeAuthLogin = async () => {
    if (!authSession) return;
    await runAction('Saving authenticated session', async () => {
      const session = await api<AuthSession>(`/auth-sessions/${authSession.id}/complete`, { method: 'POST', body: '{}' });
      setAuthSession(session);
      setNotice({ type: 'info', text: 'Checking the configured signed-in page and saving encrypted browser state.' });
    }, false);
  };

  const cancelAuthLogin = async () => {
    if (!authSession) return;
    await runAction('Cancelling sign-in', async () => {
      const session = await api<AuthSession>(`/auth-sessions/${authSession.id}/cancel`, { method: 'POST', body: '{}' });
      setAuthSession(session);
    }, false);
  };

  const checkAuthProfile = async (profileId: string) => {
    if (!selectedApp) return;
    await runAction('Checking sign-in session', async () => {
      const profile = await api<AuthProfile>(`/applications/${selectedApp.id}/auth-profiles/${profileId}/check`, { method: 'POST', body: '{}' });
      setApplications((current) => current.map((app) => app.id === selectedApp.id
        ? { ...app, authProfiles: app.authProfiles.map((item) => item.id === profileId ? profile : item) }
        : app));
      setNotice({ type: 'success', text: 'The saved role session is valid.' });
    }, false);
  };

  const deleteAuthProfile = async (profileId: string) => {
    if (!selectedApp) return;
    await runAction('Revoking role session', async () => {
      await api(`/applications/${selectedApp.id}/auth-profiles/${profileId}`, { method: 'DELETE' });
      setApplications((current) => current.map((app) => app.id === selectedApp.id
        ? { ...app, authProfiles: app.authProfiles.filter((profile) => profile.id !== profileId) }
        : app));
      setSelectedAuthProfileId('');
      setNotice({ type: 'success', text: 'Role profile and encrypted session removed.' });
    }, false);
  };

  const seedDemo = async () => runAction('Preparing demo', async () => {
    const app = await api<Application>('/demo/seed', { method: 'POST' });
    setApplications((current) => [app, ...current.filter((item) => item.id !== app.id)]);
    setSelectedAppId(app.id); setSection('applications');
    setNotice({ type: 'success', text: 'Sample application is ready at ' + app.baseUrl });
  }, false);

  const startDiscoveryFor = async (applicationId: string, authProfileId: string | null, generateBaseline: boolean) => {
    const discovery = await api<Discovery>(`/applications/${applicationId}/discover`, {
      method: 'POST',
      body: JSON.stringify({ authProfileId }),
    });
    setSelectedAppId(applicationId);
    setSelectedAuthProfileId(authProfileId || '');
    setLatestDiscovery(discovery);
    setSection('applications');
    setNotice({ type: 'info', text: 'Authenticated discovery started. The dashboard will continue when inspection finishes.' });
    pollDiscovery(discovery.id, applicationId, generateBaseline);
  };

  const startDiscovery = async () => {
    if (!selectedApp) return;
    await runAction('Exploring application', () => startDiscoveryFor(
      selectedApp.id,
      selectedAuthProfileId || null,
      false,
    ), false);
  };

  const pollDiscovery = (id: string, applicationId: string, generateBaseline: boolean) => {
    const timer = window.setInterval(async () => {
      try {
        const discovery = await api<Discovery>(`/discoveries/${id}`);
        setLatestDiscovery(discovery);
        if (['completed', 'partial', 'failed', 'auth_required'].includes(discovery.status)) {
          window.clearInterval(timer);
          if (completedDiscoveries.current.has(id)) return;
          completedDiscoveries.current.add(id);
          if (discovery.status === 'completed') {
            if (generateBaseline) {
              setNotice({ type: 'info', text: `Discovery complete (${discovery.pages.length} page(s)). Generating read-only baseline tests for review.` });
              await generateCasesFor(applicationId, id, 'rules');
            } else {
              setNotice({ type: 'success', text: `Discovery complete. ${discovery.pages.length} page(s) inspected using ${discovery.provider}.` });
            }
          } else if (discovery.status === 'partial') {
            setNotice({ type: 'info', text: discovery.error || 'Discovery coverage is partial. Review skipped or failed routes and run discovery again before generating tests.' });
          } else {
            setNotice({ type: discovery.status === 'auth_required' ? 'info' : 'error', text: discovery.error || 'Discovery failed.' });
          }
        }
      } catch (error) {
        window.clearInterval(timer);
        setNotice({ type: 'error', text: error instanceof Error ? error.message : String(error) });
      }
    }, 1500);
  };

  startAutomaticDiscovery.current = async (applicationId, profileId) => {
    setBusy('Starting authenticated discovery');
    try {
      await startDiscoveryFor(applicationId, profileId, true);
    } finally {
      setBusy('');
    }
  };

  const generateCasesFor = async (applicationId: string, discoveryId: string, mode: 'auto' | 'rules') => {
    await runAction('Generating tests', async () => {
      const created = await generateTestCases(applicationId, discoveryId, mode);
      if (created.length === 0) {
        setNotice({ type: 'info', text: 'No baseline tests could be generated from this discovery. Verify the discovered pages and retry.' });
        return;
      }
      refreshRequestId.current += 1;
      setTestCases((current) => {
        const existingIds = new Set(current.map((testCase) => testCase.id));
        return [...created.filter((testCase) => !existingIds.has(testCase.id)), ...current];
      });
      setSection('test-cases');
      const source = created[0]?.generatedBy === 'gemini' ? 'with Gemini' : 'using the deterministic baseline';
      setNotice({ type: 'success', text: `Generated ${created.length} test case(s) ${source}. Review and approve each case before execution.` });
    }, false);
  };

  const generateCases = async (mode: 'auto' | 'rules' = 'auto') => {
    if (!selectedApp || !latestDiscovery || latestDiscovery.status !== 'completed') return;
    await generateCasesFor(selectedApp.id, latestDiscovery.id, mode);
  };

  const decideCase = async (id: string, decision: 'approve' | 'reject') => {
    await runAction(decision === 'approve' ? 'Approving test' : 'Rejecting test', async () => {
      await api(`/test-cases/${id}/decision`, {
        method: 'POST',
        body: JSON.stringify({ decision, reviewer: 'Local QA Reviewer' }),
      });
      refreshRequestId.current += 1;
      setTestCases((current) => current.map((testCase) => testCase.id === id
        ? { ...testCase, status: decision === 'approve' ? 'approved' : 'rejected' }
        : testCase));
      setNotice({ type: 'success', text: `Test case ${decision === 'approve' ? 'approved' : 'rejected'}.` });
    }, false);
  };

  const executeCases = async (caseIds: string[]) => {
    if (!selectedApp || caseIds.length === 0) return;
    await runAction('Queueing test run', async () => {
      const run = await api<Run>('/runs', { method: 'POST', body: JSON.stringify({ applicationId: selectedApp.id, testCaseIds: caseIds }) });
      setRuns((current) => [run, ...current]); setSelectedCases([]); setSection('runs');
      setNotice({ type: 'info', text: 'Approved tests queued. Execution is running in an isolated Playwright context per case.' });
    }, false);
  };

  const toggleCase = (id: string) => setSelectedCases((current) => current.includes(id) ? current.filter((x) => x !== id) : [...current, id]);

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand-lockup"><div className="brand-mark">Q</div><div><strong>QA Studio</strong><span>Autonomous testing</span></div></div>
      <div className="workspace-label">WORKSPACE</div>
      <nav className="nav-list">
        {([['overview', 'Overview', '◫'], ['applications', 'Applications', '▣'], ['test-cases', 'Test cases', '☷'], ['runs', 'Run history', '◷'], ['settings', 'Settings', '⚙']] as [Section, string, string][]).map(([key, label, icon]) =>
          <button key={key} className={`nav-item ${section === key ? 'active' : ''}`} onClick={() => setSection(key)}><span>{icon}</span>{label}</button>)}
      </nav>
      <div className="sidebar-footer"><span className="online-dot"/> Local agent <small>v0.2 source baseline</small></div>
    </aside>

    <main className="main-area">
      <header className="topbar"><div><div className="eyebrow">AUTONOMOUS QUALITY ENGINEERING</div><h1>{section === 'overview' ? 'Testing overview' : section === 'applications' ? 'Applications' : section === 'test-cases' ? 'Test case review' : section === 'runs' ? 'Execution history' : 'Agent settings'}</h1></div>
        <div className="topbar-right"><span className={`status-chip ${status?.geminiConfigured ? 'configured' : 'warning'}`}><i/>{status?.geminiConfigured ? 'Gemini configured' : 'Gemini not configured'}</span><span className="avatar">QA</span></div>
      </header>

      {notice && <div className={`notice ${notice.type}`}><span>{notice.type === 'error' ? '!' : notice.type === 'success' ? '✓' : 'i'}</span>{notice.text}<button onClick={() => setNotice(null)}>×</button></div>}

      {section === 'overview' && <>
        <section className="hero-panel"><div><div className="hero-kicker">DISCOVER · GENERATE · REVIEW · EXECUTE</div><h2>Test applications with evidence, not assumptions.</h2><p>Configure a web application, let the browser explorer map its UI, review AI-generated scenarios, then run approved checks with Playwright.</p><div className="hero-actions"><button className="btn btn-primary" onClick={() => setSection('applications')}>Configure application <b>→</b></button><button className="btn btn-light" onClick={seedDemo} disabled={!!busy}>{busy === 'Preparing demo' ? 'Preparing…' : 'Try sample application'}</button></div></div><div className="hero-graphic"><div className="orbit orbit-one"/><div className="orbit orbit-two"/><div className="core-symbol">✳</div><div className="float-tag tag-a">DOM discovery</div><div className="float-tag tag-b">AI test design</div><div className="float-tag tag-c">Playwright</div></div></section>
        <section className="metric-grid">
          <Metric label="Applications" value={overview?.applications ?? 0} hint="Configured targets" icon="▣"/>
          <Metric label="Generated tests" value={overview?.testCases ?? 0} hint={`${overview?.approvedCases ?? 0} approved for execution`} icon="☷"/>
          <Metric label="Test runs" value={overview?.runs ?? 0} hint="Evidence-backed executions" icon="◷"/>
          <Metric label="Discoveries" value={overview?.discoveries ?? 0} hint="Browser exploration sessions" icon="⌕"/>
        </section>
        <section className="content-grid"><div className="panel"><div className="panel-heading"><div><h3>How an autonomous run works</h3><p>The agent lifecycle is gated and traceable.</p></div><span className="mini-tag">CONTROLLED</span></div><div className="lifecycle">{[['01','Explore','Python Playwright inspects pages and classifies visible UI components.'],['02','Architect','Gemini proposes tests from captured evidence.'],['03','Approve','Reviewer validates the test oracle and safety policy.'],['04','Execute','Python Playwright performs the approved browser steps.'],['05','Report','Screenshots, traces and failures are attached.']].map(([num,title,body])=><div className="lifecycle-row" key={num}><div className="step-index">{num}</div><div><strong>{title}</strong><p>{body}</p></div></div>)}</div></div>
          <div className="panel"><div className="panel-heading"><div><h3>Agent readiness</h3><p>Local environment configuration</p></div></div><Readiness label="Python API" value="FastAPI orchestration backend" state="ready"/><Readiness label="Playwright runtime" value="Python Chromium worker" state="ready"/><Readiness label="Gemini test architect" value={status?.geminiConfigured ? status.geminiModel : 'Add GEMINI_API_KEY'} state={status?.geminiConfigured ? 'ready' : 'warning'}/><Readiness label="Mutating test actions" value="Disabled by default" state="locked"/><div className="safe-note"><b>Safe by default</b><span>Production targets and business-changing actions are blocked unless explicitly enabled in local configuration.</span></div></div></section>
        <section className="panel"><div className="panel-heading"><div><h3>Recent test runs</h3><p>Latest execution activity</p></div><button className="text-button" onClick={() => setSection('runs')}>View all →</button></div><RunTable runs={runs.slice(0, 5)} onOpen={() => setSection('runs')}/></section>
      </>}

      {section === 'applications' && <section className="content-grid app-grid">
        <div className="panel">
          <div className="panel-heading"><div><h3>Configure target application</h3><p>Use an application you are authorized to test, preferably QA/staging.</p></div></div>
          <form className="stack-form" onSubmit={addApplication}>
            <label>Application name<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="e.g. Ayksa Admin Portal" required minLength={2}/></label>
            <label>Application base URL<input type="text" value={form.baseUrl} onChange={(e) => setForm({ ...form, baseUrl: e.target.value })} placeholder="http://localhost:3000 or ayksa-qa.example.com" required/></label>
            <label>Environment<select value={form.environment} onChange={(e) => setForm({ ...form, environment: e.target.value })}><option value="development">Development</option><option value="staging">Staging / QA</option><option value="production">Production (disabled by default)</option></select></label>
            <label>Sign-in / SSO origins (optional)<input value={form.authLoginOrigins} onChange={(e) => setForm({ ...form, authLoginOrigins: e.target.value })} placeholder="https://login.example.com" /></label>
            <div className="form-note">Never include credentials, query parameters, or fragments in a URL. SSO origins are used only during interactive sign-in, not test navigation.</div>
            <button className="btn btn-primary" disabled={!!busy}>{busy === 'Adding application' ? 'Adding…' : 'Add application'}</button>
          </form>
        </div>
        <div className="panel">
          <div className="panel-heading"><div><h3>Configured applications</h3><p>Select a target to discover and test.</p></div><span className="count-badge">{applications.length}</span></div>
          <div className="app-list">{applications.length === 0 && <EmptyState title="No applications yet" body="Add an app or load the built-in sample to try the workflow."/>}{applications.map((app) => <button key={app.id} className={`app-row ${selectedAppId === app.id ? 'selected' : ''}`} onClick={() => { setSelectedAppId(app.id); setSelectedAuthProfileId(app.authProfiles?.[0]?.id || ''); setLatestDiscovery(null); }}><span className="app-icon">{app.name.slice(0,1).toUpperCase()}</span><span className="app-meta"><b>{app.name}</b><small>{app.baseUrl}</small><small className="mono">Application ID: {app.id}</small><em>{app.environment}</em></span><span className="app-check">{selectedAppId === app.id ? '●' : '○'}</span></button>)}</div>
        </div>
        <div className="panel full-width">
          <div className="panel-heading"><div><h3>Authentication and application explorer</h3><p>Credentials are entered only in the locally opened target browser. QA Studio stores an encrypted session, never the password.</p></div><span className="mini-tag">READ-ONLY</span></div>
          <div className="selected-app-line">{selectedApp ? <><b>{selectedApp.name}</b><span>{selectedApp.baseUrl}</span></> : <span>Select or add an application first.</span>}</div>
          {selectedApp && <div className="auth-workflow">
            <label>Role profile
              <select value={selectedAuthProfileId} onChange={(event) => setSelectedAuthProfileId(event.target.value)}>
                <option value="">Public / anonymous</option>
                {(selectedApp.authProfiles || []).map((profile) => <option key={profile.id} value={profile.id}>{profile.role} · {profile.status}</option>)}
              </select>
            </label>
            {selectedAuthProfileId && <div className="auth-actions">
              <button className="btn btn-light btn-small" disabled={!!busy || !!authSession && ['starting', 'waiting_for_user'].includes(authSession.status)} onClick={() => startAuthLogin(selectedAuthProfileId)}>Open sign-in browser</button>
              <button className="btn btn-light btn-small" disabled={!!busy} onClick={() => checkAuthProfile(selectedAuthProfileId)}>Verify saved session</button>
              <button className="btn btn-quiet btn-small" disabled={!!busy} onClick={() => deleteAuthProfile(selectedAuthProfileId)}>Revoke profile</button>
            </div>}
            {authSession && authSession.applicationId === selectedApp.id && <div className="form-note">
              Sign-in status: <b>{authSession.status}</b>{authSession.error ? ` — ${authSession.error}` : ''}
              {['starting', 'waiting_for_user'].includes(authSession.status) && <div className="auth-actions">
                {authSession.status === 'waiting_for_user' && <button className="btn btn-primary btn-small" disabled={!!busy} onClick={completeAuthLogin}>I have signed in — verify and save</button>}
                <button className="btn btn-quiet btn-small" disabled={!!busy} onClick={cancelAuthLogin}>Cancel sign-in</button>
              </div>}
            </div>}
            <form className="auth-profile-form" onSubmit={createAuthProfile}>
              <strong>Record a separate QA identity</strong>
              <label>Role name<input value={profileForm.role} onChange={(event) => setProfileForm({ ...profileForm, role: event.target.value })} required maxLength={80}/></label>
              <label>Signed-in path<input value={profileForm.authenticatedPath} onChange={(event) => setProfileForm({ ...profileForm, authenticatedPath: event.target.value })} placeholder="/dashboard" required/></label>
              <label>Visible signed-in text<input value={profileForm.authenticatedText} onChange={(event) => setProfileForm({ ...profileForm, authenticatedText: event.target.value })} placeholder="A label visible after login" required maxLength={180}/></label>
              <div className="form-note">Complete the browser login, navigate to this path, and choose a stable text marker visible only after authentication. Passwords and MFA codes must not be entered here.</div>
              <button className="btn btn-light btn-small" disabled={!selectedApp || !!busy}>Create role profile</button>
            </form>
            <div className="action-row">
              <button className="btn btn-primary" disabled={!selectedApp || !!busy || !!selectedAuthProfileId && selectedApp.authProfiles?.find((profile) => profile.id === selectedAuthProfileId)?.status !== 'authenticated'} onClick={startDiscovery}>{busy === 'Exploring application' ? 'Starting discovery…' : 'Start browser discovery'}</button>
              {latestDiscovery?.status === 'completed' && <><button className="btn btn-light" disabled={!!busy} onClick={() => generateCases('auto')}>Generate test cases with AI →</button><button className="btn btn-light" disabled={!!busy} onClick={() => generateCases('rules')}>Generate baseline tests</button></>}
            </div>
          </div>}
          {latestDiscovery && <div className="discovery-box">
            <div className="discovery-summary"><b>Discovery {latestDiscovery.status}</b><span>{latestDiscovery.provider}</span></div>
            {latestDiscovery.coverage && <p className="muted">
              Captured {latestDiscovery.coverage.pagesCaptured ?? latestDiscovery.pages.length} of {latestDiscovery.coverage.pagesVisited ?? latestDiscovery.pages.length} visited page(s)
              {` · ${latestDiscovery.coverage.routesDiscovered ?? latestDiscovery.pages.length} route(s) discovered`}
              {latestDiscovery.coverage.routesBlocked ? ` · ${latestDiscovery.coverage.routesBlocked} off-origin route(s) blocked` : ''}
              {latestDiscovery.coverage.routesFailed ? ` · ${latestDiscovery.coverage.routesFailed} failed` : ''}
              {latestDiscovery.coverage.routesSkipped ? ` · ${latestDiscovery.coverage.routesSkipped} skipped` : ''}
              {latestDiscovery.coverage.navigationWarnings ? ` · ${latestDiscovery.coverage.navigationWarnings} navigation menu warning(s)` : ''}
              {latestDiscovery.coverage.pageLimit ? ` · page limit ${latestDiscovery.coverage.pageLimit}` : ''}
              {latestDiscovery.coverage.limitReached ? ' · coverage limit reached' : ''}
              {` · ${latestDiscovery.networkFailures?.length ?? 0} network failure(s) · ${latestDiscovery.consoleMessages?.length ?? 0} console error(s)`}
            </p>}
            {latestDiscovery.status === 'partial' && <p className="review-warning">Coverage is partial. Review skipped or failed routes before continuing.</p>}
            {latestDiscovery.error && <p className="muted">{latestDiscovery.error}</p>}
            {!!latestDiscovery.warnings?.length && <ul className="review-warning">{latestDiscovery.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
            {!!latestDiscovery.routeCoverage?.length && <ul className="route-coverage">{latestDiscovery.routeCoverage.map((route) =>
              <li key={`${route.path}-${route.status}`}><span className={`case-status ${route.status}`}>{route.status.replaceAll('_', ' ')}</span> <span className="mono">{route.path}</span>{route.reason ? ` — ${route.reason}` : ''}</li>
            )}</ul>}
            <div className="discovered-pages">{latestDiscovery.pages.map((page) => <div key={page.url}><b>{page.title || page.path}</b><small>{page.path}</small>{page.screenshotPath && <a href={artifactUrl(page.screenshotPath)} target="_blank" rel="noreferrer">View discovery screenshot</a>}</div>)}</div>
          </div>}
        </div>
      </section>}

      {section === 'test-cases' && <section className="panel">
        <div className="panel-heading">
          <div><h3>Generated test specifications</h3><p>Review every precondition, action, oracle and source before approval.</p></div>
          <div className="heading-actions">
            <select className="compact-select" value={selectedAppId} onChange={(e) => setSelectedAppId(e.target.value)}>
              {applications.map((app) => <option key={app.id} value={app.id}>{app.name}</option>)}
            </select>
            {selectedCases.length > 0 && <button className="btn btn-light btn-small" disabled={!selectedApp || !!busy} onClick={() => executeCases(selectedCases)}>Run selected ({selectedCases.length})</button>}
            <button className="btn btn-primary btn-small" disabled={!selectedApp || !approvedCases.length || !!busy} onClick={() => executeCases(approvedCases.map((x) => x.id))}>Run approved tests ({approvedCases.length})</button>
          </div>
        </div>
        <div className="case-list">
          {visibleCases.length === 0 && <EmptyState title="No test cases generated" body="Select an application, run browser discovery, then generate test specifications."/>}
          {visibleCases.map((testCase) => <article className="case-card" key={testCase.id}>
            <div className="case-top">
              <div className="case-check-wrap">
                {testCase.status === 'approved' && <input type="checkbox" checked={selectedCases.includes(testCase.id)} onChange={() => toggleCase(testCase.id)}/>}
                <div><h4>{testCase.specification.title}</h4><p>{testCase.specification.description}</p></div>
              </div>
              <span className={`case-status ${testCase.status}`}>{testCase.status}</span>
            </div>
            <div className="case-meta">
              <span>Role: {testCase.specification.role}</span><span>{testCase.specification.priority} priority</span>
              <span>{testCase.specification.risk}</span><span>{testCase.specification.steps.length} steps</span>
              <span>Generated by {testCase.generatedBy}</span>
            </div>
            <div className="case-details">
              <b>Preconditions</b><ul>{testCase.specification.preconditions.map((item, index) => <li key={index}>{item}</li>)}</ul>
              <b>Execution steps</b><ol>{testCase.specification.steps.map((step, index) => <li key={index}><span className="mono">{step.type.replaceAll('_', ' ')}</span> — {describeStep(step)}</li>)}</ol>
              <b>Expected outcomes / verification oracles</b><ul>{testCase.specification.expectedOutcomes.map((outcome, index) => <li key={index}>{outcome}</li>)}</ul>
              <b>Observed source evidence</b>
              {testCase.sourceEvidence.length
                ? <ul>{testCase.sourceEvidence.map((evidence) => <li key={`${evidence.path}-${evidence.url}`}>
                    {evidence.title || evidence.path} <span className="mono">{evidence.path}</span>
                    {evidence.screenshotPath && <> · <a href={artifactUrl(evidence.screenshotPath)} target="_blank" rel="noreferrer">Discovery screenshot</a></>}
                  </li>)}</ul>
                : <p className="muted">No matching discovered page was attached to this specification.</p>}
              <small className="muted">Discovery {testCase.discoveryId.slice(0, 8)} · Profile {testCase.authProfileId?.slice(0, 8) || 'public'}</small>
              {(testCase.reviewNotes?.length ?? 0) > 0 && <div className="review-warning">{testCase.reviewNotes?.join(' ')}</div>}
            </div>
            {testCase.status === 'draft' && <div className="case-actions">
              <button className="btn btn-primary btn-small" onClick={() => decideCase(testCase.id, 'approve')} disabled={!!busy}>Approve test</button>
              <button className="btn btn-quiet btn-small" onClick={() => decideCase(testCase.id, 'reject')} disabled={!!busy}>Reject</button>
            </div>}
          </article>)}
        </div>
      </section>}

      {section === 'runs' && <section className="panel"><div className="panel-heading"><div><h3>Test execution history</h3><p>Evidence and diagnostic artifacts are generated per run.</p></div><span className="count-badge">{runs.length}</span></div><RunTable runs={runs} detailed/></section>}

      {section === 'settings' && <section className="content-grid">
        <div className="panel">
          <div className="panel-heading"><div><h3>AI and browser connections</h3><p>Credentials are read from the local server environment.</p></div></div>
          <Readiness label="Python API" value={status?.backend === 'python' ? 'FastAPI orchestration backend' : 'Checking backend'} state={status?.backend === 'python' ? 'ready' : 'warning'}/>
          <Readiness label="Gemini API" value={status?.geminiConfigured ? `Key configured · ${status.geminiModel}` : 'Not configured'} state={status?.geminiConfigured ? 'ready' : 'warning'}/>
          <Readiness label="Browser discovery" value="Python Playwright · Chromium" state="ready"/>
          <div className="safe-note"><b>Credential handling</b><span>Never paste passwords or API keys into the dashboard. Configure GEMINI_API_KEY in the local .env file. Interactive browser sessions are encrypted with Windows DPAPI; keep the local data directory out of source control.</span></div>
        </div>
        <div className="panel">
          <div className="panel-heading"><div><h3>Safety policy</h3><p>Controls that protect the target application.</p></div></div>
          <Readiness label="Production target registration" value={status?.productionTargetsEnabled ? 'Enabled by operator' : 'Blocked'} state={status?.productionTargetsEnabled ? 'warning' : 'locked'}/>
          <Readiness label="Mutating actions" value={status?.mutationTestingEnabled ? 'Enabled by operator' : 'Blocked'} state={status?.mutationTestingEnabled ? 'warning' : 'locked'}/>
          <ul className="policy-list">
            <li>Only approved test cases may execute.</li><li>AI-generated arbitrary JavaScript is never executed.</li>
            <li>All browser requests stay within configured origins; remote origins are IP-checked and pinned.</li>
            <li>Only read-only assertions and validated search/filter interactions are allowlisted.</li>
            <li>Identity-provider origins are allowed only during interactive sign-in.</li>
          </ul>
        </div>
      </section>}
      <footer className="page-footer">Autonomous QA Studio · Local-first agent prototype · Evidence-driven testing</footer>
    </main>
  </div>;
}

function Metric({ label, value, hint, icon }: { label: string; value: number; hint: string; icon: string }) {
  return <div className="metric-card"><div className="metric-top"><span>{label}</span><i>{icon}</i></div><strong>{value}</strong><small>{hint}</small></div>;
}

function describeStep(step: TestCase['specification']['steps'][number]): string {
  const locator = step.locator ? `${step.locator.kind} "${step.locator.value}"` : '';
  if (step.type === 'navigate') return `open ${step.path || '/'}`;
  if (step.type === 'assert_title') return `verify page title contains "${step.contains || ''}"`;
  if (step.type === 'assert_url') return `verify URL contains "${step.contains || ''}"`;
  if (step.type === 'assert_text') return `verify "${step.text || ''}" is visible`;
  if (step.type === 'assert_visible') return `verify ${locator} is visible`;
  if (step.type === 'assert_count') return `verify matching ${locator} count`;
  if (step.type === 'click') return `${step.intent || 'safe'} click on ${locator}`;
  if (step.type === 'fill') return `enter "${step.value || ''}" in ${locator}`;
  if (step.type === 'select_option') return `select "${step.value || ''}" in ${locator}`;
  return 'review this unsupported step';
}
function Readiness({ label, value, state }: { label: string; value: string; state: string }) {
  return <div className="readiness-row"><div><b>{label}</b><span>{value}</span></div><i className={`readiness-state ${state}`}>{state === 'ready' ? 'Ready' : state === 'warning' ? 'Action needed' : 'Locked'}</i></div>;
}
function EmptyState({ title, body }: { title: string; body: string }) {
  return <div className="empty-state"><div className="empty-icon">⌕</div><b>{title}</b><span>{body}</span></div>;
}
function artifactUrl(path: string) {
  const normalized = path.replace(/\\/g, '/').replace(/^\/?artifacts\//, '').replace(/^\/+/, '');
  const parts = normalized.split('/');
  if (!normalized || parts.some((part) => !part || part === '.' || part === '..')) return '#';
  return `/artifacts/${parts.map((part) => encodeURIComponent(part)).join('/')}`;
}
function RunTable({ runs, detailed = false, onOpen }: { runs: Run[]; detailed?: boolean; onOpen?: () => void }) {
  if (!runs.length) return <EmptyState title="No execution runs yet" body="Approve a test case and execute it to see evidence-backed results here."/>;
  return <div className="table-wrap"><table className="data-table">
    <thead><tr><th>Run</th><th>Status</th>{detailed && <th>Test results</th>}<th>Started</th><th>Duration / summary</th></tr></thead>
    <tbody>{runs.map((run) => <tr key={run.id} onClick={onOpen}>
      <td><b className="mono">{run.id.slice(0, 8)}</b><small>{run.applicationId.slice(0, 8)}</small></td>
      <td><span className={`run-status ${run.status}`}>{run.status}</span></td>
      {detailed && <td>{run.results?.map((result) => <div className="run-result-line" key={result.testCaseId}>
        <span className={`result-dot ${result.status.toLowerCase()}`}/>{result.title}
        <small>{result.role || 'Public'} · {result.authProfileId?.slice(0, 8) || 'anonymous'}</small>
        <em>{result.status}</em>
        {result.screenshotPath && <a href={artifactUrl(result.screenshotPath)} target="_blank" rel="noreferrer">Screenshot</a>}
        {result.tracePath && <a href={artifactUrl(result.tracePath)} target="_blank" rel="noreferrer">Trace</a>}
      </div>)}</td>}
      <td>{new Date(run.startedAt).toLocaleString()}</td>
      <td>{run.summary ? `${run.summary.passed}/${run.summary.total} passed · ${run.summary.failed} failed` : run.error || 'In progress'}
        {run.reportPath && <div><a href={artifactUrl(run.reportPath.replace(/report\.json$/, 'report.html'))} target="_blank" rel="noreferrer">HTML report</a></div>}
      </td>
    </tr>)}</tbody>
  </table></div>;
}
