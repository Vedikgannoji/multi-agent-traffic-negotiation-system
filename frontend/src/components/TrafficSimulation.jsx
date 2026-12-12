import { useEffect, useRef, useState } from 'react';
import RoadVehicle from './RoadVehicle';
import { roadTheme } from './roadTheme';
import './TrafficSimulation.css';

const headings = { north: 90, south: -90, east: 180, west: 0 };

function point(vehicle, cx, cy) {
  const { source, position } = vehicle;
  // Rotate the simulation coordinates so north is at the top and east is on the right.
  if (source === 'north') return [cx + 12, 2 * cy - position];
  if (source === 'south') return [cx - 12, 2 * cy - position];
  if (source === 'east') return [2 * cx - position, cy + 12];
  return [2 * cx - position, cy - 12];
}

function useVehiclePositions(vehicles, paused) {
  const [frame, setFrame] = useState(vehicles);
  const previous = useRef(vehicles);

  useEffect(() => {
    const origin = new Map(previous.current.map(vehicle => [vehicle.id, vehicle.position]));
    const start = performance.now();
    let request;
    function animate(now) {
      const fraction = paused ? 1 : Math.min(1, (now - start) / 100);
      const next = vehicles.map(vehicle => {
        const from = origin.get(vehicle.id) ?? vehicle.position;
        return { ...vehicle, position: from + (vehicle.position - from) * fraction };
      });
      previous.current = next;
      setFrame(next);
      if (fraction < 1) request = requestAnimationFrame(animate);
    }
    request = requestAnimationFrame(animate);
    return () => cancelAnimationFrame(request);
  }, [vehicles, paused]);

  return frame;
}

export default function TrafficSimulation({ state }) {
  const vehicles = useVehiclePositions(state.vehicles, state.control.paused);
  const { center_x: cx, center_y: cy, size, stop_positions: stop, granted_vehicle_ids: grants } = state.intersection;
  const half = size / 2;
  const roadHalf = 27;
  const points = new Map(vehicles.map(vehicle => [vehicle.id, point(vehicle, cx, cy)]));
  const granted = new Set(grants);

  return (
    <div className="intersection-map">
      <svg viewBox="0 0 500 500" role="img" aria-label="Live four-way intersection with vehicle queues and crossing grants">
        <rect width="500" height="500" fill={roadTheme.surface} />
        <rect x={cx - roadHalf} y="0" width={roadHalf * 2} height="500" rx="7" fill={roadTheme.asphalt} />
        <rect x="0" y={cy - roadHalf} width="500" height={roadHalf * 2} rx="7" fill={roadTheme.asphalt} />
        <path d={`M${cx} 0V${cy - roadHalf} M${cx} ${cy + roadHalf}V500 M0 ${cy}H${cx - roadHalf} M${cx + roadHalf} ${cy}H500`}
          stroke={roadTheme.divider} strokeDasharray="12 8" />
        <rect x={cx - half} y={cy - half} width={size} height={size} rx="3"
          fill={granted.size ? '#34d39918' : '#94a3b81a'} stroke="#94a3b8" strokeDasharray="3 4" />
        <path d={`M${cx} ${2 * cy - stop.north}H${cx + roadHalf} M${cx - roadHalf} ${2 * cy - stop.south}H${cx} M${2 * cx - stop.east} ${cy}V${cy + roadHalf} M${2 * cx - stop.west} ${cy - roadHalf}V${cy}`}
          stroke={roadTheme.request} strokeWidth="2" />
        <g fill="#475569" fontSize="11" fontWeight="700" letterSpacing="1">
          <text x={cx - 37} y="32" textAnchor="end">NORTH</text>
          <text x={cx + 37} y="476">SOUTH</text>
          <text x="20" y={cy + 48}>WEST</text>
          <text x="480" y={cy - 38} textAnchor="end">EAST</text>
        </g>
        <defs>
          <marker id="intersection-yield-arrow" viewBox="0 0 8 8" refX="8" refY="4" markerWidth="4" markerHeight="4" orient="auto">
            <path d="M0 0L8 4L0 8Z" fill="#c4b5fd" />
          </marker>
        </defs>
        {state.conflict_edges.map(([a, b]) => {
          const from = points.get(a);
          const to = points.get(b);
          if (!from || !to) return null;
          return <line key={`${a}-${b}`} x1={from[0]} y1={from[1]} x2={to[0]} y2={to[1]}
            stroke={roadTheme.request} strokeDasharray="4 3" opacity=".7"><title>{`Conflict V${a} / V${b}`}</title></line>;
        })}
        {vehicles.filter(vehicle => vehicle.agent_state === 'yielding').map(vehicle => {
          const from = points.get(vehicle.id);
          const to = points.get(vehicle.v2v_yield_partner_id);
          if (!to) return null;
          const inset = Math.min(.35, 15 / Math.max(1, Math.hypot(to[0] - from[0], to[1] - from[1])));
          return <line key={vehicle.id} x1={from[0]} y1={from[1]} x2={to[0] + (from[0] - to[0]) * inset}
            y2={to[1] + (from[1] - to[1]) * inset} stroke="#c4b5fd" strokeWidth="2" strokeDasharray="4 3"
            markerEnd="url(#intersection-yield-arrow)"><title>{`V${vehicle.id} yields to V${vehicle.v2v_yield_partner_id}`}</title></line>;
        })}
        {vehicles.map(vehicle => {
          const [x, y] = points.get(vehicle.id);
          const emergency = vehicle.vehicle_type !== 'standard' && Boolean(vehicle.vehicle_type);
          const hasGrant = granted.has(vehicle.id) || vehicle.agent_state === 'crossing';
          const yielding = vehicle.agent_state === 'yielding';
          const negotiating = vehicle.agent_state === 'negotiating';
          const color = vehicle.colliding ? '#ef4444' : emergency ? roadTheme.emergency
            : hasGrant ? roadTheme.granted : yielding ? roadTheme.yield
              : negotiating ? roadTheme.request : roadTheme.vehicle;
          return <RoadVehicle key={vehicle.id} x={x} y={y} heading={headings[vehicle.source]} scale={24 / 9.25}
            color={color} emergency={emergency} highlighted={hasGrant || yielding || negotiating}
            label={`V${vehicle.id} · ${vehicle.source} to ${vehicle.destination} · ${vehicle.agent_state} · ${vehicle.speed} m/s`} />;
        })}
      </svg>
    </div>
  );
}
