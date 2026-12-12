import { useEffect, useRef, useState } from 'react';
import RoadVehicle from './RoadVehicle';
import { roadTheme, v2vColors } from './roadTheme';
import V2VArrow, { V2VArrowMarkers } from './V2VArrow';
import './TrafficSimulation.css';

const headings = { north: 90, south: -90, east: 180, west: 0 };
const laneExits = { north: 'south', south: 'north', east: 'west', west: 'east' };
const messageStyles = {
  STATUS: { color: roadTheme.vehicle, label: 'Routine status' },
  NEGOTIATING: { color: v2vColors.intent, label: 'Negotiating' },
  YIELD: { color: v2vColors.yield, label: 'Yielding' },
  PROCEED: { color: v2vColors.grant, label: 'Proceeding' },
  WAITING: { color: '#94a3b8', label: 'Waiting' },
  PRIORITY: { color: v2vColors.priority, label: 'Priority' },
};
const packetOffsets = { STATUS: 1.5, INTENT: 3.5, PRIORITY: 5.5, YIELD: 7.5, PROCEED: 9.5, HELLO: 11.5, GRANT: 13.5 };

function messageState(link) {
  if (link.type === 'INTENT') return 'NEGOTIATING';
  if (link.type === 'GRANT') return 'PROCEED';
  if (link.type !== 'STATUS') return Object.hasOwn(messageStyles, link.type) ? link.type : 'STATUS';

  const { sender_state: state, negotiation_outcome: outcome, reservation_state: reservation } = link;
  if (state === 'yielding' || outcome === 'YIELD') return 'YIELD';
  if (state === 'crossing' || outcome === 'PROCEED' || reservation === 'CONFIRMED') return 'PROCEED';
  if (state === 'negotiating') return 'NEGOTIATING';
  if (state === 'waiting') return 'WAITING';
  return 'STATUS';
}

export function IntersectionMessageLegend() {
  return <div className="highway-legend" aria-label="V2V arrow colors">
    <strong>V2V arrows</strong>
    {Object.entries(messageStyles).map(([kind, { color, label }]) => (
      <span key={kind}><i style={{ backgroundColor: color }} />{label}</span>
    ))}
  </div>;
}

function MessageArrow({ link, points }) {
  const from = points.get(link.sender_id);
  const to = points.get(link.receiver_id);
  if (!from || !to) return null;
  const kind = messageState(link);
  const { color, label } = messageStyles[kind];

  return <V2VArrow namespace="intersection" kind={kind} color={color}
    from={from} to={to} inset={15} offset={packetOffsets[link.type] ?? packetOffsets.STATUS}
    title={`${label} · ${link.type} · V${link.sender_id} → V${link.receiver_id} · ${link.timestamp.toFixed(2)} s`} />;
}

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
  const v2vEnabled = ['pure_v2v', 'ppo'].includes(state.control.control_mode);
  const roadHalf = 27;
  const points = new Map(vehicles.map(vehicle => [vehicle.id, point(vehicle, cx, cy)]));
  const granted = new Set(grants);
  const hasGrant = vehicle => granted.has(vehicle.id) || vehicle.agent_state === 'crossing';
  const isYielding = vehicle => vehicle.v2v_yield_locked && !hasGrant(vehicle) && !vehicle.colliding;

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
        {v2vEnabled && <V2VArrowMarkers namespace="intersection" styles={messageStyles} />}
        {v2vEnabled && (state.v2v_links ?? []).map(link => (
          <MessageArrow key={`${link.sender_id}-${link.receiver_id}-${link.type}`} link={link} points={points} />
        ))}
        {vehicles.map(vehicle => {
          const [x, y] = points.get(vehicle.id);
          const emergency = vehicle.vehicle_type !== 'standard' && Boolean(vehicle.vehicle_type);
          const crossing = hasGrant(vehicle);
          const yielding = v2vEnabled && isYielding(vehicle);
          const negotiating = v2vEnabled && vehicle.agent_state === 'negotiating';
          const color = vehicle.colliding ? '#ef4444' : emergency ? roadTheme.emergency
            : crossing ? roadTheme.granted : yielding ? roadTheme.yield
              : negotiating ? roadTheme.request : roadTheme.vehicle;
          return <RoadVehicle key={vehicle.id} x={x} y={y} heading={headings[vehicle.source]} scale={24 / 9.25}
            color={color} emergency={emergency} highlighted={crossing || yielding || negotiating}
            label={`V${vehicle.id} · ${vehicle.source} to ${laneExits[vehicle.source]} · ${yielding ? 'yielding' : vehicle.speed + ' m/s'}`} />;
        })}
      </svg>
    </div>
  );
}
