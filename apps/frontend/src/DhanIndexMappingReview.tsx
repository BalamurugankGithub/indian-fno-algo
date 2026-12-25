import { useEffect, useMemo, useState } from "react";

type ImportRecord = {
  import_id: string;
  provider_id: string;
  source_label: string;
  source_uri: string | null;
  imported_at: string;
  status: string;
  total_rows: number;
};
type ImportList = { count: number; imports: ImportRecord[] };
type Candidate = {
  row_number: number;
  exchange_segment: string;
  provider_security_id: string;
  trading_symbol: string;
  underlying_symbol: string | null;
  candidate_instrument_id: string;
};
type CandidateResponse = {
  import_id: string;
  source_label: string;
  source_uri: string | null;
  status: string;
  index_candidates: Candidate[];
};
type ReviewResponse = {
  status: string;
  approved_rows: Array<{ row_number: number; instrument_id: string; provider_security_id: string; action: string }>;
  verification_method: string;
  trust_status: string;
  feed_status?: string;
  feed_start_requested?: boolean;
  feed_start_error?: string;
};

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, init);
  const body = await response.text();
  if (!response.ok) {
    let message = body || `HTTP ${response.status}`;
    try {
      const parsed = JSON.parse(body);
      message = typeof parsed.detail === "string" ? parsed.detail : JSON.stringify(parsed.detail ?? parsed);
    } catch { /* keep response text */ }
    throw new Error(message);
  }
  return body ? JSON.parse(body) as T : {} as T;
}

const targets = [
  { id: "NSE:NIFTY:INDEX", label: "NIFTY 50" },
  { id: "NSE:BANKNIFTY:INDEX", label: "NIFTY BANK" },
];

