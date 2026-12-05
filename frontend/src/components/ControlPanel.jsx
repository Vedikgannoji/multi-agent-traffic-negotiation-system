import { useState } from 'react';
import './ControlPanel.css';

export default function ControlPanel({ simulationState, isConnected, onControlAction, controlError }) {
  const control = simulationState?.control || null;
  const controlMode = control?.control_mode || "assisted";
  const speed = control?.speed || 1.0;
  const paused = control?.paused || false;
  
  const [draftTarget, setDraftTarget] = useState(null);
  const [vehicleType, setVehicleType] = useState('standard');
  const sliderTarget = draftTarget ?? control?.target_vehicle_count ?? 4;
  const emergency = simulationState?.emergency;
  const responseTime = value => value == null ? '—' : `${value.toFixed(1)} s`;

  if (!isConnected || !simulationState) {
    return (
      <aside className="cp cp--offline">
        <div className="cp-header">
          <span className="cp-title">Control Panel</span>
        </div>
        <div className="cp-offline-message">
          Awaiting simulation connection...
        </div>
      </aside>
    );
  }

  const setSimSpeed = (v) => {
    onControlAction('/control/speed', 'POST', { speed: v });
  };

  const togglePause = () => {
    onControlAction(`/control/${paused ? 'resume' : 'pause'}`, 'POST');
  };

  const reset = () => {
    onControlAction('/control/reset', 'POST');
  };

  const updateCount = async () => {
    if (draftTarget === null) return;
    await onControlAction('/control/vehicle-count', 'POST', { target_count: draftTarget });
    setDraftTarget(value => value === draftTarget ? null : value);
  };

  const setControlMode = (mode) => {
    onControlAction('/control/mode', 'POST', { mode });
  };

  const triggerSpawn = (direction) => {
    onControlAction(`/spawn/${direction}`, 'POST', { vehicle_type: vehicleType });
  };

  return (
    <aside className="cp">
      {/* Header */}
      <div className="cp-header">
        <span className="cp-title">Simulation Settings</span>
        <span className={`cp-pill ${paused ? 'cp-pill--paused' : 'cp-pill--running'}`}>
          {paused ? 'Paused' : 'Active'}
        </span>
      </div>

      {controlError && <p className="cp-error" role="alert">{controlError}</p>}

      {/* Play / Pause / Reset */}
      <section className="cp-section">
        <p className="cp-label">Simulation State</p>
        <div className="cp-row">
          <button
            className={`cp-btn cp-btn--primary ${paused ? 'cp-btn--resume' : 'cp-btn--pause'}`}
            onClick={togglePause}
          >
            {paused ? '▶ Resume' : '⏸ Pause'}
          </button>
          <button className="cp-btn cp-btn--secondary" onClick={reset}>
            ↺ Reset
          </button>
        </div>
      </section>

      {/* Simulation Speed */}
      <section className="cp-section">
        <p className="cp-label">Speed Multiplier</p>
        <div className="cp-grid-speed">
          {[1, 2, 4, 8, 16].map(s => (
            <button
              key={s}
              className={`cp-btn-speed ${speed === s ? 'cp-btn-speed--active' : ''}`}
              onClick={() => setSimSpeed(s)}
            >
              {s}x
            </button>
          ))}
        </div>
      </section>

      {/* Control Mode */}
      <section className="cp-section">
        <p className="cp-label">Operating Mode</p>
        <div className="cp-column-mode">
          <button
            className={`cp-btn-mode ${controlMode === 'assisted' ? 'cp-btn-mode--active' : ''}`}
            onClick={() => setControlMode('assisted')}
          >
            Reservation Mode
          </button>
          <button
            className={`cp-btn-mode ${controlMode === 'pure_v2v' ? 'cp-btn-mode--active' : ''}`}
            onClick={() => setControlMode('pure_v2v')}
          >
            Pure V2V Mode (Exp)
          </button>
        </div>
      </section>

      {/* Target Vehicle Density */}
      <section className="cp-section">
        <div className="cp-label-row">
          <p className="cp-label">Target Vehicle Density</p>
          <span className="cp-count">{sliderTarget}</span>
        </div>
        <input
          type="range"
          min="0"
          max={control?.max_vehicle_count ?? 30}
          aria-label="Target vehicle density"
          value={sliderTarget}
          className="cp-slider"
          onChange={e => setDraftTarget(+e.target.value)}
          onPointerUp={updateCount}
          onKeyUp={updateCount}
          onBlur={updateCount}
        />
        <div className="cp-slider-ends">
          <span>0</span>
          <span>{control?.max_vehicle_count ?? 30}</span>
        </div>
      </section>

      {/* Manual Vehicle Spawning */}
      <section className="cp-section cp-section--last">
        <p className="cp-label">Spawn Vehicle</p>
        <label className="cp-vehicle-type">
          Vehicle type
          <select value={vehicleType} onChange={event => setVehicleType(event.target.value)}>
            <option value="standard">Standard</option>
            <option value="ambulance">Ambulance</option>
            <option value="fire_truck">Fire truck</option>
            <option value="police">Police</option>
          </select>
        </label>
        <div className="cp-grid-spawn">
          <button className="cp-btn cp-btn--spawn" onClick={() => triggerSpawn('north')}>
            ↑ North
          </button>
          <button className="cp-btn cp-btn--spawn" onClick={() => triggerSpawn('south')}>
            ↓ South
          </button>
          <button className="cp-btn cp-btn--spawn" onClick={() => triggerSpawn('east')}>
            → East
          </button>
          <button className="cp-btn cp-btn--spawn" onClick={() => triggerSpawn('west')}>
            ← West
          </button>
        </div>
      </section>
      <section className="cp-section cp-section--last">
        <p className="cp-label">Emergency Response</p>
        <p className="cp-emergency-status" aria-live="polite">
          {emergency?.priority_vehicle_id
            ? `Priority V${emergency.priority_vehicle_id} · ${emergency.priority_direction}bound approach`
            : 'No active priority request'}
        </p>
        <dl className="cp-emergency-metrics">
          <div><dt>Dispatched</dt><dd>{emergency?.dispatched ?? 0}</dd></div>
          <div><dt>Reached intersection</dt><dd>{emergency?.reached_intersection ?? 0}</dd></div>
          <div><dt>Failed before entry</dt><dd>{emergency?.failed_before_entry ?? 0}</dd></div>
          <div><dt>Last response</dt><dd>{responseTime(emergency?.last_response_seconds)}</dd></div>
          <div><dt>Average response</dt><dd>{responseTime(emergency?.average_response_seconds)}</dd></div>
        </dl>
      </section>
    </aside>
  );
}
