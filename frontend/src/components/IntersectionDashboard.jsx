import TrafficSimulation, { IntersectionMessageLegend } from './TrafficSimulation';
import ControlPanel from './ControlPanel';
import { ApproachQueues, SampledTrend, ThroughputChart } from './Charts';
import V2VActivity from './V2VActivity';

const modeLabels = { assisted: 'Reservation assisted', pure_v2v: 'Pure V2V', ppo: 'Learned V2V' };

export default function IntersectionDashboard({ state, windows, onAction, error }) {
  const { control, intersection, safety } = state;
  const v2vEnabled = control.control_mode !== 'assisted';
  const { active_negotiations: negotiations, v2v_links: links, v2v_log: log } = state;
  return (
    <main className="highway-workspace">
      <section className="highway-card highway-scene" aria-labelledby="intersection-title">
        <div className="highway-card-header">
          <div>
            <h2 id="intersection-title">Smart Intersection</h2>
            <p>{state.sim_time.toFixed(1)} s elapsed{control.paused ? ' · Paused' : ''}</p>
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
        <section className="highway-metrics" aria-label="Intersection metrics">
          <div><span>Completed crossings</span><strong>{intersection.total_crossings}</strong></div>
          <div><span>Vehicles in junction</span><strong>{intersection.intersection_occupancy}</strong></div>
          <div><span>Collision events</span><strong>{safety.total_collisions}</strong></div>
        </section>
      </section>
      <ControlPanel state={state} onAction={onAction} error={error} />

      {v2vEnabled && (
        <V2VActivity links={links} negotiating={negotiations.length}>
          {negotiations.length > 0 && <h3>Negotiations</h3>}
          <ul className="highway-requests">
            {negotiations.map(negotiation => (
              <li key={`${negotiation.vehicle_a}-${negotiation.vehicle_b}`}>
                V{negotiation.vehicle_a} / V{negotiation.vehicle_b}
                {negotiation.winner != null && ` · V${negotiation.winner} has priority`}
              </li>
            ))}
          </ul>
          {log.length > 0 && (
            <ol className="highway-events">
              {log.slice(-8).reverse().map((message, index) => (
                <li key={`${message.timestamp}-${index}`}><time>{message.timestamp.toFixed(1)} s</time><span>{message.text}</span></li>
              ))}
            </ol>
          )}
        </V2VActivity>
      )}
      <div className="sim-analytics" role="group" aria-label="Intersection charts">
        <ThroughputChart windows={windows} title="Crossing throughput" />
        <SampledTrend windows={windows} metric="backlog" unit="veh" title="Intersection queue trend"
          description="Queued vehicles across all approaches" />
        <ApproachQueues queues={intersection.waiting_counts} />
      </div>
    </main>
  );
}
