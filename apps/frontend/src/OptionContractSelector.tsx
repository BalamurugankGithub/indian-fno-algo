import { useState } from "react";

type SelectedContract = {
  instrument_id: string;
  trading_symbol: string;
  underlying_symbol: string;
  expiry_date: string;
  strike_price: string;
  option_type: string;
  lot_size: number;
  tick_size: string;
};
type SelectionResponse = {
  selection_method: string;
  underlying: string;
  option_type: string;
  moneyness: string;
  spot_price: string;
  expiry_date: string;
  strike_distance: string;
  strike_distance_pct: string;
  max_distance_pct: string;
  candidate_count: number;
  selected_contract: SelectedContract;
  limitations: string[];
};

async function api<T>(path: string, init: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try { const parsed = JSON.parse(body); message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed); } catch { /* keep response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}

export default function OptionContractSelector() {
  const [underlying, setUnderlying] = useState("NIFTY");
  const [optionType, setOptionType] = useState("CE");
  const [spotPrice, setSpotPrice] = useState("");
  const [expiryDate, setExpiryDate] = useState("");
  const [moneyness, setMoneyness] = useState("ATM");
  const [maxDistance, setMaxDistance] = useState("5");
  const [result, setResult] = useState<SelectionResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function selectContract() {
    if (!spotPrice || Number(spotPrice) <= 0) {
      setError("Enter a positive underlying spot price.");
      return;
    }
    setLoading(true); setError(""); setResult(null);
    try {
      const payload: Record<string, string> = {
        underlying, option_type: optionType, spot_price: spotPrice,
        moneyness, max_distance_pct: maxDistance,
      };
      if (expiryDate) payload.expiry_date = expiryDate;
      const selected = await api<SelectionResponse>("/api/v1/contracts/select-option", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      setResult(selected);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to select an option contract.");
    } finally { setLoading(false); }
  }

  return (
    <section className="panel option-selector-panel">
      <div className="panel-heading signal-heading">
        <div><span className="eyebrow">CANONICAL DERIVATIVE UNIVERSE</span><h2>Option contract selector</h2></div>
        <span className="muted tiny">Deterministic · no order execution</span>
      </div>
      <p className="muted small signal-intro">Choose a canonical NIFTY or BANKNIFTY option by expiry, moneyness and strike distance. The spot price is entered manually; this tool does not fetch live quotes.</p>
      <div className="option-selector-controls">
        <label>Underlying<select value={underlying} onChange={e => setUnderlying(e.target.value)}><option value="NIFTY">NIFTY 50</option><option value="BANKNIFTY">BANKNIFTY</option></select></label>
        <label>Option side<select value={optionType} onChange={e => setOptionType(e.target.value)}><option value="CE">Call (CE)</option><option value="PE">Put (PE)</option></select></label>
        <label>Spot price<input inputMode="decimal" value={spotPrice} onChange={e => setSpotPrice(e.target.value)} placeholder="Enter underlying spot" /></label>
        <label>Expiry date (optional)<input type="date" value={expiryDate} onChange={e => setExpiryDate(e.target.value)} /></label>
        <label>Moneyness<select value={moneyness} onChange={e => setMoneyness(e.target.value)}><option value="ATM">At the money</option><option value="ITM">In the money</option><option value="OTM">Out of the money</option></select></label>
        <label>Max strike distance (%)<input type="number" min="0.1" max="20" step="0.1" value={maxDistance} onChange={e => setMaxDistance(e.target.value)} /></label>
        <button className="refresh-button" onClick={() => void selectContract()} disabled={loading || !spotPrice}>{loading ? "Selecting…" : "Select option contract"}</button>
      </div>
      {error && <div className="notice paper-error" role="alert">{error}</div>}
      {result && <>
        <div className="option-selected-card">
          <div><span className="eyebrow">SELECTED CANONICAL CONTRACT</span><h3>{result.selected_contract.trading_symbol}</h3><p className="muted tiny">{result.selected_contract.instrument_id}</p></div>
          <div className="option-selected-grid">
            <div><span className="eyebrow">STRIKE</span><strong>{Number(result.selected_contract.strike_price).toLocaleString("en-IN")}</strong></div>
            <div><span className="eyebrow">EXPIRY</span><strong>{result.expiry_date}</strong></div>
            <div><span className="eyebrow">LOT SIZE</span><strong>{result.selected_contract.lot_size}</strong></div>
            <div><span className="eyebrow">DISTANCE</span><strong>{Number(result.strike_distance_pct).toFixed(2)}%</strong></div>
          </div>
          <p className="muted tiny">Method: {result.selection_method.replace(/_/g, " ")} · {result.candidate_count} eligible candidate(s) · Spot used: {Number(result.spot_price).toLocaleString("en-IN")}</p>
        </div>
        <ul className="option-limitations">{result.limitations.map(item => <li key={item}>{item}</li>)}</ul>
      </>}
      <p className="paper-safety"><strong>Safety:</strong> This is a contract filter, not a trading recommendation. It does not assess Greeks, implied volatility, spread, liquidity or live spot freshness.</p>
    </section>
  );
}
