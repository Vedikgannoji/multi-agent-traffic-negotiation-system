import { useState } from 'react';

export default function ControlPanel({ state, onAction, error }) {
  const { control, emergency } = state;
  const [draftTarget, setDraftTarget] = useState(null);
  const [vehicleType, setVehicleType] = useState('standard');
  const target = draftTarget ?? control.target_vehicle_count;

  async function applyTarget(event) {
    event.preventDefault();
    const result = await onAction('/control/vehicle-count', 'POST', { target_count: target });
    if (result) setDraftTarget(value => value === target ? null : value);
  }

  return (
    <aside className="highway-card highway-controls" aria-label="Intersection controls">
      <h2>Simulation controls</h2>
      <div className="highway-inline">
        <button className="highway-primary" type="button" onClick={() => onAction(`/control/${control.paused ? 'resume' : 'pause'}`, 'POST')}>
          {control.paused ? 'Resume' : 'Pause'}
        </button>
        <button type="button" onClick={() => onAction('/control/reset', 'POST')}>Reset</button>
        <label>Speed
          <select value={control.speed} onChange={event => onAction('/control/speed', 'POST', { speed: Number(event.target.value) })}>
            {[1, 2, 4, 8, 16].map(speed => <option key={speed} value={speed}>{speed}×</option>)}
          </select>
        </label>
      </div>
      <label>Coordination
        <select value={control.control_mode} onChange={event => onAction('/control/mode', 'POST', { mode: event.target.value })}>
          <option value="assisted">Reservation assisted</option>
          <option value="pure_v2v">Pure V2V</option>
          <option value="ppo" disabled={!control.ppo_available}>Learned V2V (PPO)</option>
        </select>
      </label>
      <form className="highway-inline intersection-density" onSubmit={applyTarget}>
        <label><span>Target vehicles <output>{target}</output></span>
          <input type="range" min="0" max={control.max_vehicle_count} value={target}
            onChange={event => setDraftTarget(Number(event.target.value))} />
        </label>
        <button type="submit" disabled={target === control.target_vehicle_count}>Apply</button>
      </form>
      <h3 className="dispatch-title">{vehicleType === 'standard' ? 'Spawn vehicle' : 'Dispatch emergency vehicle'}</h3>
      <label>Vehicle type
        <select value={vehicleType} onChange={event => setVehicleType(event.target.value)}>
          <option value="standard">Standard</option>
          <option value="ambulance">Ambulance</option>
          <option value="fire_truck">Fire truck</option>
          <option value="police">Police</option>
        </select>
      </label>
      <div className="intersection-spawn" aria-label={vehicleType === 'standard' ? 'Spawn from approach' : 'Dispatch from approach'}>
        {['north', 'south', 'east', 'west'].map(direction => (
          <button type="button" key={direction}
            onClick={() => onAction(`/spawn/${direction}`, 'POST', { vehicle_type: vehicleType })}>
            From {direction}
          </button>
        ))}
      </div>
      {emergency.dispatched > 0 && (
        <section className="sim-response" aria-label="Emergency response">
          <h3>Emergency response</h3>
          {emergency.priority_vehicle_id != null && (
            <p>Priority for V{emergency.priority_vehicle_id} from {emergency.priority_direction}</p>
          )}
          <p>{emergency.reached_intersection} of {emergency.dispatched} reached the junction
            {emergency.failed_before_entry > 0 && ` · ${emergency.failed_before_entry} failed before entry`}</p>
          {emergency.average_response_seconds != null && (
            <p>Mean time to junction · {emergency.average_response_seconds.toFixed(1)} s</p>
          )}
        </section>
      )}
      {error && <p className="highway-error" role="alert">{error}</p>}
    </aside>
  );
}
