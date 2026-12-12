export function ThroughputChart({ windows, title }) {
  const first = windows[0];
  const last = windows.at(-1);
  const ceiling = Math.max(10, Math.ceil(Math.max(...windows.map(window => window.rate)) / 10) * 10);
  const x = time => 480 * (time - first.start) / (last.end - first.start);
  const y = rate => 100 * (1 - rate / ceiling);

  return (
    <section className="highway-card sim-chart" aria-label={title}>
      <h2>{title}</h2>
      <p>Vehicles/min · sampled about every 5 simulated seconds</p>
      {!first ? <p className="sim-chart-empty">Waiting for the first sample…</p> : (
        <figure className="sim-trend">
          <div className="sim-trend-y" aria-hidden="true"><span>{ceiling}</span><span>{ceiling / 2}</span><span>0</span></div>
          <svg viewBox="0 0 480 100" preserveAspectRatio="none" role="img"
            aria-label={`${last.rate.toFixed(1)} vehicles per minute in the latest sample, from ${last.start.toFixed(1)} to ${last.end.toFixed(1)} simulated seconds`}>
            <path d="M0 1H480 M0 50H480 M0 99H480" fill="none" stroke="#e2e8f0" vectorEffect="non-scaling-stroke" />
            {windows.map((window, index) => (
              <path key={window.end} fill="none" stroke="#2563eb" strokeWidth="2" vectorEffect="non-scaling-stroke"
                d={`M${x(window.start)} ${y(index ? windows[index - 1].rate : window.rate)} V${y(window.rate)} H${x(window.end)}`}>
                <title>{`${window.start.toFixed(1)}–${window.end.toFixed(1)} s · ${window.rate.toFixed(1)} vehicles/min`}</title>
              </path>
            ))}
          </svg>
          <figcaption><span>{first.start.toFixed(1)} s</span><span>{last.end.toFixed(1)} s</span></figcaption>
        </figure>
      )}
    </section>
  );
}

export function ApproachQueues({ queues }) {
  const directions = ['north', 'south', 'east', 'west'];
  const max = Math.max(1, ...directions.map(direction => queues[direction] ?? 0));
  return (
    <section className="highway-card sim-chart">
      <h2>Queued vehicles by approach</h2>
      <div className="sim-bars">
        {directions.map(direction => {
          const count = queues[direction] ?? 0;
          return (
            <div key={direction}>
              <span>{direction}</span>
              <span className="sim-bar-track" aria-hidden="true"><i style={{ width: `${100 * count / max}%` }} /></span>
              <strong>{count}</strong>
            </div>
          );
        })}
      </div>
    </section>
  );
}
