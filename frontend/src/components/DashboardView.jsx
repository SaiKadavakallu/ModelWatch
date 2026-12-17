import { useEffect, useState } from "react";
import { getDashboardSummary } from "../services/api";
import { capitalizeFirst } from "../utils/format";

const DEFAULT_FILTERS = {
    project: "all",
    provider: "all",
    lifecycleStatus: "all",
    retirementWindow: "all",
};

const RETIREMENT_WINDOW_LABELS = {
    already_retired: "Already Retired",
    next_30: "Next 30 Days",
    next_60: "Next 60 Days",
    next_90: "Next 90 Days",
    more_than_90: "More Than 90 Days",
};

function readInitialFiltersFromUrl() {
    if (typeof window === "undefined") return DEFAULT_FILTERS;
    const params = new URLSearchParams(window.location.search);
    const rawWindow = (params.get("retirement_window") || "all").trim();
    const rawStatus = (params.get("lifecycle_status") || "all").trim();
    return {
        project: (params.get("project") || "all").trim() || "all",
        provider: (params.get("provider") || "all").trim() || "all",
        lifecycleStatus: ["Retiring", "Unsupported"].includes(rawStatus)
            ? rawStatus
            : "all",
        retirementWindow: RETIREMENT_WINDOW_LABELS[rawWindow] ? rawWindow : "all",
    };
}

function syncFiltersToUrl(filters) {
    if (typeof window === "undefined") return;
    const params = new URLSearchParams(window.location.search);
    const entries = [
        ["project", filters.project],
        ["provider", filters.provider],
        ["lifecycle_status", filters.lifecycleStatus],
        ["retirement_window", filters.retirementWindow],
    ];
    for (const [key, val] of entries) {
        if (val && val !== "all") {
            params.set(key, val);
        } else {
            params.delete(key);
        }
    }
    const qs = params.toString();
    const nextUrl = `${window.location.pathname}${qs ? `?${qs}` : ""}${window.location.hash || ""}`;
    window.history.replaceState(null, "", nextUrl);
}

