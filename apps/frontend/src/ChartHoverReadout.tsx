import type { ChartBar, ChartMode } from "./chartTypes";

type Props = { instrumentLabel: string; exchange: string; mode: ChartMode; bar: ChartBar | null; currencySymbol?: string };

const fmt = (value: number | undefined, digits = 2) =>
  value === undefined || !Number.isFinite(value) ? "—" :
    value.toLocaleString("en-IN", { minimumFractionDigits: digits, maximumFractionDigits: digits });

export default function ChartHoverReadout({ instrumentLabel, exchange, mode, bar, currencySymbol = "₹" }: Props) {
  const time = bar
    ? new Date(bar.timestamp).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", dateStyle: "medium", timeStyle: "medium" }) + " IST"
    : "Move crosshair over the graph";
  return <div className="chart-hover-readout">
    <strong>{instrumentLabel} · {exchange}</strong><span>{time}</span>
    {mode === "line"
      ? <span className="hover-exact-value">VALUE <b>{currencySymbol}{fmt(bar?.close)}</b></span>
      : <><span>O <b>{fmt(bar?.open)}</b></span><span>H <b>{fmt(bar?.high)}</b></span><span>L <b>{fmt(bar?.low)}</b></span><span>C <b>{fmt(bar?.close)}</b></span><span>Vol <b>{fmt(bar?.volume, 0)}</b></span></>}
  </div>;
}
