import TrafficSimulation, { IntersectionMessageLegend } from './TrafficSimulation';
import ControlPanel from './ControlPanel';
import { ApproachQueues, ThroughputChart } from './Charts';
import IntersectionComparison from './IntersectionComparison';

const modeLabels = { assisted: 'Reservation assisted', pure_v2v: 'Pure V2V', ppo: 'Learned V2V' };

export default function IntersectionDashboard({ state, windows, onAction, error, apiUrl }) {
  const { control, intersection, safety } = state;
  const v2vEnabled = control.control_mode !== 'assisted';
  return (
    <main className="highway-workspace">
      <section className="highway-card" aria-labelledby="intersection-title">
        <div className="highway-card-header">
          <div>
            <h2 id="intersection-title">Smart Intersection</h2>
            <p>{state.sim_time.toFixed(1)} sim s{control.paused ? ' · Paused' : ''}</p>
          </div>
          <span className="highway-mode">{modeLabels[control.control_mode]}</span>
        </div>
        <TrafficSimulation state={state} />
        <div className="highway-legend">
          <span><i className="legend-mainline" /> Vehicle</span>
          {v2vEnabled && <span><i className="legend-ramp" /> Negotiating</span>}
          <span><i className="legend-grant" /> Crossing / grant</span>
          {v2vEnabled && <span><i className="legend-yield" /> Yield</span>}
          <span><i className="legend-emergency" /> Emergency vehicle</span>
        </div>
        {v2vEnabled && <IntersectionMessageLegend />}
      </section>
      <ControlPanel state={state} onAction={onAction} error={error} />
      <section className="highway-card highway-metrics" aria-label="Intersection metrics">
        <div><span>Completed crossings</span><strong>{intersection.total_crossings}</strong></div>
        <div><span>Collision events</span><strong>{safety.total_collisions}</strong></div>
      </section>
      <ThroughputChart windows={windows} title="Crossing throughput" />
      <ApproachQueues queues={intersection.waiting_counts} />
      <IntersectionComparison apiUrl={apiUrl} />
      {v2vEnabled && (
        <details className="highway-card sim-activity">
          <summary>V2V activity</summary>
          <ul className="highway-requests">
            {state.active_negotiations.map(negotiation => (
              <li key={`${negotiation.vehicle_a}-${negotiation.vehicle_b}`}>
                V{negotiation.vehicle_a} / V{negotiation.vehicle_b}
                {negotiation.winner != null && ` · V${negotiation.winner} has priority`}
              </li>
            ))}
          </ul>
          {state.v2v_log.length ? (
            <ol className="highway-events">
              {state.v2v_log.slice(-8).reverse().map((message, index) => (
                <li key={`${message.timestamp}-${index}`}><time>{message.timestamp.toFixed(1)} s</time><span>{message.text}</span></li>
              ))}
            </ol>
          ) : <p>No recent V2V messages.</p>}
        </details>
      )}
    </main>
  );
}
