const labels = {
  STATUS: 'Status', HELLO: 'Discovery', INTENT: 'Intent', GRANT: 'Grant',
  YIELD: 'Yield', PROCEED: 'Proceed', PRIORITY: 'Priority',
  intent: 'Intent', grant: 'Grant', yield: 'Yield', priority: 'Priority',
};

export default function V2VActivity({ links = [], negotiating, children }) {
  const connections = new Map();
  for (const link of links) {
    const from = link.sender_id ?? link.from;
    const to = link.receiver_id ?? link.to;
    const kind = link.type ?? link.kind;
    const key = `${from}-${to}`;
    if (!connections.has(key)) connections.set(key, { from, to, messages: new Set() });
    const description = kind === 'STATUS' && link.sender_state
      ? `Status (${link.sender_state})` : labels[kind] ?? kind;
    connections.get(key).messages.add(description);
  }

  return (
    <details className="highway-card sim-activity">
      <summary>
        V2V activity <small>{connections.size} live {connections.size === 1 ? 'link' : 'links'}
          {negotiating != null && ` · ${negotiating} active negotiations`}</small>
      </summary>
      {connections.size > 0 ? (
        <ul className="highway-requests">
          {[...connections.values()].map(({ from, to, messages }) => (
            <li key={`${from}-${to}`}><strong>V{from} → V{to}</strong> · {[...messages].join(', ')}</li>
          ))}
        </ul>
      ) : <p>No live vehicle-to-vehicle links.</p>}
      {children}
    </details>
  );
}
