export function V2VArrowMarkers({ namespace, styles }) {
  return <defs>
    {Object.entries(styles).map(([kind, { color }]) => (
      <marker key={kind} id={`${namespace}-arrow-${kind}`} viewBox="0 0 8 8" refX="8" refY="4"
        markerWidth="4" markerHeight="4" orient="auto">
        <path d="M 0 0 L 8 4 L 0 8 Z" fill={color} />
      </marker>
    ))}
  </defs>;
}

export default function V2VArrow({ namespace, kind, color, title, from, to, inset = 4, offset = 0 }) {
  const dx = to[0] - from[0];
  const dy = to[1] - from[1];
  const distance = Math.hypot(dx, dy);
  if (!distance) return null;

  const end = Math.min(inset / distance, offset ? .43 : .25);
  const sideX = -dy * offset / distance;
  const sideY = dx * offset / distance;

  return <line x1={from[0] + sideX} y1={from[1] + sideY}
    x2={to[0] - dx * end + sideX} y2={to[1] - dy * end + sideY}
    stroke={color} strokeWidth="1.4" strokeDasharray="4 3" opacity=".9"
    markerEnd={`url(#${namespace}-arrow-${kind})`}>
    <title>{title}</title>
  </line>;
}
