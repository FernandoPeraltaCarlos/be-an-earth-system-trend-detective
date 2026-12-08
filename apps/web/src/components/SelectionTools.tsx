import type { PanelConfig } from "@/lib/comparison";

type Mode = PanelConfig["mode"];

const TOOLS: { mode: Mode; label: string; hint: string; icon: React.ReactNode }[] = [
  {
    mode: "point", label: "Point", hint: "Click the map to pick a point",
    icon: <path d="M12 21s-6-5.6-6-11a6 6 0 1 1 12 0c0 5.4-6 11-6 11Zm0-8.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z" />,
  },
  {
    mode: "bbox", label: "Rectangle", hint: "Drag on the map to draw a rectangle",
    icon: <><rect x="4" y="6" width="16" height="12" rx="1" fill="none" strokeWidth="2" stroke="currentColor" />
      <circle cx="4" cy="6" r="2" /><circle cx="20" cy="18" r="2" /></>,
  },
  {
    mode: "polygon", label: "Polygon", hint: "Click vertices on the map; click the first one to close",
    icon: <><path d="M5 9 12 4l7 5-2.5 9h-9Z" fill="none" strokeWidth="2" stroke="currentColor" strokeLinejoin="round" />
      <circle cx="5" cy="9" r="1.8" /><circle cx="12" cy="4" r="1.8" /><circle cx="19" cy="9" r="1.8" />
      <circle cx="16.5" cy="18" r="1.8" /><circle cx="7.5" cy="18" r="1.8" /></>,
  },
  {
    mode: "region", label: "State / municipality", hint: "Click a boundary on the map or use the menus",
    icon: <><path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2Z" fill="none" strokeWidth="2" stroke="currentColor" strokeLinejoin="round" />
      <path d="M9 4v14M15 6v14" strokeWidth="1.5" stroke="currentColor" strokeDasharray="2 2" /></>,
  },
];

export default function SelectionTools({ mode, onMode }: { mode: Mode; onMode: (mode: Mode) => void }) {
  const active = TOOLS.find(tool => tool.mode === mode);
  return (
    <div className="selection-tools">
      <div className="tool-buttons" role="group" aria-label="Selection tool">
        {TOOLS.map(tool => (
          <button key={tool.mode} type="button" className={`tool-button${tool.mode === mode ? " active" : ""}`}
            aria-pressed={tool.mode === mode} aria-label={tool.label} title={`${tool.label}: ${tool.hint}`}
            onClick={() => onMode(tool.mode)}>
            <svg viewBox="0 0 24 24" width="22" height="22" fill="currentColor" aria-hidden="true">{tool.icon}</svg>
            <span>{tool.label}</span>
          </button>
        ))}
      </div>
      {active && <p className="muted tool-hint">{active.hint}.</p>}
    </div>
  );
}
