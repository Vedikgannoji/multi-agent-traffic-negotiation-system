import { useEffect, useRef, useState } from 'react';
import './HighwayDashboard.css';

const laneName = { right: 'Right lane', left: 'Left lane', ramp: 'Ramp' };
const vehicleNames = { standard: 'Standard', ambulance: 'Ambulance', fire_truck: 'Fire truck', police: 'Police' };
const requestNames = { priority: 'Priority entry', yield: 'Clearing lane' };
const fmt = (value, suffix = '') => value == null ? '—' : `${value}${suffix}`;

function useMovingVehicles(vehicles, paused) {
  const [frame, setFrame] = useState(vehicles);
  const previousFrame = useRef(vehicles);
  const previousUpdate = useRef(null);

  useEffect(() => {
    const origin = new Map(previousFrame.current.map(vehicle => [vehicle.id, vehicle]));
    const now = performance.now();
    const duration = paused || previousUpdate.current === null ? 0
      : Math.min(180, now - previousUpdate.current);
    previousUpdate.current = now;
    let animation;
    function animate(time) {
      const weight = duration ? Math.min(1, (time - now) / duration) : 1;
      const next = vehicles.map(vehicle => {
        const previous = origin.get(vehicle.id);
        if (!previous || previous.position > vehicle.position || weight === 1) return vehicle;
        return {
          ...vehicle,
          position: previous.position + (vehicle.position - previous.position) * weight,
          lateral: previous.lateral + (vehicle.lateral - previous.lateral) * weight,
          slope: previous.slope + (vehicle.slope - previous.slope) * weight,
        };
      });
      previousFrame.current = next;
      setFrame(next);
      if (weight < 1) animation = requestAnimationFrame(animate);
    }
    animation = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(animation);
  }, [vehicles, paused]);

  return frame;
}

const linkStyles = {
  intent: { color: '#fbbf24', label: 'Intent' },
  grant: { color: '#6ee7b7', label: 'Grant' },
  yield: { color: '#c4b5fd', label: 'Yield' },
  priority: { color: '#fda4af', label: 'Emergency priority' },
};

