import { useState, useEffect, useCallback, useRef } from 'react';
import './App.css';
import IntersectionDashboard from './components/IntersectionDashboard';
import HighwayDashboard from './components/HighwayDashboard';
import { sampleThroughput } from './components/throughput';

const API_URL = 'http://localhost:8000';
const POLL_INTERVAL = 100;

export default function App() {
  const [state, setState] = useState(null);
  const [isConnected, setIsConnected] = useState(false);
  const [error, setError] = useState('');
  const [throughput, setThroughput] = useState({});
  const requestIdRef = useRef(0);

  const fetchState = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    try {
      const response = await fetch(`${API_URL}/dashboard/state`);
      if (!response.ok) throw new Error('Could not read the simulator state.');
      const snapshot = await response.json();
      if (requestId !== requestIdRef.current) return;
      setState(snapshot);
      setIsConnected(true);
      const completed = snapshot.scenario === 'highway' ? snapshot.metrics.exited : snapshot.intersection.total_crossings;
      setThroughput(previous => ({
        ...previous, [snapshot.scenario]: sampleThroughput(previous[snapshot.scenario], snapshot, completed),
      }));
    } catch {
      if (requestId === requestIdRef.current) setIsConnected(false);
    }
  }, []);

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

  const onAction = useCallback(async (path, method = 'POST', body = null) => {
    setError('');
    try {
      const options = body == null ? { method } : {
        method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      };
      const response = await fetch(`${API_URL}${path}`, options);
      if (!response.ok) {
        const data = await response.json();
        throw new Error(typeof data.detail === 'string' ? data.detail : 'Invalid simulation request.');
      }
      await fetchState();
      return response;
    } catch (problem) {
      setError(problem.message);
    }
  }, [fetchState]);

  const scenario = state?.scenario ?? 'intersection';
  const windows = throughput[scenario]?.windows ?? [];
  return (
    <div className="app-container">
      <header className="app-header">
        <h1 className="app-title"><img src="/favicon.svg" width="28" height="28" alt="" />Multi-Agent V2V communication traffic negotiation system</h1>
        <nav className="scenario-picker" aria-label="Scenario">
          {Object.entries({ intersection: 'Smart Intersection', highway: 'Highway' }).map(([id, name]) => (
            <button key={id} type="button" disabled={!isConnected} aria-pressed={scenario === id}
              onClick={() => scenario !== id && onAction('/control/scenario', 'POST', { scenario: id })}>
              {name}
            </button>
          ))}
        </nav>
        <div className="app-status" role="status">
          <span className={`status-dot ${isConnected ? 'connected' : 'disconnected'}`} />
          <span>{isConnected ? 'Connected' : 'Offline'}</span>
        </div>
      </header>

      {!isConnected || !state ? (
        <main className="highway-workspace">
          <section className="highway-card sim-activity">
            <h2>Simulator offline</h2>
            <p>The dashboard will reconnect when the backend is available.</p>
          </section>
        </main>
      ) : scenario === 'highway' ? (
        <HighwayDashboard state={state} windows={windows} onAction={onAction} error={error} />
      ) : (
        <IntersectionDashboard key={state.run_id} state={state} windows={windows} onAction={onAction} error={error} />
      )}
    </div>
  );
}