export default function DashboardView({ onNavigate }) {
    const [data, setData] = useState(null);
    const [loadedKey, setLoadedKey] = useState("");
    const [error, setError] = useState("");
    const [filters, setFilters] = useState(readInitialFiltersFromUrl);

    const requestKey = JSON.stringify(filters);
    const loading = loadedKey !== requestKey;

    useEffect(() => {
        syncFiltersToUrl(filters);
        let active = true;
        getDashboardSummary({
            project: filters.project,
            provider: filters.provider,
            lifecycleStatus: filters.lifecycleStatus,
            retirementWindow: filters.retirementWindow,
        })
            .then((res) => {
                if (active) {
                    setData(res);
                    setError("");
                    setLoadedKey(requestKey);
                }
            })
            .catch((e) => {
                if (active) {
                    setError(e.message);
                    setLoadedKey(requestKey);
                }
            });
        return () => {
            active = false;
        };
    }, [filters, requestKey]);

    const updateFilter = (key, value) => {
        setFilters((prev) => ({ ...prev, [key]: value }));
    };

    const handleClearAll = () => {
        setFilters(DEFAULT_FILTERS);
    };

    if (error && !data) return <div className="global-error">{error}</div>;
    if (!data) return <div className="loading-panel">Loading dashboard...</div>;

    const { kpis, upcoming_retirements, filter_options, last_sync } = data;
    const projects = filter_options?.projects || [];
    const providers = [];
    const seenProviderKeys = new Set();
    for (const rawProv of filter_options?.providers || []) {
        const trimmed = (rawProv || "").trim();
        const key = trimmed.toLowerCase();
        if (!trimmed || seenProviderKeys.has(key)) continue;
        seenProviderKeys.add(key);
        providers.push(trimmed);
    }
    const selectedProvider =
        filters.provider === "all"
            ? "all"
            : providers.find((p) => p.toLowerCase() === filters.provider.toLowerCase()) || filters.provider;
    const lifecycleStatuses = filter_options?.lifecycle_statuses || ["Retiring", "Unsupported"];
    const retirementWindows = filter_options?.retirement_windows || [
        { value: "already_retired", label: "Already Retired" },
        { value: "next_30", label: "Next 30 Days" },
        { value: "next_60", label: "Next 60 Days" },
        { value: "next_90", label: "Next 90 Days" },
        { value: "more_than_90", label: "More Than 90 Days" },
    ];

    const activeFilterChips = [
        filters.project !== "all" && { key: "project", label: `Project: ${capitalizeFirst(filters.project)}` },
        filters.provider !== "all" && { key: "provider", label: `Provider: ${capitalizeFirst(filters.provider)}` },
        filters.lifecycleStatus !== "all" && { key: "lifecycleStatus", label: `Lifecycle: ${filters.lifecycleStatus}` },
        filters.retirementWindow !== "all" && {
            key: "retirementWindow",
            label: `Window: ${RETIREMENT_WINDOW_LABELS[filters.retirementWindow] || filters.retirementWindow}`,
        },
    ].filter(Boolean);
    const hasActiveFilters = activeFilterChips.length > 0;

    return (
        <div className="page-stack page-viewport dashboard-page">
            <div className="page-header-row">
                <div>
                    <h1>Dashboard</h1>
                    <p className="muted-subtitle">
                        Inventory data · last sync {last_sync}
                        {loading ? " · updating..." : ""}
                    </p>
                </div>
                <button className="primary-btn" onClick={() => onNavigate("inventory")}>
                    Upload inventory (.xlsx)
                </button>
            </div>

            {error && <div className="global-error">{error}</div>}

            <section className="panel-card dashboard-filter-bar" aria-label="Global dashboard filters">
                <div className="dashboard-filter-controls">
                    <label className="filter-field">
                        <span>Project</span>
                        <select
                            className="days-select filter-select"
                            aria-label="Filter by project"
                            value={filters.project}
                            onChange={(e) => updateFilter("project", e.target.value)}
                        >
                            <option value="all">All Projects</option>
                            {projects.map((p) => (
                                <option key={p} value={p}>{capitalizeFirst(p)}</option>
                            ))}
                        </select>
                    </label>

                    <label className="filter-field">
                        <span>Provider</span>
                        <select
                            className="days-select filter-select"
                            aria-label="Filter by provider"
                            value={selectedProvider}
                            onChange={(e) => updateFilter("provider", e.target.value)}
                        >
                            <option value="all">All Providers</option>
                            {providers.map((prov) => (
                                <option key={prov} value={prov}>{capitalizeFirst(prov)}</option>
                            ))}
                        </select>
                    </label>

                    <label className="filter-field">
                        <span>Lifecycle status</span>
                        <select
                            className="days-select filter-select"
                            aria-label="Filter by lifecycle status"
                            value={filters.lifecycleStatus}
                            onChange={(e) => updateFilter("lifecycleStatus", e.target.value)}
                        >
                            <option value="all">All Statuses</option>
                            {lifecycleStatuses.map((statusLabel) => (
                                <option key={statusLabel} value={statusLabel}>{statusLabel}</option>
                            ))}
                        </select>
                    </label>

                    <label className="filter-field">
                        <span>Retirement window</span>
                        <select
                            className="days-select filter-select"
                            aria-label="Filter by retirement window"
                            value={filters.retirementWindow}
                            onChange={(e) => updateFilter("retirementWindow", e.target.value)}
                        >
                            <option value="all">All Dates</option>
                            {retirementWindows.map((win) => (
                                <option key={win.value} value={win.value}>{win.label}</option>
                            ))}
                        </select>
                    </label>

                    <button
                        type="button"
                        className="clear-filters-btn"
                        disabled={!hasActiveFilters}
                        onClick={handleClearAll}
                    >
                        Clear All
                    </button>
                </div>

                {hasActiveFilters && (
                    <div className="active-filter-strip">
                        <span className="active-filter-heading">Active filters:</span>
                        {activeFilterChips.map((chip) => (
                            <button
                                key={chip.key}
                                type="button"
                                className="active-filter-chip"
                                title={`Clear ${chip.label}`}
                                onClick={() => updateFilter(chip.key, "all")}
                            >
                                <span>{chip.label}</span>
                                <span aria-hidden="true">×</span>
                            </button>
                        ))}
                    </div>
                )}
            </section>

            <div className="kpi-grid-4">
                <div className="kpi-card">
                    <span className="kpi-label">Total deployments</span>
                    <strong className="kpi-value">{kpis.total_deployments ?? 0}</strong>
                    <span className="pill pill-green">Active inventory</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Unique model + version</span>
                    <strong className="kpi-value">{kpis.unique_model_versions ?? 0}</strong>
                    <span className="pill pill-green">Distinct variants</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Projects affected</span>
                    <strong className="kpi-value">{kpis.projects_affected ?? 0}</strong>
                    <span className="pill pill-amber">Lifecycle attention</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Retiring deployments</span>
                    <strong className="kpi-value">{kpis.deprecated_in_use}</strong>
                    <span className="pill pill-red">Action needed</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Unsupported deployments</span>
                    <strong className="kpi-value">{kpis.unsupported_deployments ?? 0}</strong>
                    <span className="pill pill-red">Past retirement</span>
                </div>
                <div className="kpi-card">
                    <span className="kpi-label">Emails sent</span>
                    <strong className="kpi-value">{kpis.automatic_emails_sent ?? 0}</strong>
                    <span className="pill pill-green">Automatic reminders</span>
                </div>
            </div>

            <section className="panel-card fill-panel dashboard-upcoming-panel">
                <h3>Deployments</h3>
                <div className="scroll-area">
                    <table className="clean-table sticky-table">
                        <thead>
                            <tr>
                                <th>Model</th>
                                <th>Version</th>
                                <th>Project</th>
                                <th>Provider</th>
                                <th>Retires in</th>
                                <th>Successor</th>
                                <th>Email status</th>
                            </tr>
                        </thead>
                        <tbody>
                            {upcoming_retirements.length === 0 ? (
                                <tr>
                                    <td colSpan={7} className="muted-subtitle">
                                        {hasActiveFilters
                                            ? "No deployments match the selected dashboard filters."
                                            : "No Deployments found."}
                                    </td>
                                </tr>
                            ) : (
                                upcoming_retirements.map((row, idx) => (
                                    <tr key={idx}>
                                        <td>{row.model}</td>
                                        <td>{row.version}</td>
                                        <td>{capitalizeFirst(row.project)}</td>
                                        <td>{capitalizeFirst(row.provider) || "—"}</td>
                                        <td>
                                            <span className={`pill ${row.retires_in_days <= 45 ? "pill-red" : row.retires_in_days <= 90 ? "pill-amber" : "pill-green"}`}>
                                                {row.retires_in_days} days
                                            </span>
                                        </td>
                                        <td>{row.successor}</td>
                                        <td>
                                            <span className={`pill ${row.email_sent ? "pill-green" : "pill-neutral"}`}>
                                                {row.email_sent ? "Sent" : "Not sent"}
                                            </span>
                                        </td>
                                    </tr>
                                ))
                            )}
                        </tbody>
                    </table>
                </div>
            </section>
        </div>
    );
}