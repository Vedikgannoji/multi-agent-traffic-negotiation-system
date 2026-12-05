import { useState } from 'react';
import './HighwayDashboard.css';

const laneY = { left: 49, right: 88, ramp: 146 };
const laneName = { right: 'Right lane', left: 'Left lane', ramp: 'Ramp' };
const fmt = (value, suffix = '') => value == null ? '—' : `${value}${suffix}`;

function RoadMap({ geometry, vehicles, requests }) {
  const { length, ramp_start: rampStart, merge_start: mergeStart, ramp_end: rampEnd } = geometry;
  const x = position => 24 + position;
  function lanePosition(lane, position) {
    if (lane !== 'ramp') return laneY[lane];
    const approach = Math.max(0, Math.min(1, (position - rampStart) / (mergeStart - rampStart)));
    return 172 + (laneY.ramp - 172) * approach;
  }
  const positions = new Map(vehicles.map(vehicle => {
    const from = lanePosition(vehicle.lane, vehicle.position);
    const to = vehicle.target ? lanePosition(vehicle.target, vehicle.position) : from;
    return [vehicle.id, { x: x(vehicle.position), y: from + (to - from) * vehicle.progress }];
  }));
  const ramp = `M ${x(rampStart)} 172 L ${x(mergeStart)} ${laneY.ramp} H ${x(rampEnd)} Q ${x(rampEnd + 24)} ${laneY.ramp} ${x(rampEnd + 40)} ${laneY.right}`;

  return (
    <svg className="highway-map" viewBox={`0 0 ${length + 58} 218`} role="img" aria-label="Live highway traffic, ramp and merge zone">
      <rect width={length + 58} height="218" rx="12" fill="#f1f5f9" />
      <path d={ramp} fill="none" stroke="#334155" strokeWidth="30" strokeLinejoin="round" />
      <rect x={x(0)} y="27" width={length + 7} height="83" rx="9" fill="#334155" />
      <path d={`M ${x(0) + 8} 68.5 H ${x(length)}`} stroke="#94a3b8" strokeDasharray="13 9" />
      <path d={`M ${x(mergeStart)} 104 H ${x(rampEnd + 37)}`} stroke="#fbbf24" strokeWidth="2" strokeDasharray="7 5" />
      <rect x={x(mergeStart)} y="74" width={rampEnd - mergeStart} height="26" fill="#fbbf24" opacity=".14" rx="3" />
      <path d={`M ${x(rampEnd)} 132 V 159`} stroke="#fbbf24" strokeWidth="2.5" strokeDasharray="4 3" />
      <g fill="#dbeafe" fontSize="9" fontWeight="700" letterSpacing="1.2">
        <text x={x(7)} y="37">LEFT LANE</text>
        <text x={x(7)} y="104">RIGHT LANE</text>
        <text x={x(length - 92)} y="37">DIRECTION →</text>
      </g>
      <g fill="#475569" fontSize="10" fontWeight="650">
        <text x={x(rampStart - 4)} y="205">ON-RAMP</text>
        <text x={x(mergeStart + 4)} y="120">MERGE ZONE</text>
        <text x={x(rampEnd - 24)} y="181">WAIT LINE</text>
      </g>
      {requests.map(request => {
        const point = positions.get(request.id);
        if (!point) return null;
        const color = request.state === 'requested' ? '#fbbf24' : '#34d399';
        return (
          <g key={request.id} stroke={color} fill="none">
            {request.state !== 'changing' && <line x1={point.x} y1={point.y}
              x2={point.x} y2={laneY[request.target]} strokeWidth="1.6" strokeDasharray="4 3" />}
            {request.state === 'granted' && [request.front, request.rear].filter(id => positions.has(id)).map(id => {
              const peer = positions.get(id);
              return <line key={id} x1={point.x} y1={laneY[request.target]}
                x2={peer.x} y2={peer.y} strokeDasharray="3 3" />;
            })}
          </g>
        );
      })}
      {vehicles.map(vehicle => {
        const point = positions.get(vehicle.id);
        const request = requests.find(item => item.id === vehicle.id);
        const color = vehicle.target ? '#34d399' : vehicle.origin === 'ramp' ? '#fbbf24' : '#60a5fa';
        return (
          <g key={vehicle.id} transform={`translate(${point.x} ${point.y})`}>
            <title>{`V${vehicle.id} • ${laneName[vehicle.lane]} • ${vehicle.speed} m/s • ${vehicle.decision}`}</title>
            {request && <rect x="-3.5" y="-4" width="7" height="8" rx="1.5" fill="none" stroke={color} />}
            <rect x={-geometry.vehicle_length / 2} y="-1.2" width={geometry.vehicle_length}
              height="2.4" rx=".5" fill={color} stroke="#fff" strokeWidth=".45" />
          </g>
        );
      })}
    </svg>
  );
}

const metricRows = [
  ['Merge success', 'merge_success_pct', '%'],
  ['Average merge delay', 'avg_merge_delay', ' s'],
  ['Throughput', 'throughput_per_min', ' veh/min'],
  ['Hard-braking events', 'hard_brakes'],
  ['Collisions', 'collisions'],
  ['Overtakes', 'overtakes'],
];

