import { useState, useEffect, useCallback, useRef } from 'react';
import './App.css';
import TrafficSimulation from './components/TrafficSimulation';
import ControlPanel from './components/ControlPanel';
import HighwayDashboard from './components/HighwayDashboard';
import { LineChart, BarChart, ProgressRing } from './components/Charts';

const API_URL = 'http://localhost:8000';
const POLL_INTERVAL = 100;

export default function App() {
  const [simulationState, setSimulationState] = useState(null);
  const [isConnected, setIsConnected] = useState(false);
  const [selectedTab, setCurrentTab] = useState('traffic');
  const [controlError, setControlError] = useState('');
  const [history, setHistory] = useState([]);
  
  const lastSampleRef = useRef(null);
  const lastSnapshotRef = useRef(null);
  const requestIdRef = useRef(0);
  const consoleEndRef = useRef(null);

  const fetchState = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    try {
      const res = await fetch(`${API_URL}/dashboard/state`);
      if (!res.ok) throw new Error('API error');
      const data = await res.json();
      if (requestId !== requestIdRef.current) return;
      const previous = lastSnapshotRef.current;
      lastSnapshotRef.current = data;
      setSimulationState(data);
      setIsConnected(true);

      if (previous && (previous.scenario !== data.scenario || previous.run_id !== data.run_id || previous.sim_time > data.sim_time)) {
        lastSampleRef.current = null;
        setHistory([]);
      }
      if (data.scenario === 'highway') return;
      const sample = lastSampleRef.current;
      const elapsed = sample ? data.sim_time - sample.sim_time : 0;
      if (sample && data.timestamp - sample.timestamp < 1) return;
      if (sample && elapsed <= 0) return;

      lastSampleRef.current = data;
      const completed = data.intersection?.total_crossings ?? data.safety.total_safe_crossings;
      const previousCompleted = sample?.intersection?.total_crossings ?? sample?.safety.total_safe_crossings ?? completed;
      const newItem = {
        throughput: elapsed ? Math.max(0, completed - previousCompleted) / elapsed : 0,
        negotiations: elapsed ? (data.v2v.completed_negotiations - sample.v2v.completed_negotiations) / elapsed : 0,
        messagesPerSecond: data.v2v.messages_per_second,
        safetyAccuracy: data.safety.safety_accuracy_pct,
        negotiating: data.agent_states.negotiating,
        yielding: data.agent_states.yielding,
      };
      setHistory(items => [...items.slice(-39), newItem]);
    } catch {
      if (requestId === requestIdRef.current) setIsConnected(false);
    }
  }, []);

  // Schedule the next poll after the current request finishes.
  useEffect(() => {
    let stopped = false;
    let timer;
    async function poll() {
      await fetchState();
      if (!stopped) timer = setTimeout(poll, isConnected ? POLL_INTERVAL : 1000);
    }
    timer = setTimeout(poll, 0);
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [isConnected, fetchState]);

  const control = simulationState?.control || null;
  const isHighway = simulationState?.scenario === 'highway';
  const controlMode = control?.control_mode || 'assisted';
  const currentTab = controlMode === 'pure_v2v' || ['traffic', 'safety'].includes(selectedTab)
    ? selectedTab : 'traffic';

  // Console automatic scrolling when on live feed tab
  useEffect(() => {
    if (currentTab === 'live_feed' && consoleEndRef.current) {
      consoleEndRef.current.scrollIntoView({ behavior: 'smooth' });
    }
  }, [currentTab, simulationState?.v2v_log]);

  // Unified callback to execute control actions and immediately pull state
  const handleControlAction = useCallback(async (actionPath, method = 'POST', body = null) => {
    setControlError('');
    try {
      const options = { method };
      if (body) {
        options.headers = { 'Content-Type': 'application/json' };
        options.body = JSON.stringify(body);
      }
      const response = await fetch(`${API_URL}${actionPath}`, options);
      if (!response.ok) {
        const error = await response.json();
        throw new Error(typeof error.detail === 'string' ? error.detail : 'Invalid simulation request.');
      }
      await fetchState();
    } catch (error) {
      setControlError(error.message);
    }
  }, [fetchState]);

  // Helper to parse console log text and return color-coded CSS class
  const getConsoleLogClass = (text) => {
    const lower = text.toLowerCase();
    if (lower.includes('yielding') || lower.includes('yield')) return 'console-text yield';
    if (lower.includes('intent')) return 'console-text intent';
    if (lower.includes('priority')) return 'console-text priority';
    if (lower.includes('proceeding') || lower.includes('proceed')) return 'console-text proceed';
    return 'console-text';
  };

  // ─── Extract Simulation Data ───────────────────────────────────────────────
  const vehicles = simulationState?.vehicles || [];
  const safety = simulationState?.safety || { total_collisions: 0, total_safe_crossings: 0, total_failed_crossings: 0, safety_accuracy_pct: null };
  const v2v = simulationState?.v2v || {};
  const activeNegotiations = simulationState?.active_negotiations || [];
  const v2vLog = simulationState?.v2v_log || [];

  // Density count metrics
  const totalVehicles = vehicles.length;
  const waitingCount = vehicles.filter(v => ['waiting', 'yielding'].includes(v.agent_state) && v.speed < 0.3).length;
  const crossingCount = vehicles.filter(v => v.agent_state === 'crossing').length;
  const movingCount = vehicles.filter(v => v.speed >= 0.3).length;
  const negotiationSuccess = v2v.completed_negotiations
    ? 100 * v2v.successful_negotiations / v2v.completed_negotiations : null;
  
  const totalWaitTime = vehicles.reduce((sum, v) => sum + (v.waiting_time || 0), 0);
  const avgWaitTime = totalVehicles > 0 ? (totalWaitTime / totalVehicles).toFixed(1) : "0.0";

  return (
    <div className="app-container">
      {/* ─── Top Application Header ─── */}
      <header className="app-header">
        <div className="app-title-group">
          <h1 className="app-title">Multi-Agent Traffic Coordinator</h1>

        </div>
        <div className="app-meta-group">
          <label className="scenario-picker">
            <span>Scenario</span>
            <select value={isHighway ? 'highway' : 'intersection'}
              onChange={event => handleControlAction('/control/scenario', 'POST', { scenario: event.target.value })}>
              <option value="intersection">Smart Intersection</option>
              <option value="highway">Highway</option>
            </select>
          </label>
          {!isHighway && (
            <span className={`app-mode-badge ${controlMode === 'pure_v2v' ? 'app-mode-badge--v2v' : ''}`}>
              {controlMode === 'pure_v2v' ? 'Pure V2V Experimental Mode' : 'Reservation Assisted Mode'}
            </span>
          )}
          <div className="app-status">
            <span className={`status-dot ${isConnected ? 'connected' : 'disconnected'}`} />
            <span>{isConnected ? 'Sim Connected' : 'Sim Offline'}</span>
          </div>
        </div>
      </header>

      {/* ─── Main Content Workspace ─── */}
      {isHighway ? (
        <HighwayDashboard state={simulationState} onAction={handleControlAction}
          error={controlError} apiUrl={API_URL} />
      ) : (
      <main className="app-main">
        {/* Center Row: Canvas (Left) & Input Controls (Right) */}
        <div className="app-center">
          <div className="canvas-card">
            <TrafficSimulation 
              key={simulationState?.run_id}
              backendVehicles={vehicles}
              intersectionState={simulationState?.intersection || null}
              isConnected={isConnected}
              conflictEdges={simulationState?.conflict_edges || []}
            />
          </div>
          <div className="controls-card">
            <ControlPanel 
              simulationState={simulationState}
              isConnected={isConnected}
              onControlAction={handleControlAction}
              controlError={controlError}
            />
          </div>
        </div>

        {/* Bottom Row: Tab-based Analytics Workspace */}
        <div className="app-bottom">
          <nav className="tabs-header">
            <button 
              className={`tab-btn ${currentTab === 'traffic' ? 'tab-btn--active' : ''}`}
              onClick={() => setCurrentTab('traffic')}
            >
              📊 Traffic flow
            </button>
            <button 
              className={`tab-btn ${currentTab === 'safety' ? 'tab-btn--active' : ''}`}
              onClick={() => setCurrentTab('safety')}
            >
              🛡 Safety Analysis
            </button>
            {controlMode === 'pure_v2v' && (
              <>
                <button 
                  className={`tab-btn ${currentTab === 'v2v' ? 'tab-btn--active' : ''}`}
                  onClick={() => setCurrentTab('v2v')}
                >
                  ⚡ V2V Comms
                </button>
                <button 
                  className={`tab-btn ${currentTab === 'intent' ? 'tab-btn--active' : ''}`}
                  onClick={() => setCurrentTab('intent')}
                >
                  🎯 Intent States
                </button>
                <button 
                  className={`tab-btn ${currentTab === 'negotiation' ? 'tab-btn--active' : ''}`}
                  onClick={() => setCurrentTab('negotiation')}
                >
                  🤝 Cooperation
                </button>
                <button 
                  className={`tab-btn ${currentTab === 'live_feed' ? 'tab-btn--active' : ''}`}
                  onClick={() => setCurrentTab('live_feed')}
                >
                  📟 Live Feed
                </button>
              </>
            )}
          </nav>

          <div className="tab-content">
            {/* 1. TRAFFIC TAB */}
            {currentTab === 'traffic' && (
              <div className="tab-pane">
                <div className="metrics-row">
                  <div className="metric-card">
                    <span className="metric-card-label">Active Vehicles</span>
                    <span className="metric-card-value">{totalVehicles}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Moving</span>
                    <span className="metric-card-value">{movingCount}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Waiting</span>
                    <span className="metric-card-value">{waitingCount}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Crossing</span>
                    <span className="metric-card-value">{crossingCount}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Total Spawned</span>
                    <span className="metric-card-value">{control?.total_spawned ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Avg Wait Time</span>
                    <span className="metric-card-value">
                      {avgWaitTime}<span className="metric-card-unit">s</span>
                    </span>
                  </div>
                </div>
                <div className="charts-grid">
                  <div className="chart-card">
                    <span className="chart-card-title">Throughput (Vehicles per Simulated Second)</span>
                    <LineChart data={history.map(h => h.throughput)} stroke="#2563eb" fill="rgba(37, 99, 235, 0.06)" />
                  </div>
                  <div className="chart-card">
                    <span className="chart-card-title">Vehicle Agent State Distribution</span>
                    <BarChart 
                      data={[
                        { label: 'Approach', value: vehicles.filter(v => v.agent_state === 'approaching').length },
                        { label: 'Waiting', value: vehicles.filter(v => v.agent_state === 'waiting').length },
                        { label: 'Crossing', value: vehicles.filter(v => v.agent_state === 'crossing').length },
                        { label: 'Negotiating', value: vehicles.filter(v => v.agent_state === 'negotiating').length },
                        { label: 'Yielding', value: simulationState?.agent_states.yielding ?? 0 },
                        { label: 'Exited', value: simulationState?.agent_states.exited ?? 0 },
                        { label: 'Collided', value: simulationState?.agent_states.collided ?? 0 }
                      ]} 
                      color="#2563eb" 
                    />
                  </div>
                </div>
              </div>
            )}

            {/* 2. SAFETY TAB */}
            {currentTab === 'safety' && (
              <div className="tab-pane">
                <div className="metrics-row">
                  <div className="metric-card">
                    <span className="metric-card-label">Collisions</span>
                    <span className="metric-card-value" style={{ color: safety.total_collisions > 0 ? '#ef4444' : '#10b981' }}>
                      {safety.total_collisions}
                    </span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Safe Crossings</span>
                    <span className="metric-card-value">{safety.total_safe_crossings}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Failed Crossings</span>
                    <span className="metric-card-value" style={{ color: safety.total_failed_crossings > 0 ? '#ef4444' : '#64748b' }}>
                      {safety.total_failed_crossings}
                    </span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Passing Accuracy</span>
                    <span className="metric-card-value">
                      {safety.safety_accuracy_pct == null ? '—' : `${safety.safety_accuracy_pct}%`}
                    </span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Deadlocks Recovered</span>
                    <span className="metric-card-value">{safety.deadlock_recoveries ?? 0}</span>
                  </div>
                </div>
                <div className="charts-grid">
                  <div className="chart-card">
                    <span className="chart-card-title">Safety Passing Accuracy Trend (%)</span>
                    <LineChart data={history.map(h => h.safetyAccuracy).filter(value => value != null)} minVal={0} maxVal={100} stroke="#10b981" fill="rgba(16, 185, 129, 0.05)" />
                  </div>
                  <div className="chart-card">
                    <span className="chart-card-title">Vehicle Crossing Outcomes</span>
                    <BarChart 
                      data={[
                        { label: 'Safe', value: safety.total_safe_crossings, color: '#059669' },
                        { label: 'Failed', value: safety.total_failed_crossings, color: '#ef4444' }
                      ]} 
                      color="#ef4444" 
                    />
                  </div>
                </div>
              </div>
            )}

            {/* 3. V2V TAB (Only visible in V2V mode) */}
            {currentTab === 'v2v' && controlMode === 'pure_v2v' && (
              <div className="tab-pane">
                <div className="metrics-row">
                  <div className="metric-card">
                    <span className="metric-card-label">Messages Sent</span>
                    <span className="metric-card-value">{v2v.total_messages_sent ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Messages Received</span>
                    <span className="metric-card-value">{v2v.total_messages_received ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Messages / Sec</span>
                    <span className="metric-card-value">{v2v.messages_per_second?.toFixed(1) ?? "0.0"}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Avg Neighbors</span>
                    <span className="metric-card-value">{v2v.average_neighbors_per_vehicle ?? "0.0"}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Local Density</span>
                    <span className="metric-card-value">{v2v.average_local_density?.toFixed(3) ?? "0.000"}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Avg Closest Dist</span>
                    <span className="metric-card-value">
                      {v2v.average_closest_vehicle_distance && v2v.average_closest_vehicle_distance > 0 
                        ? `${v2v.average_closest_vehicle_distance.toFixed(1)}m` 
                        : "N/A"}
                    </span>
                  </div>
                </div>
                <div className="charts-grid">
                  <div className="chart-card">
                    <span className="chart-card-title">Messages Per Second Over Time</span>
                    <LineChart data={history.map(h => h.messagesPerSecond)} stroke="#3b82f6" fill="rgba(59, 130, 246, 0.05)" />
                  </div>
                  <div className="chart-card">
                    <span className="chart-card-title">Local Vehicle Neighbor Distribution</span>
                    <BarChart 
                      data={(() => {
                        const counts = [0, 0, 0, 0];
                        vehicles.forEach(v => {
                          const count = v.neighbor_count ?? 0;
                          if (count >= 3) counts[3]++;
                          else counts[count]++;
                        });
                        return [
                          { label: '0 Neighbors', value: counts[0] },
                          { label: '1 Neighbor', value: counts[1] },
                          { label: '2 Neighbors', value: counts[2] },
                          { label: '3+ Neighbors', value: counts[3] }
                        ];
                      })()}
                      color="#3b82f6"
                    />
                  </div>
                </div>
              </div>
            )}

            {/* 4. INTENT TAB (Only visible in V2V mode) */}
            {currentTab === 'intent' && controlMode === 'pure_v2v' && (
              <div className="tab-pane">
                <div className="metrics-row">
                  <div className="metric-card">
                    <span className="metric-card-label">Approaching Intent</span>
                    <span className="metric-card-value">{v2v.total_approaching_agents ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Waiting Intent</span>
                    <span className="metric-card-value">{v2v.total_waiting_agents ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Crossing Intent</span>
                    <span className="metric-card-value">{v2v.total_crossing_agents ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Negotiating Intent</span>
                    <span className="metric-card-value">{v2v.total_negotiating_agents ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Yielding Intent</span>
                    <span className="metric-card-value">{v2v.total_yielding_agents ?? 0}</span>
                  </div>
                </div>
                <div className="charts-grid">
                  <div className="chart-card">
                    <span className="chart-card-title">Intent State Distribution</span>
                    <BarChart 
                      data={[
                        { label: 'Approach', value: v2v.total_approaching_agents ?? 0 },
                        { label: 'Waiting', value: v2v.total_waiting_agents ?? 0 },
                        { label: 'Crossing', value: v2v.total_crossing_agents ?? 0 },
                        { label: 'Negotiating', value: v2v.total_negotiating_agents ?? 0 },
                        { label: 'Yielding', value: v2v.total_yielding_agents ?? 0 }
                      ]} 
                      color="#eab308" 
                    />
                  </div>
                  <div className="chart-card">
                    <span className="chart-card-title">Cooperative Coordination Level Trend (Active Negot + Yield)</span>
                    <LineChart data={history.map(h => h.negotiating + h.yielding)} stroke="#eab308" fill="rgba(234, 179, 8, 0.05)" />
                  </div>
                </div>
              </div>
            )}

            {/* 5. NEGOTIATION TAB (Only visible in V2V mode) */}
            {currentTab === 'negotiation' && controlMode === 'pure_v2v' && (
              <div className="tab-pane">
                <div className="metrics-row">
                  <div className="metric-card">
                    <span className="metric-card-label">Negotiations Initiated</span>
                    <span className="metric-card-value">{v2v.negotiations_initiated ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Successful Negotiations</span>
                    <span className="metric-card-value">{v2v.successful_negotiations ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Yield Decisions</span>
                    <span className="metric-card-value">{v2v.yield_decisions ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Active Negotiations</span>
                    <span className="metric-card-value">{v2v.active_negotiations ?? 0}</span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Avg Negotiation Dur</span>
                    <span className="metric-card-value">
                      {v2v.average_negotiation_duration?.toFixed(2) ?? "0.00"}<span className="metric-card-unit">s</span>
                    </span>
                  </div>
                  <div className="metric-card">
                    <span className="metric-card-label">Avg Yield Dur</span>
                    <span className="metric-card-value">
                      {v2v.average_yield_duration?.toFixed(2) ?? "0.00"}<span className="metric-card-unit">s</span>
                    </span>
                  </div>
                </div>
                <div className="charts-grid">
                  <div className="chart-card">
                    <span className="chart-card-title">Completed Negotiations per Simulated Second</span>
                    <LineChart data={history.map(h => h.negotiations)} stroke="#8b5cf6" fill="rgba(139, 92, 246, 0.05)" />
                  </div>
                  <div className="chart-card">
                    <span className="chart-card-title">Negotiation Success Rate</span>
                    <div className="negotiation-ring-layout">
                      {negotiationSuccess == null ? <p>No completed negotiations yet.</p> : <ProgressRing
                        percentage={negotiationSuccess}
                        color="#8b5cf6"
                        size={120}
                        label="Successful / Completed"
                      />}
                    </div>
                  </div>
                </div>
              </div>
            )}

            {/* 6. LIVE FEED TAB (Only visible in V2V mode) */}
            {currentTab === 'live_feed' && controlMode === 'pure_v2v' && (
              <div className="live-feed-split">
                {/* Left Panel: V2V Message Console */}
                <div className="console-panel">
                  <span className="panel-header-title console-header-title">📟 V2V Message Console Feed</span>
                  <div className="console-box">
                    {v2vLog.length === 0 ? (
                      <div className="active-neg-empty">No communications logged yet...</div>
                    ) : (
                      v2vLog.map((log, idx) => (
                        <div key={idx} className="console-row">
                          <span className="console-time">[{log.timestamp.toFixed(2)}s sim]</span>
                          <span className={getConsoleLogClass(log.text)}>{log.text}</span>
                        </div>
                      ))
                    )}
                    <div ref={consoleEndRef} />
                  </div>
                </div>

                {/* Right Panel: Active Negotiation Monitor */}
                <div className="active-neg-panel">
                  <span className="panel-header-title">🤝 Active Negotiation Monitor</span>
                  <div className="active-neg-box">
                    {activeNegotiations.length === 0 ? (
                      <div className="active-neg-empty">No active negotiations in progress</div>
                    ) : (
                      activeNegotiations.map((neg, idx) => (
                        <div key={idx} className="neg-card">
                          <div className="neg-card-top">
                            <div className="neg-ids">
                              <span className="neg-vehicle-tag">Vehicle {neg.vehicle_a}</span>
                              <span style={{ color: '#94a3b8', fontSize: '0.75rem' }}>vs</span>
                              <span className="neg-vehicle-tag">Vehicle {neg.vehicle_b}</span>
                            </div>
                            <span className="neg-age">{neg.age.toFixed(1)}s active</span>
                          </div>
                          <div className="neg-card-row">
                            <span className="neg-label">Priority Scores:</span>
                            <span className="neg-val">{neg.priority_a.toFixed(2)} / {neg.priority_b.toFixed(2)}</span>
                          </div>
                          <div className="neg-card-row">
                            <span className="neg-label">Priority Winner:</span>
                            <span className="neg-val winner">Vehicle {neg.winner}</span>
                          </div>
                          <div className="neg-card-row">
                            <span className="neg-label">Yielding Agent:</span>
                            <span className="neg-val yielder">Vehicle {neg.yielding}</span>
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
      </main>
      )}
    </div>
  );
}