export default function DhanIndexMappingReview() {
  const [imports, setImports] = useState<ImportRecord[]>([]);
  const [importId, setImportId] = useState("");
  const [data, setData] = useState<CandidateResponse | null>(null);
  const [selectedRows, setSelectedRows] = useState<Record<string, string>>({});
  const [reviewToken, setReviewToken] = useState("");
  const [reviewedBy, setReviewedBy] = useState("");
  const [rationale, setRationale] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ReviewResponse | null>(null);

  useEffect(() => {
    let active = true;
    void api<ImportList>("/api/v1/provider-instrument-masters?provider_id=DHAN&limit=20")
      .then(response => {
        if (!active) return;
        setImports(response.imports);
        setImportId(response.imports[0]?.import_id ?? "");
      })
      .catch(err => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load Dhan imports");
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  useEffect(() => {
    if (!importId) { setData(null); return; }
    let active = true;
    setData(null);
    setSelectedRows({});
    setResult(null);
    setError("");
    void api<CandidateResponse>(`/api/v1/provider-instrument-masters/${importId}/index-candidates`)
      .then(response => {
        if (!active) return;
        setData(response);
        const defaults: Record<string, string> = {};
        for (const target of targets) {
          const matches = response.index_candidates.filter(row => row.candidate_instrument_id === target.id);
          if (matches.length === 1) defaults[target.id] = String(matches[0].row_number);
        }
        setSelectedRows(defaults);
      })
      .catch(err => {
        if (active) setError(err instanceof Error ? err.message : "Unable to load index candidates");
      });
    return () => { active = false; };
  }, [importId]);

  const candidateGroups = useMemo(() => Object.fromEntries(
    targets.map(target => [
      target.id,
      data?.index_candidates.filter(row => row.candidate_instrument_id === target.id) ?? [],
    ])
  ), [data]);

  const selections = targets.flatMap(target => {
    const rowNumber = selectedRows[target.id];
    return rowNumber ? [{ row_number: Number(rowNumber), instrument_id: target.id }] : [];
  });
  const ready = selections.length === targets.length && Boolean(reviewToken.trim()) &&
    Boolean(reviewedBy.trim()) && rationale.trim().length >= 10 && acknowledged;

  async function verify() {
    if (!ready || !importId) return;
    setSaving(true);
    setError("");
    setResult(null);
    try {
      const response = await api<ReviewResponse>(
        `/api/v1/provider-instrument-masters/${importId}/verify-index-mappings`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "x-review-token": reviewToken,
            "x-reviewed-by": reviewedBy,
          },
          body: JSON.stringify({
            selections,
            rationale,
            acknowledge_unsigned_source: acknowledged,
          }),
        }
      );
      setResult(response);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Index mapping verification failed");
    } finally {
      setSaving(false);
    }
  }

  return <section className="terminal-panel index-review-panel">
    <div className="index-review-heading">
      <div><span className="eyebrow">DHAN · OPERATOR REVIEW</span><h2>Verify index security IDs</h2></div>
      <span className="feed-state"><i />AUDITED APPROVAL</span>
    </div>
    <p className="muted small">Select the Dhan master rows that identify NIFTY 50 and NIFTY BANK. Only exact known index-name aliases are offered. Approval creates audited mappings; it never places an order.</p>
    {error && <div className="notice" role="alert">{error}</div>}
    {loading && <div className="muted small">Loading staged Dhan imports…</div>}
    {!loading && !imports.length && <div className="notice">No staged Dhan instrument-master imports were found.</div>}
    {!!imports.length && <>
      <div className="index-review-form-row">
        <label>Staged Dhan import
          <select value={importId} onChange={event => setImportId(event.target.value)}>
            {imports.map(item => <option key={item.import_id} value={item.import_id}>{item.source_label} · {new Date(item.imported_at).toLocaleString("en-IN")} · {item.status}</option>)}
          </select>
        </label>
        <div className="index-import-meta"><span>Rows</span><strong>{imports.find(item => item.import_id === importId)?.total_rows.toLocaleString("en-IN") ?? "—"}</strong></div>
        <div className="index-import-meta"><span>Source</span><strong>{data?.source_uri ? "Official Dhan HTTPS" : "—"}</strong></div>
      </div>
      {data && <div className="index-review-targets">
        {targets.map(target => {
          const rows = candidateGroups[target.id] ?? [];
          return <label key={target.id}>{target.label} canonical mapping
            <select value={selectedRows[target.id] ?? ""} onChange={event => setSelectedRows(current => ({ ...current, [target.id]: event.target.value }))}>
              <option value="">Select a matching Dhan row</option>
              {rows.map(row => <option key={row.row_number} value={row.row_number}>Row {row.row_number} · {row.trading_symbol} · Security ID {row.provider_security_id}</option>)}
            </select>
            <span className="muted tiny">{rows.length} exact-name candidate(s)</span>
          </label>;
        })}
      </div>}
      <div className="index-review-form-row">
        <label>Reviewer name<input value={reviewedBy} onChange={event => setReviewedBy(event.target.value)} placeholder="Your operator ID" maxLength={120} /></label>
        <label>Review token<input type="password" value={reviewToken} onChange={event => setReviewToken(event.target.value)} placeholder="INSTRUMENT_MASTER_REVIEW_TOKEN" autoComplete="off" /></label>
      </div>
      <label className="index-review-rationale">Review rationale
        <textarea value={rationale} onChange={event => setRationale(event.target.value)} placeholder="Explain how you checked the official Dhan index rows against the canonical index names." rows={2} maxLength={1000} />
      </label>
      <label className="index-review-ack"><input type="checkbox" checked={acknowledged} onChange={event => setAcknowledged(event.target.checked)} /> I acknowledge that the official HTTPS source is unsigned and I have manually reviewed both index identifiers.</label>
      <div className="index-review-actions">
        <button className="refresh-button" onClick={() => void verify()} disabled={!ready || saving}>{saving ? "Verifying…" : "Verify selected index mappings"}</button>
        <span className="muted tiny">Both NIFTY and BANKNIFTY must be selected. The backend review token must also be configured in the trading-engine environment.</span>
      </div>
    </>}
    {result && <div className="index-review-success">
      <strong>Index mappings verified</strong>
      <span>{result.approved_rows.map(row => `${row.instrument_id} → ${row.provider_security_id}`).join(" · ")}</span>
      <p>Live feed status: <strong>{result.feed_status ?? "UNKNOWN"}</strong>{result.feed_start_error ? ` · startup error: ${result.feed_start_error}` : ""}. The feed retries automatically after approval when auto-start is enabled.</p>
    </div>}
  </section>;
}
