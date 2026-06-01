import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  Building2,
  Clock,
  Play,
  Plus,
  RefreshCw,
  Send,
  X
} from "lucide-react";
import {
  cancelWatch,
  createCompany,
  createWatch,
  getWatchResults,
  listCompanies,
  listWatches,
  testTelegram
} from "./api";

const emptyCompany = {
  name: "",
  ticker: "",
  default_press_release_url: ""
};

const emptyWatch = {
  company_id: "",
  press_release_url: "",
  start_at: "",
  end_at: "",
  expected_revenue: "",
  revenue_unit: "million",
  revenue_currency: "USD",
  expected_non_gaap_eps: "",
  custom_metric_keywords: "",
  poll_interval_seconds: 2
};

function App() {
  const [companies, setCompanies] = useState([]);
  const [watches, setWatches] = useState([]);
  const [companyForm, setCompanyForm] = useState(emptyCompany);
  const [watchForm, setWatchForm] = useState(defaultWatchTimes());
  const [selectedWatchId, setSelectedWatchId] = useState(null);
  const [selectedResults, setSelectedResults] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  const selectedCompany = useMemo(
    () => companies.find((company) => String(company.id) === String(watchForm.company_id)),
    [companies, watchForm.company_id]
  );

  async function refresh() {
    const [companyData, watchData] = await Promise.all([listCompanies(), listWatches()]);
    setCompanies(companyData);
    setWatches(watchData);
  }

  useEffect(() => {
    refresh().catch((err) => setError(err.message));
    const timer = window.setInterval(() => {
      refresh().catch(() => {});
    }, 5000);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    if (selectedCompany?.default_press_release_url && !watchForm.press_release_url) {
      setWatchForm((current) => ({
        ...current,
        press_release_url: selectedCompany.default_press_release_url
      }));
    }
  }, [selectedCompany, watchForm.press_release_url]);

  async function submitCompany(event) {
    event.preventDefault();
    await run(async () => {
      await createCompany(companyForm);
      setCompanyForm(emptyCompany);
      setNotice("Company saved.");
      await refresh();
    });
  }

  async function submitWatch(event) {
    event.preventDefault();
    await run(async () => {
      await createWatch({
        ...watchForm,
        poll_interval_seconds: Number(watchForm.poll_interval_seconds || 2)
      });
      setWatchForm(defaultWatchTimes());
      setNotice("Watch scheduled.");
      await refresh();
    });
  }

  async function run(action) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function loadResults(id) {
    setSelectedWatchId(id);
    await run(async () => {
      setSelectedResults(await getWatchResults(id));
    });
  }

  const activeCount = watches.filter((watch) => ["scheduled", "running"].includes(watch.status)).length;
  const alertCount = watches.reduce((sum, watch) => sum + (watch.alerts?.length || 0), 0);

  return (
    <main className="shell">
      <header className="topbar">
        <div>
          <h1>Earnings Release Monitor</h1>
          <p>Local watch runner for fast earnings-release detection and Telegram alerts.</p>
        </div>
        <button className="iconButton" onClick={() => run(refresh)} disabled={busy} title="Refresh">
          <RefreshCw size={18} />
        </button>
      </header>

      <section className="metrics" aria-label="Monitor overview">
        <Metric icon={<Building2 size={18} />} label="Companies" value={companies.length} />
        <Metric icon={<Activity size={18} />} label="Active watches" value={activeCount} />
        <Metric icon={<Clock size={18} />} label="Total watches" value={watches.length} />
        <Metric icon={<Send size={18} />} label="Alerts" value={alertCount} />
      </section>

      {(notice || error) && (
        <div className={error ? "banner error" : "banner"}>{error || notice}</div>
      )}

      <section className="workspace">
        <form className="panel" onSubmit={submitCompany}>
          <div className="panelHeader">
            <Building2 size={18} />
            <h2>Company</h2>
          </div>
          <label>
            Name
            <input
              required
              value={companyForm.name}
              onChange={(event) => setCompanyForm({ ...companyForm, name: event.target.value })}
            />
          </label>
          <label>
            Ticker
            <input
              value={companyForm.ticker}
              onChange={(event) =>
                setCompanyForm({ ...companyForm, ticker: event.target.value.toUpperCase() })
              }
            />
          </label>
          <label>
            Press-release listing URL
            <input
              type="url"
              value={companyForm.default_press_release_url}
              onChange={(event) =>
                setCompanyForm({
                  ...companyForm,
                  default_press_release_url: event.target.value
                })
              }
            />
          </label>
          <button className="primary" disabled={busy}>
            <Plus size={17} />
            Save company
          </button>
        </form>

        <form className="panel wide" onSubmit={submitWatch}>
          <div className="panelHeader">
            <Play size={18} />
            <h2>Schedule Watch</h2>
          </div>
          <div className="gridTwo">
            <label>
              Company
              <select
                required
                value={watchForm.company_id}
                onChange={(event) =>
                  setWatchForm({
                    ...watchForm,
                    company_id: event.target.value,
                    press_release_url: ""
                  })
                }
              >
                <option value="">Select company</option>
                {companies.map((company) => (
                  <option key={company.id} value={company.id}>
                    {company.name} {company.ticker ? `(${company.ticker})` : ""}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Poll interval
              <input
                type="number"
                min="1"
                max="30"
                value={watchForm.poll_interval_seconds}
                onChange={(event) =>
                  setWatchForm({ ...watchForm, poll_interval_seconds: event.target.value })
                }
              />
            </label>
          </div>
          <label>
            Press-release listing URL
            <input
              required
              type="url"
              value={watchForm.press_release_url}
              onChange={(event) =>
                setWatchForm({ ...watchForm, press_release_url: event.target.value })
              }
            />
          </label>
          <div className="gridTwo">
            <label>
              Start
              <input
                required
                type="datetime-local"
                value={watchForm.start_at}
                onChange={(event) => setWatchForm({ ...watchForm, start_at: event.target.value })}
              />
            </label>
            <label>
              End
              <input
                required
                type="datetime-local"
                value={watchForm.end_at}
                onChange={(event) => setWatchForm({ ...watchForm, end_at: event.target.value })}
              />
            </label>
          </div>
          <div className="gridThree">
            <label>
              Expected revenue
              <input
                required
                inputMode="decimal"
                value={watchForm.expected_revenue}
                onChange={(event) =>
                  setWatchForm({ ...watchForm, expected_revenue: event.target.value })
                }
              />
            </label>
            <label>
              Unit
              <select
                value={watchForm.revenue_unit}
                onChange={(event) =>
                  setWatchForm({ ...watchForm, revenue_unit: event.target.value })
                }
              >
                <option value="million">Million</option>
                <option value="billion">Billion</option>
                <option value="thousand">Thousand</option>
                <option value="actual">Actual</option>
              </select>
            </label>
            <label>
              Currency
              <input
                value={watchForm.revenue_currency}
                onChange={(event) =>
                  setWatchForm({
                    ...watchForm,
                    revenue_currency: event.target.value.toUpperCase()
                  })
                }
              />
            </label>
          </div>
          <div className="gridTwo">
            <label>
              Expected non-GAAP diluted EPS
              <input
                required
                inputMode="decimal"
                value={watchForm.expected_non_gaap_eps}
                onChange={(event) =>
                  setWatchForm({ ...watchForm, expected_non_gaap_eps: event.target.value })
                }
              />
            </label>
            <label>
              Custom metric keywords
              <input
                value={watchForm.custom_metric_keywords}
                onChange={(event) =>
                  setWatchForm({ ...watchForm, custom_metric_keywords: event.target.value })
                }
              />
            </label>
          </div>
          <button className="primary" disabled={busy || companies.length === 0}>
            <Play size={17} />
            Schedule watch
          </button>
        </form>
      </section>

      <section className="tablePanel">
        <div className="sectionHeader">
          <h2>Watches</h2>
          <button className="secondary" onClick={() => run(testTelegram)} disabled={busy}>
            <Send size={16} />
            Test Telegram
          </button>
        </div>
        <div className="tableWrap">
          <table>
            <thead>
              <tr>
                <th>Company</th>
                <th>Window</th>
                <th>Consensus</th>
                <th>Status</th>
                <th>Checked</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {watches.map((watch) => (
                <tr key={watch.id} className={selectedWatchId === watch.id ? "selected" : ""}>
                  <td>{watch.company?.name}</td>
                  <td>
                    {formatDate(watch.start_at)}
                    <span>to {formatDate(watch.end_at)}</span>
                  </td>
                  <td>
                    {watch.revenue_currency} {watch.expected_revenue} {watch.revenue_unit}
                    <span>EPS {watch.expected_non_gaap_eps}</span>
                  </td>
                  <td>
                    <StatusPill status={watch.status} />
                    {watch.last_error && <span className="rowError">{watch.last_error}</span>}
                  </td>
                  <td>{watch.last_checked_at ? formatDate(watch.last_checked_at) : "-"}</td>
                  <td className="actions">
                    <button className="small" onClick={() => loadResults(watch.id)}>
                      Results
                    </button>
                    {["scheduled", "running"].includes(watch.status) && (
                      <button
                        className="danger"
                        title="Cancel watch"
                        onClick={() => run(async () => {
                          await cancelWatch(watch.id);
                          await refresh();
                        })}
                      >
                        <X size={15} />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {selectedResults && (
        <section className="tablePanel">
          <div className="sectionHeader">
            <h2>Results</h2>
            <span>{selectedResults.watch.company?.name}</span>
          </div>
          <div className="resultsGrid">
            {selectedResults.candidates.map((candidate) => (
              <article className="resultItem" key={candidate.id}>
                <div>
                  <strong>{candidate.title || candidate.url}</strong>
                  <a href={candidate.url} target="_blank" rel="noreferrer">
                    {candidate.url}
                  </a>
                </div>
                <StatusPill status={candidate.status} />
                {candidate.extraction_result && (
                  <dl>
                    <div>
                      <dt>Revenue</dt>
                      <dd>{candidate.extraction_result.actual_revenue_millions ?? "n/a"} million</dd>
                    </div>
                    <div>
                      <dt>EPS</dt>
                      <dd>{candidate.extraction_result.actual_non_gaap_diluted_eps ?? "n/a"}</dd>
                    </div>
                    <div>
                      <dt>Confidence</dt>
                      <dd>{Math.round(candidate.extraction_result.confidence * 100)}%</dd>
                    </div>
                  </dl>
                )}
              </article>
            ))}
          </div>
        </section>
      )}
    </main>
  );
}

function Metric({ icon, label, value }) {
  return (
    <div className="metric">
      {icon}
      <span>{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

function StatusPill({ status }) {
  return <span className={`status ${status}`}>{status}</span>;
}

function defaultWatchTimes() {
  const start = new Date(Date.now() + 2 * 60 * 1000);
  const end = new Date(start.getTime() + 5 * 60 * 1000);
  return {
    ...emptyWatch,
    start_at: toInputDate(start),
    end_at: toInputDate(end)
  };
}

function toInputDate(date) {
  const offset = date.getTimezoneOffset();
  const local = new Date(date.getTime() - offset * 60 * 1000);
  return local.toISOString().slice(0, 16);
}

function formatDate(value) {
  if (!value) return "-";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit"
  }).format(new Date(value));
}

export default App;
