"use client";

import type { Variable } from "@/lib/trend-types";

export const RainCloud = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d="M7 15.5h10a4 4 0 0 0 .6-7.96A5.5 5.5 0 0 0 7.1 8.6 3.5 3.5 0 0 0 7 15.5Z" />
    <path d="M8.5 18.5l-1 2M12.5 18.5l-1 2M16.5 18.5l-1 2" />
  </svg>
);

export const Thermometer = () => (
  <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true" fill="none" stroke="currentColor"
    strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
    <path d="M10 13.5V5a2 2 0 1 1 4 0v8.5a4 4 0 1 1-4 0Z" />
    <path d="M12 9v7" />
    <circle cx="12" cy="17" r="1.4" fill="currentColor" stroke="none" />
    <path d="M16.5 6h2M16.5 9h2M16.5 12h2" />
  </svg>
);

const OPTIONS: { value: Variable; label: string; hint: string; Icon: () => React.JSX.Element }[] = [
  { value: "precipitation", label: "Precipitation", hint: "NASA IMERG", Icon: RainCloud },
  { value: "temperature", label: "Temperature", hint: "NASA MERRA-2", Icon: Thermometer },
];

/** First choice of a panel: what it analyzes. Mixing one of each across A | B unlocks heat × rain insights. */
export default function VariableToggle({ id, value, onChange }: { id: string; value: Variable; onChange: (value: Variable) => void }) {
  return (
    <div className="variable-toggle" role="radiogroup" aria-label={`Variable for panel ${id}`}>
      {OPTIONS.map(({ value: option, label, hint, Icon }) => (
        <button key={option} type="button" role="radio" aria-checked={value === option}
          className={`variable-option ${option}${value === option ? " on" : ""}`} onClick={() => onChange(option)}>
          <Icon />
          <span><strong>{label}</strong><small>{hint}</small></span>
        </button>
      ))}
    </div>
  );
}
