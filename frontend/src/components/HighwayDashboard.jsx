import { useEffect, useRef, useState } from 'react';
import RoadVehicle from './RoadVehicle';
import { roadTheme, v2vColors } from './roadTheme';
import V2VArrow, { V2VArrowMarkers } from './V2VArrow';
import { ThroughputChart } from './Charts';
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
  intent: { color: v2vColors.intent, label: 'Intent' },
  grant: { color: v2vColors.grant, label: 'Grant' },
  yield: { color: v2vColors.yield, label: 'Yield' },
  priority: { color: v2vColors.priority, label: 'Emergency priority' },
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
      <rect width={length + 58} height="218" rx="12" fill={roadTheme.surface} />
      <polyline points={pointString(rampPath)} fill="none" stroke={roadTheme.asphalt}
        strokeWidth={halfLane * 2} strokeLinejoin="round" />
      <rect x={x(0)} y={left - halfLane} width={length + 7} height={halfLane * 4} rx="6" fill={roadTheme.asphalt} />
      <path d={`M ${x(5)} ${left + halfLane} H ${x(length)}`} stroke={roadTheme.divider} strokeDasharray="12 8" />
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
      <V2VArrowMarkers namespace="highway" styles={linkStyles} />
      {priorityLinks.map(link => {
        const from = positions.get(link.from);
        const to = positions.get(link.to);
        const pair = [link.from, link.to].sort((a, b) => a - b).join('-');
        if (!from || !to || drawnPairs.has(pair)) return null;
        drawnPairs.add(pair);
        const { color, label } = linkStyles[link.kind];
        return (
          <V2VArrow key={pair} namespace="highway" kind={link.kind} color={color}
            from={[from.x, from.y]} to={[to.x, to.y]} title={`${label}: V${link.from} → V${link.to}`} />
        );
      })}
      {frame.map(vehicle => {
        const point = positions.get(vehicle.id);
        const emergency = vehicle.vehicle_type && vehicle.vehicle_type !== 'standard';
        const color = emergency ? roadTheme.emergency
          : vehicle.target ? roadTheme.granted : vehicle.origin === 'ramp' ? roadTheme.request : roadTheme.vehicle;
        const heading = Math.atan(vehicle.slope * scale) * 180 / Math.PI;
        return <RoadVehicle key={vehicle.id} x={point.x} y={point.y} heading={heading} scale={vehicleLength / 5}
          color={color} emergency={emergency} highlighted={requesting.has(vehicle.id)}
          label={`V${vehicle.id} · ${vehicleNames[vehicle.vehicle_type] ?? vehicleNames.standard} · ${laneName[vehicle.lane]} · ${vehicle.speed} m/s · ${vehicle.decision}`} />;
      })}
    </svg>
  );
}

const metricRows = [
  ['Mean merge delay', 'avg_merge_delay', ' s'],
  ['Run-average throughput', 'throughput_per_min', ' veh/min'],
  ['Hard-braking events', 'hard_brakes'],
  ['Collision events', 'collisions'],
];

export default function HighwayDashboard({ state, windows, onAction, error, apiUrl }) {
  const { control, geometry, metrics, vehicles, requests, links, events } = state;
  const [settings, setSettings] = useState(() => ({
    seed: control.seed, density: control.density, v2v_enabled: control.v2v_enabled,
    learned_merge: control.learned_merge,
  }));
  const [comparison, setComparison] = useState(null);
  const [compareError, setCompareError] = useState('');
  const [comparing, setComparing] = useState(false);
  const [spawnLane, setSpawnLane] = useState('ramp');
  const [vehicleType, setVehicleType] = useState('standard');

  function config() {
    return { ...settings, seed: Number(settings.seed), learned_merge: settings.v2v_enabled && settings.learned_merge };
  }

  const comparisonModes = comparison ? [
    ['V2V on', comparison.v2v], ['V2V off', comparison.baseline],
    ...(comparison.ppo ? [['Learned merge (PPO)', comparison.ppo]] : []),
  ] : [];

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
          <span className="highway-mode">{control.learned_merge ? 'Learned merge' : control.v2v_enabled ? 'V2V on' : 'V2V off'}</span>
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
          {control.ppo_available && <label className="highway-checkbox">
            <input type="checkbox" checked={settings.v2v_enabled && Boolean(settings.learned_merge)} disabled={!settings.v2v_enabled}
              onChange={event => setSettings({ ...settings, learned_merge: event.target.checked })} />
            Learned merge timing (PPO)
          </label>}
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
        <div className="highway-card sim-response sim-activity" aria-label="Emergency response">
          <h3>Emergency response</h3>
          <p>{metrics.emergency_completed} of {metrics.emergency_dispatched} cleared the exit
            {metrics.avg_emergency_response != null && ` · Mean time to exit ${fmt(metrics.avg_emergency_response, ' s')}`}</p>
        </div>
      )}
      <ThroughputChart windows={windows} title="Exit throughput" />

      <section className="highway-card highway-results" aria-label="Highway controller comparison">
        <div className="highway-card-header">
          <div>
            <h2>Controller comparison</h2>
            <p>120 simulated seconds per mode with the same arrival schedule.</p>
          </div>
          <button type="button" disabled={comparing || settings.seed === ''} onClick={compare}>
            {comparing ? 'Running…' : 'Run comparison'}
          </button>
        </div>
        {compareError && <p className="highway-error" role="alert">{compareError}</p>}
        {comparison && (
          <table className="highway-table">
            <caption>Seed {comparison.seed} · {comparison.density} traffic · {comparison.duration} sim s</caption>
            <thead><tr><th scope="col">Metric</th>{comparisonModes.map(([name]) => <th key={name} scope="col">{name}</th>)}</tr></thead>
            <tbody>
              <tr><th scope="row">Merged / admitted</th>{comparisonModes.map(([name, run]) =>
                <td key={name}>{run.merges} / {run.ramp_arrivals}</td>)}</tr>
              {metricRows.map(([label, key, suffix]) => (
              <tr key={key}><th scope="row">{label}</th>{comparisonModes.map(([name, run]) =>
                <td key={name}>{fmt(run[key], suffix)}</td>)}</tr>
              ))}
              {comparison.ppo && <tr><th scope="row">Ramp time queued or stopped</th>{comparisonModes.map(([name, run]) =>
                <td key={name}>{fmt(run.ramp_wait_seconds, ' veh-s')}</td>)}</tr>}
            </tbody>
          </table>
        )}
      </section>

      <details className="highway-card sim-activity" aria-label="Highway maneuver events">
        <summary>Maneuver activity <small>{requests.length} active</small></summary>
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
      </details>
    </main>
  );
}
