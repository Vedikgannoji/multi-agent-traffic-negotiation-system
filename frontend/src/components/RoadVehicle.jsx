export default function RoadVehicle({ x, y, heading, scale = 1, color, emergency, highlighted, label }) {
  return (
    <g transform={`translate(${x} ${y}) rotate(${heading}) scale(${scale})`}>
      <title>{label}</title>
      {(emergency || highlighted) &&
        <rect x="-6.625" y="-4.4" width="13.25" height="8.8" rx="2.5"
          fill="none" stroke={color} strokeWidth="1.15" />}
      <rect x="-4.625" y="-2.8" width="9.25" height="5.6" rx="1.2" fill={color} stroke="#f8fafc" strokeWidth=".45" />
      <rect x="1.05" y="-2.05" width="1.55" height="4.1" rx=".4" fill="#1e293b" opacity=".8" />
      <path d="M 3.55 -1.65 v .75 M 3.55 .9 v .75" stroke="#f8fafc" strokeWidth=".65" />
      {emergency && <path d="M -2.9 0 h 2.6 m -1.3 -1.3 v 2.6" stroke="#fff" strokeWidth=".8" />}
    </g>
  );
}
