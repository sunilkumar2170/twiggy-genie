import { cuisines } from "@/lib/constants";
export default function Plate({ type }: { type: string }) {
  const i = Math.max(0, cuisines.indexOf(type));
  const sauce = [
    "#ef9a19",
    "#fff2cb",
    "#dc7b27",
    "#a93d19",
    "#d04e14",
    "#98b733",
    "#fff0ce",
    "#ed7c33",
  ][i];
  return (
    <svg viewBox="0 0 280 260" aria-hidden className="plate">
      <ellipse
        cx="140"
        cy="139"
        rx="116"
        ry="114"
        fill="#692606"
        opacity=".12"
      />
      <circle
        cx="140"
        cy="127"
        r="116"
        fill="#fffcf4"
        stroke="#eddcc3"
        strokeWidth="2"
      />
      <circle
        cx="140"
        cy="127"
        r="104"
        fill="#ffefce"
        stroke="#254f43"
        strokeWidth="3"
        strokeDasharray="2 5"
      />
      <circle
        cx="140"
        cy="127"
        r="94"
        fill={sauce}
        stroke="#fff"
        strokeWidth="5"
      />
      {Array.from({ length: 92 }, (_, n) => (
        <ellipse
          key={n}
          cx={140 + (n % 10) * 8.8}
          cy="127"
          rx={i === 1 ? 5 : 2.4}
          ry="1.5"
          fill={["#fff9d9", "#e3a33c", "#ae511e"][n % 3]}
          transform={`rotate(${n * 137.5} 140 127)`}
        />
      ))}
      {i === 0 || i === 2
        ? Array.from({ length: 7 }, (_, n) => (
            <path
              key={n}
              d={
                i === 0
                  ? "M57 90 L224 90 Q233 101 222 115 L57 115 Q47 102 57 90"
                  : "M64 98 C95 40 164 200 216 100"
              }
              fill={i === 0 ? "#edaa40" : "none"}
              stroke={i === 0 ? "#bf6318" : "#ffe19b"}
              strokeWidth={i === 0 ? 2 : 5}
              transform={
                i === 0
                  ? `rotate(-32 140 127) translate(0 ${(n % 3) * 24})`
                  : `translate(0 ${n * 7})`
              }
            />
          ))
        : Array.from({ length: 11 }, (_, n) => (
            <g
              key={n}
              transform={`rotate(${n * 137.5} 140 127) translate(${(n % 4) * 20} 0)`}
            >
              <rect
                x="124"
                y="111"
                width="32"
                height="32"
                rx={i === 4 ? 5 : 16}
                fill={
                  i === 6
                    ? "#973408"
                    : i === 5
                      ? "#258951"
                      : i === 3
                        ? "#f4ac35"
                        : "#ef8e35"
                }
                stroke="#b3551e"
                strokeWidth="2"
              />
              <path
                d="M130 123q4-10 16-6"
                fill="none"
                stroke="#ffe4a2"
                strokeWidth="4"
              />
            </g>
          ))}
      {[35, 150, 250, 305].map((n) => (
        <g key={n} transform={`rotate(${n} 140 127)`}>
          <path d="M190 129 Q183 99 218 114 Q205 136 190 129" fill="#237147" />
          <path d="M188 130l24-14" stroke="#b0ca61" strokeWidth="2" />
        </g>
      ))}
      {i !== 6 && (
        <g>
          <circle
            cx="210"
            cy="190"
            r="39"
            fill="#fffcf4"
            stroke="#e8d7be"
            strokeWidth="2"
          />
          <circle cx="210" cy="190" r="32" fill="#afcc70" />
          <path
            d="M193 181q26-17 35 6t-30 8q-2-16 17-5"
            fill="none"
            stroke="#fef2ca"
            strokeWidth="5"
            strokeLinecap="round"
          />
        </g>
      )}
    </svg>
  );
}
