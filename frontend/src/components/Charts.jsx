export function ThroughputChart({ windows, title }) {
  const first = windows[0];
  const last = windows.at(-1);
  const ceiling = Math.max(10, Math.ceil(Math.max(...windows.map(window => window.rate)) / 10) * 10);
  const x = time => 480 * (time - first.start) / (last.end - first.start);
  const y = rate => 100 * (1 - rate / ceiling);

  return (
    <section className="highway-card sim-chart" aria-label={title}>
      <div className="highway-card-header">
        <h2>{title}</h2>
        {last && <strong className="latest-rate">{last.rate.toFixed(1)} veh/min</strong>}
      </div>
      <p>Sampled every ~5 simulated seconds</p>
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
  const directions = ['north', 'east', 'south', 'west'];
  const total = directions.reduce((sum, direction) => sum + (queues[direction] ?? 0), 0);
  return (
    <section className="highway-card sim-chart" aria-label="Approach queues">
      <div className="highway-card-header">
        <h2>Approach queues</h2>
        <strong className="latest-rate">{total} veh</strong>
      </div>
      <p>Current queue by direction. Each dot is one vehicle.</p>
      <ul className="queue-compass">
        {directions.map(direction => {
          const count = queues[direction] ?? 0;
          return (
            <li key={direction} className={`queue-${direction}`}>
              <span>{direction}</span>
              <strong>{count}</strong>
              <span className="queue-dots" aria-hidden="true">
                {Array.from({ length: count }, (_, index) => <i key={index} />)}
              </span>
            </li>
          );
        })}
        <li className="queue-junction" aria-hidden="true">+</li>
      </ul>
    </section>
  );
}

export function SampledTrend({ windows, metric, unit, title, description,
  emptyMessage = 'Waiting for the first sample.' }) {
  const first = windows[0];
  const last = windows.at(-1);
  const values = windows.map(window => window[metric]);
  const hasSamples = values.some(value => value != null);
  const ceiling = Math.max(2, Math.ceil(Math.max(...values.filter(value => value != null)) / 2) * 2);
  const plotX = time => 480 * (time - first.start) / (last.end - first.start);
  const plotY = value => 100 * (1 - value / ceiling);
  const format = value => unit === 's' ? value.toFixed(1) : value;
  const latest = last?.[metric];

  return (
    <section className="highway-card sim-chart" aria-label={title}>
      <div className="highway-card-header">
        <h2>{title}</h2>
        {latest != null && <strong className="latest-rate">{format(latest)} {unit}</strong>}
      </div>
      <p>{description}</p>
      {!hasSamples ? <p className="sim-chart-empty">{emptyMessage}</p> : (
        <figure className="sim-trend">
          <div className="sim-trend-y" aria-hidden="true"><span>{ceiling}</span><span>{ceiling / 2}</span><span>0</span></div>
          <svg viewBox="0 0 480 100" preserveAspectRatio="none" role="img"
            aria-label={latest == null ? `${title}. No observation in the latest interval.`
              : `${title}. Latest sample: ${format(latest)} ${unit}.`}>
            <path d="M0 1H480 M0 50H480 M0 99H480" fill="none" stroke="#e2e8f0" vectorEffect="non-scaling-stroke" />
            {windows.map((window, index) => {
              const value = values[index];
              if (value == null) return null;
              const previous = values[index - 1];
              const x = plotX(window.end);
              const y = plotY(value);
              return (
                <g key={window.end}>
                  {previous != null && <line x1={plotX(windows[index - 1].end)} y1={plotY(previous)} x2={x} y2={y}
                    stroke="var(--accent)" strokeWidth="2" vectorEffect="non-scaling-stroke" />}
                  <circle cx={x} cy={y} r="3" fill="var(--accent)">
                    <title>{`${window.end.toFixed(1)} s: ${format(value)} ${unit}`}</title>
                  </circle>
                </g>
              );
            })}
          </svg>
          <figcaption><span>{first.start.toFixed(1)} s</span><span>{last.end.toFixed(1)} s</span></figcaption>
        </figure>
      )}
    </section>
  );
}