function RoadMap({ geometry, vehicles, requests, links, paused }) {
  const { length, ramp_path: rampPath, lane_centers: laneCenters, wait_line: waitLine,
    merge_end: mergeEnd, vehicle_length: vehicleLength } = geometry;
  const frame = useMovingVehicles(vehicles, paused);
  const scale = 6.4;
  const x = position => 24 + position;
  const y = lateral => 47 + lateral * scale;
  const left = y(laneCenters.left);
  const right = y(laneCenters.right);
  const ramp = y(laneCenters.ramp);
  const halfLane = (right - left) / 2;
  const positions = new Map(frame.map(vehicle => [
    vehicle.id, { x: x(vehicle.position), y: y(vehicle.lateral) },
  ]));
  const pointString = points => points.map(([position, lateral]) => `${x(position)},${y(lateral)}`).join(' ');
  const curve = pointString(rampPath.filter(([position]) => position >= waitLine));
  const requesting = new Set(requests.map(request => request.id));
  const linkOrder = { priority: 0, yield: 1, grant: 2, intent: 3 };
  const priorityLinks = [...links].sort((a, b) => linkOrder[a.kind] - linkOrder[b.kind]);
  const drawnPairs = new Set();

  return (
    <svg className="highway-map" viewBox={`0 0 ${length + 58} 218`} role="img" aria-label="Live highway traffic and curved ramp merge">
      <rect width={length + 58} height="218" rx="12" fill="#f1f5f9" />
      <polyline points={pointString(rampPath)} fill="none" stroke="#334155"
        strokeWidth={halfLane * 2} strokeLinejoin="round" />
      <rect x={x(0)} y={left - halfLane} width={length + 7} height={halfLane * 4} rx="6" fill="#334155" />
      <path d={`M ${x(5)} ${left + halfLane} H ${x(length)}`} stroke="#94a3b8" strokeDasharray="12 8" />
      <polyline points={curve} fill="none" stroke="#fbbf24" opacity=".16"
        strokeWidth={halfLane * 1.65} strokeLinejoin="round" />
      <polyline points={curve} fill="none" stroke="#fbbf24" opacity=".65" strokeDasharray="5 5" />
      <line x1={x(waitLine)} x2={x(waitLine)} y1={ramp - halfLane} y2={ramp + halfLane}
        stroke="#fbbf24" strokeWidth="2.5" />
      <g fill="#dbeafe" fontSize="8" fontWeight="700" letterSpacing="1.1">
        <text x={x(8)} y={left - 5}>LEFT LANE</text>
        <text x={x(8)} y={right + 8}>RIGHT LANE</text>
        <text x={x(length - 76)} y={left - 5}>TRAFFIC →</text>
      </g>
      <g fill="#475569" fontSize="9" fontWeight="700">
        <text x={x(rampPath[0][0] - 4)} y="209">ON-RAMP</text>
        <text x={x(waitLine - 24)} y={ramp + 28}>WAIT LINE</text>
        <text x={x(mergeEnd + 9)} y={right + 30}>MERGE ZONE</text>
      </g>
      <defs>
        {Object.entries(linkStyles).map(([kind, style]) => (
          <marker key={kind} id={`highway-arrow-${kind}`} viewBox="0 0 8 8" refX="8" refY="4"
            markerWidth="4" markerHeight="4" orient="auto">
            <path d="M 0 0 L 8 4 L 0 8 Z" fill={style.color} />
          </marker>
        ))}
      </defs>
      {priorityLinks.map(link => {
        const from = positions.get(link.from);
        const to = positions.get(link.to);
        const pair = [link.from, link.to].sort((a, b) => a - b).join('-');
        if (!from || !to || drawnPairs.has(pair)) return null;
        drawnPairs.add(pair);
        const { color, label } = linkStyles[link.kind];
        const distance = Math.hypot(to.x - from.x, to.y - from.y);
        const inset = distance ? Math.min(4 / distance, 0.25) : 0;
        return (
          <line key={pair} x1={from.x} y1={from.y}
            x2={to.x + (from.x - to.x) * inset} y2={to.y + (from.y - to.y) * inset}
            stroke={color} strokeWidth="1.4" strokeDasharray="4 3" opacity=".9"
            markerEnd={`url(#highway-arrow-${link.kind})`}>
            <title>{`${label}: V${link.from} → V${link.to}`}</title>
          </line>
        );
      })}
      {frame.map(vehicle => {
        const point = positions.get(vehicle.id);
        const emergency = vehicle.vehicle_type && vehicle.vehicle_type !== 'standard';
        const color = emergency ? '#fb7185'
          : vehicle.target ? '#34d399' : vehicle.origin === 'ramp' ? '#fbbf24' : '#60a5fa';
        const heading = Math.atan(vehicle.slope * scale) * 180 / Math.PI;
        const width = vehicleLength * 1.85;
        return (
          <g key={vehicle.id} transform={`translate(${point.x} ${point.y}) rotate(${heading})`}>
            <title>{`V${vehicle.id} · ${vehicleNames[vehicle.vehicle_type] ?? vehicleNames.standard} · ${laneName[vehicle.lane]} · ${vehicle.speed} m/s · ${vehicle.decision}`}</title>
            {(emergency || requesting.has(vehicle.id)) &&
              <rect x={-width / 2 - 2} y="-4.4" width={width + 4} height="8.8"
                rx="2.5" fill="none" stroke={color} strokeWidth="1.15" />}
            <rect x={-width / 2} y="-2.8" width={width} height="5.6"
              rx="1.2" fill={color} stroke="#f8fafc" strokeWidth=".45" />
            <rect x="1.05" y="-2.05" width="1.55" height="4.1" rx=".4" fill="#1e293b" opacity=".8" />
            <path d="M 3.55 -1.65 v .75 M 3.55 .9 v .75" stroke="#f8fafc" strokeWidth=".65" />
            {emergency && <path d="M -2.9 0 h 2.6 m -1.3 -1.3 v 2.6" stroke="#fff" strokeWidth=".8" />}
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
  const { control, geometry, metrics, vehicles, requests, links, events } = state;
  const [settings, setSettings] = useState(() => ({
    seed: control.seed, density: control.density, v2v_enabled: control.v2v_enabled,
  }));
  const [comparison, setComparison] = useState(null);
  const [compareError, setCompareError] = useState('');
  const [comparing, setComparing] = useState(false);
  const [spawnLane, setSpawnLane] = useState('ramp');
  const [vehicleType, setVehicleType] = useState('standard');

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
        <RoadMap geometry={geometry} vehicles={vehicles} requests={requests} links={links} paused={control.paused} />
        <div className="highway-legend">
          <span><i className="legend-mainline" /> Mainline</span>
          <span><i className="legend-ramp" /> Ramp vehicle / request</span>
          <span><i className="legend-grant" /> Granted gap / lane change</span>
          <span><i className="legend-yield" /> Cooperative yield</span>
          <span><i className="legend-emergency" /> Emergency vehicle / priority</span>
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
        <form className="highway-form" onSubmit={event => {
          event.preventDefault();
          onAction('/highway/spawn', 'POST', { lane: spawnLane, vehicle_type: vehicleType });
        }}>
          <div className="highway-inline">
            <label>Entry lane
              <select value={spawnLane} onChange={event => setSpawnLane(event.target.value)}>
                {Object.entries(laneName).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
            <label>Vehicle type
              <select value={vehicleType} onChange={event => setVehicleType(event.target.value)}>
                {Object.entries(vehicleNames).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
            </label>
          </div>
          <button type="submit">{vehicleType === 'standard' ? 'Spawn vehicle' : `Dispatch ${vehicleNames[vehicleType].toLowerCase()}`}</button>
        </form>
        {error && <p className="highway-error" role="alert">{error}</p>}
      </aside>

      <section className="highway-card highway-metrics" aria-label="Live highway metrics">
        {metricRows.map(([label, key, suffix]) => (
          <div key={key}><span>{label}</span><strong>{fmt(metrics[key], suffix)}</strong></div>
        ))}
      </section>

      {metrics.emergency_dispatched > 0 && (
        <section className="highway-card highway-metrics highway-emergency-metrics" aria-label="Highway emergency response">
          <div><span>Emergency vehicles active</span><strong>{metrics.emergency_active}</strong></div>
          <div><span>Completed / dispatched</span><strong>{metrics.emergency_completed} / {metrics.emergency_dispatched}</strong></div>
          <div><span>Average dispatch to exit</span><strong>{fmt(metrics.avg_emergency_response, ' s')}</strong></div>
          <div><span>Completed cooperative yields</span><strong>{metrics.emergency_yields}</strong></div>
        </section>
      )}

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
            {requests.map(r => <li key={r.id}><strong>V{r.id}</strong> {requestNames[r.kind] ?? r.kind} to {laneName[r.target]} · {r.state}
              {r.priority_for != null ? ` · emergency V${r.priority_for}` : ''}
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
