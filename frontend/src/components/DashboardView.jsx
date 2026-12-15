import { useEffect, useState } from "react";
import { getDashboardSummary } from "../services/api";

export default function DashboardView({ onNavigate }) {
    const [data, setData] = useState(null);
    const [error, setError] = useState("");

    useEffect(() => {
        getDashboardSummary().then(setData).catch((e) => setError(e.message));
    }, []);

    if (error) return <div className="global-error">{error}</div>;
    if (!data) return <div className="loading-panel">Loading dashboard...</div>;

    const { kpis, upcoming_retirements, api_parameter_changes, last_sync } = data;

    return (
        <div className="page-stack page-viewport">
            <div className="page-header-row">
                <div>
                    <h1>Dashboard</h1>
                    <p className="muted-subtitle">Inventory data · last sync {last_sync}</p>
                </div>
                <button className="primary-btn" onClick={() => onNavigate("inventory")}>
                    Upload inventory (.xlsx)
                </button>
            </div>

            <div className="kpi-grid-4">
                <div className="kpi-card">
                    <span className="kpi-label">Retiring within 90 days</span>
                    <strong className="kpi-value">{kpis.retiring_within_90_days}</strong>
                    <span className="pill pill-amber">{kpis.retiring_this_month} this month</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Deprecated in use</span>
                    <strong className="kpi-value">{kpis.deprecated_in_use}</strong>
                    <span className="pill pill-red">Action needed</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Breaking API changes</span>
                    <strong className="kpi-value">{kpis.breaking_api_changes}</strong>
                    <span className="pill pill-red">Review specs</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Emails queued</span>
                    <strong className="kpi-value">{kpis.emails_queued}</strong>
                    <span className="pill pill-green">Ready to notify</span>
                </div>
            </div>

            <div className="two-col-split dashboard-split">
                <section className="panel-card fill-panel">
                    <h3>Upcoming retirements</h3>
                    <div className="scroll-area">
                        <table className="clean-table sticky-table">
                            <thead>
                                <tr>
                                    <th>Model</th>
                                    <th>Version</th>
                                    <th>Project</th>
                                    <th>Retires in</th>
                                    <th>Successor</th>
                                </tr>
                            </thead>
                            <tbody>
                                {upcoming_retirements.map((row, idx) => (
                                    <tr key={idx}>
                                        <td>{row.model}</td>
                                        <td>{row.version}</td>
                                        <td>{row.project}</td>
                                        <td>
                                            <span className={`pill ${row.retires_in_days <= 45 ? "pill-red" : row.retires_in_days <= 90 ? "pill-amber" : "pill-green"}`}>
                                                {row.retires_in_days} days
                                            </span>
                                        </td>
                                        <td>{row.successor}</td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>

                <section className="panel-card fill-panel">
                    <h3>API parameter changes</h3>
                    <div className="scroll-area change-feed">
                        {api_parameter_changes.map((c) => (
                            <div key={c.id} className="change-feed-item">
                                <span className={`pill pill-${c.severity === "Breaking" ? "red" : c.severity === "Warning" ? "amber" : "green"}`}>
                                    {c.severity}
                                </span>
                                <div>
                                    <p><code>{c.parameter}</code> — {c.summary}</p>
                                    <div className="change-feed-meta">
                                        <div>
                                            <strong>Models:</strong>{" "}
                                            <span>{(c.affected_models || []).join(", ") || "—"}</span>
                                        </div>
                                        <div>
                                            <strong>Projects:</strong>{" "}
                                            <span>
                                                {c.affected_projects?.length ? c.affected_projects.join(", ") : "None"}{" "}
                                                ({c.affected_deployments} deployments)
                                            </span>
                                        </div>
                                    </div>
                                </div>
                            </div>
                        ))}
                    </div>
                </section>
            </div>
        </div>
    );
}