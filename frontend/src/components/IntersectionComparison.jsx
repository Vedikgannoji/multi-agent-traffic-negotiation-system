import { useState } from 'react';

const profiles = ['balanced', 'directional', 'dense', 'emergency'];
const names = { assisted: 'Reservation assisted', pure_v2v: 'Pure V2V', ppo: 'Learned V2V' };
const seconds = value => value == null ? '—' : `${value.toFixed(2)} s`;
const rows = [
  ['Cleared crossings', result => result.cleared],
  ['Mean wait', result => seconds(result.mean_wait_seconds)],
  ['95th-percentile wait', result => seconds(result.p95_wait_seconds)],
  ['Collisions', result => result.collisions],
  ['Failed crossings', result => result.failed_crossings],
];

export default function IntersectionComparison({ apiUrl }) {
  const [seed, setSeed] = useState('42');
  const [traffic, setTraffic] = useState('balanced');
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function compare(event) {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`${apiUrl}/intersection/compare`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ seed: Number(seed), traffic }),
      });
      if (!response.ok) throw new Error('The comparison could not run.');
      setResult(await response.json());
    } catch (problem) {
      setError(problem.message);
    } finally {
      setBusy(false);
    }
  }

  const controllers = Object.entries(result?.controllers ?? {});
  const showEmergency = controllers.some(([, metrics]) => metrics.emergency_dispatched > 0);
  const resultRows = showEmergency ? [...rows,
    ['Emergency entries', r => `${r.emergency_reached} / ${r.emergency_dispatched}`],
    ['Emergency mean response', r => seconds(r.emergency_mean_response_seconds)],
  ] : rows;

  return <section className="highway-card highway-results" aria-labelledby="intersection-comparison">
    <div className="highway-card-header">
      <div>
        <h2 id="intersection-comparison">Controller comparison</h2>
        <p>Each controller receives the same arrivals for 120 simulated seconds.</p>
      </div>
      <form className="highway-inline" onSubmit={compare}>
        <label>Traffic <select value={traffic} onChange={e => setTraffic(e.target.value)}>
          {profiles.map(value => <option key={value} value={value}>{value}</option>)}
        </select></label>
        <label>Seed <input type="number" min="0" max="999999" required value={seed} onChange={e => setSeed(e.target.value)} /></label>
        <button type="submit" disabled={busy}>{busy ? 'Running…' : 'Run comparison'}</button>
      </form>
    </div>
    {error && <p className="highway-error" role="alert">{error}</p>}
    {result && <table className="highway-table">
      <caption>Seed {result.seed} · {result.traffic} traffic</caption>
      <thead><tr><th scope="col">Metric</th>{controllers.map(([key]) => <th key={key} scope="col">{names[key]}</th>)}</tr></thead>
      <tbody>{resultRows.map(([label, value]) => <tr key={label}>
        <th scope="row">{label}</th>{controllers.map(([key, metrics]) => <td key={key}>{value(metrics)}</td>)}
      </tr>)}</tbody>
    </table>}
  </section>;
}
