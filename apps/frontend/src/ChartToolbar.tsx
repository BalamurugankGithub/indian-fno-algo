import type { ChartInstrumentConfig, ChartMode, ChartRange, ChartEngineTheme } from "./chartTypes";

type Props = {
  config: ChartInstrumentConfig;
  mode: ChartMode;
  interval: string;
  range: ChartRange;
  theme: ChartEngineTheme;
  placement: "top" | "bottom";
  onModeChange: () => void;
  onIntervalChange: (value: string) => void;
  onRangeChange: (value: ChartRange) => void;
  onZoom: (factor: number) => void;
  onFit: () => void;
  onAutoScale: () => void;
  onLatest: () => void;
  onFullscreen: () => void;
};

export default function ChartToolbar({
  config, mode, interval, range, theme, placement, onModeChange, onIntervalChange,
  onRangeChange, onZoom, onFit, onAutoScale, onLatest, onFullscreen,
}: Props) {
  if (placement === "bottom") {
    return <div className={`index-chart-toolbar range-toolbar ${mode === "candles" ? "terminal-range-toolbar-placeholder" : ""}`}>
      {mode === "line" && <div className="chart-control-group"><span>DATE RANGE</span>{config.supportedRanges.map(value => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => onRangeChange(value)}>{value}</button>)}</div>}
    </div>;
  }
  return <div className="index-chart-toolbar">
    <div className="chart-control-group">
      {config.supportedModes.includes("line") && config.supportedModes.includes("candles") &&
        <button className={mode === "candles" ? "chart-chip active" : "chart-chip"} onClick={onModeChange}>{mode === "line" ? "Switch to Terminal" : "Switch to Line Graph"}</button>}
    </div>
    {mode === "candles" && <>
      <div className="chart-control-group"><span>TIMEFRAME</span>{config.supportedIntervals.map(value => <button key={value} className={interval === value ? "chart-chip active" : "chart-chip"} onClick={() => onIntervalChange(value)}>{value.toUpperCase()}</button>)}</div>
      <div className="chart-control-group terminal-range-controls"><span>DATE RANGE</span>{config.supportedRanges.map(value => <button key={value} className={range === value ? "chart-chip active" : "chart-chip"} onClick={() => onRangeChange(value)}>{value}</button>)}</div>
    </>}
    <div className="chart-control-group"><span>ZOOM</span><button className="chart-chip" onClick={() => onZoom(0.7)} aria-label="Zoom in">＋ Zoom in</button><button className="chart-chip" onClick={() => onZoom(1.4)} aria-label="Zoom out">－ Zoom out</button><button className="chart-chip" onClick={onFit}>Fit / Reset</button></div>
    {mode === "candles" && <div className="chart-control-group"><span>DISPLAY</span><span className="chart-theme-label">APP THEME · {theme.toUpperCase()}</span><button className="chart-chip" onClick={onAutoScale}>Auto scale</button><button className="chart-chip" onClick={onLatest}>Latest</button><button className="chart-chip" onClick={onFullscreen}>Toggle full screen</button></div>}
  </div>;
}