export default function HighwayDashboard({ state, onAction, error, apiUrl }) {
  const { control, geometry, metrics, vehicles, requests, events } = state;
  const [settings, setSettings] = useState(() => ({
    seed: control.seed, density: control.density, v2v_enabled: control.v2v_enabled,
  }));
  const [comparison, setComparison] = useState(null);
  const [compareError, setCompareError] = useState('');
  const [comparing, setComparing] = useState(false);
  const [spawnLane, setSpawnLane] = useState('ramp');

  function config() {
    return { ...settings, seed: Number(settings.seed) };
  }

  async function compare() {
    setComparing(true);
    setCompareError('');
    try {
      const response = await fetch(`${apiUrl}/highway/compare`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(config()),
      });
      if (!response.ok) throw new Error('Enter a valid scenario seed and try again.');
      setComparison(await response.json());
    } catch (err) {
      setCompareError(err.message);
    } finally {
      setComparing(false);
    }
  }

  return (
    <main className="highway-workspace">
      <section className="highway-card highway-scene" aria-labelledby="highway-title">
        <div className="highway-card-header">
          <div>
            <h2 id="highway-title">Highway Coordination</h2>
            <p>{control.density} traffic · seed {control.seed} · {state.sim_time.toFixed(1)} sim s</p>
          </div>
          <span className="highway-mode">{control.v2v_enabled ? 'V2V on' : 'V2V off'}</span>
        </div>
        <RoadMap geometry={geometry} vehicles={vehicles} requests={requests} />
        <div className="highway-legend">
          <span><i className="legend-mainline" /> Mainline</span>
          <span><i className="legend-ramp" /> Ramp vehicle / request</span>
          <span><i className="legend-grant" /> Granted gap / lane change</span>
        </div>
      </section>

      <aside className="highway-card highway-controls" aria-label="Highway controls">
        <h2>Simulation controls</h2>
        <div className="highway-inline">
          <button type="button" onClick={() => onAction('/highway/control', 'POST', { paused: !control.paused })}>
            {control.paused ? 'Resume' : 'Pause'}
          </button>
          <label>Speed
            <select value={control.speed} onChange={event => onAction('/highway/control', 'POST', { speed: Number(event.target.value) })}>
              {[0.25, 0.5, 1, 2, 4, 8, 16].map(speed => <option key={speed} value={speed}>{speed}×</option>)}
            </select>
          </label>
        </div>
        <form className="highway-form" onSubmit={event => {
          event.preventDefault();
          onAction('/highway/run', 'POST', config());
        }}>
          <div className="highway-inline">
            <label>Traffic
              <select value={settings.density} onChange={event => setSettings({ ...settings, density: event.target.value })}>
                <option value="light">Light</option><option value="steady">Steady</option><option value="dense">Dense</option>
              </select>
            </label>
            <label>Seed
              <input type="number" value={settings.seed} min="0" max="999999" step="1" required
                onChange={event => setSettings({ ...settings, seed: event.target.value })} />
            </label>
          </div>
          <label className="highway-checkbox">
            <input type="checkbox" checked={settings.v2v_enabled}
              onChange={event => setSettings({ ...settings, v2v_enabled: event.target.checked })} />
            Cooperative V2V
          </label>
          <button className="highway-primary" type="submit">Start new run</button>
        </form>
        <form className="highway-inline" onSubmit={event => {
          event.preventDefault();
          onAction('/highway/spawn', 'POST', { lane: spawnLane });
        }}>
          <label>Entry lane
            <select value={spawnLane} onChange={event => setSpawnLane(event.target.value)}>
              {Object.entries(laneName).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <button type="submit">Spawn vehicle</button>
        </form>
        {error && <p className="highway-error" role="alert">{error}</p>}
      </aside>

      <section className="highway-card highway-metrics" aria-label="Live highway metrics">
        {metricRows.map(([label, key, suffix]) => (
          <div key={key}><span>{label}</span><strong>{fmt(metrics[key], suffix)}</strong></div>
        ))}
      </section>

      <section className="highway-card highway-results" aria-label="V2V comparison">
        <div className="highway-card-header">
          <div>
            <h2>V2V comparison</h2>
            <p>Replay 120 simulated seconds in both modes using the selected traffic and seed.</p>
          </div>
          <button type="button" disabled={comparing || settings.seed === ''} onClick={compare}>
            {comparing ? 'Running…' : 'Run comparison'}
          </button>
        </div>
        {compareError && <p className="highway-error" role="alert">{compareError}</p>}
        {comparison && (
          <table className="highway-table">
            <caption>Seed {comparison.seed} · {comparison.density} traffic · {comparison.duration} sim s</caption>
            <thead><tr><th scope="col">Metric</th><th scope="col">V2V on</th><th scope="col">V2V off</th></tr></thead>
            <tbody>
              <tr><th scope="row">Ramp vehicles admitted</th><td>{comparison.v2v.ramp_arrivals}</td>
                <td>{comparison.baseline.ramp_arrivals}</td></tr>
              {metricRows.map(([label, key, suffix]) => (
              <tr key={key}><th scope="row">{label}</th><td>{fmt(comparison.v2v[key], suffix)}</td>
                <td>{fmt(comparison.baseline[key], suffix)}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="highway-card highway-results" aria-label="Highway maneuver events">
        <div className="highway-card-header">
          <div><h2>Maneuver activity</h2><p>{requests.length} active · {metrics.messages} V2V messages</p></div>
        </div>
        {requests.length > 0 && (
          <ul className="highway-requests">
            {requests.map(r => <li key={r.id}><strong>V{r.id}</strong> {r.kind} to {laneName[r.target]} · {r.state}
              {r.kind === 'merge' && r.state === 'requested' ? ` · ETA ${r.eta}s` : ''}
            </li>)}
          </ul>
        )}
        {events.length ? (
          <ol className="highway-events">
            {events.slice(-8).reverse().map((e, index) => <li key={`${e.time}-${e.vehicle_id}-${e.action}-${index}`}>
              <time>{e.time.toFixed(2)}s</time><span>V{e.vehicle_id} · {e.action}</span>
            </li>)}
          </ol>
        ) : <p>No maneuver events yet.</p>}
      </section>
    </main>
  );
}
