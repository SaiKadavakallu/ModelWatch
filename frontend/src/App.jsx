// import { useState } from "react";

// import FileUpload from "./components/FileUpload";
// import ResultsSummary from "./components/ResultsSummary";
// import ModelsTable from "./components/ModelsTable";
// import { uploadAzureExcel } from "./services/api";

// import {
//     Activity,
//     AlertCircle,
//     ArrowUpRight,
//     Cloud,
//     FileSpreadsheet,
//     Layers3,
//     RefreshCw,
//     ShieldCheck,
//     Zap
// } from "lucide-react";

// import "./App.css";

// export default function App() {
//     const [results, setResults] = useState(null);
//     const [loading, setLoading] = useState(false);
//     const [error, setError] = useState("");

//     const handleUpload = async (file) => {
//         setLoading(true);
//         setError("");
//         setResults(null);

//         try {
//             const data = await uploadAzureExcel(file);
//             setResults(data);
//         } catch (err) {
//             setError(
//                 err.message || "Unable to process your Excel file."
//             );
//         } finally {
//             setLoading(false);
//         }
//     };

//     const handleReset = () => {
//         setResults(null);
//         setError("");
//     };

//     return (
//         <div className="app-container" id="top">
//             <aside className="sidebar">
//                 <a className="brand" href="#top" aria-label="AzureWatch home">
//                     <span className="brand-icon" aria-hidden="true">
//                         <Cloud size={23} />
//                     </span>
//                     <span className="brand-copy">
//                         <strong>AzureWatch</strong>
//                         <span>LIFECYCLE MONITOR</span>
//                     </span>
//                 </a>

//                 <div className="sidebar-label">WORKSPACE</div>
//                 <nav className="sidebar-nav" aria-label="Workspace">
//                     <a className="nav-item active" href="#top" aria-current="page">
//                         <Activity size={19} />
//                         <span>Model monitoring</span>
//                     </a>
//                 </nav>

//                 <div className="sidebar-footer">
//                     <div className="sidebar-footer-icon" aria-hidden="true">
//                         <ShieldCheck size={18} />
//                     </div>
//                     <div className="sidebar-footer-copy">
//                         <strong>Built for clarity</strong>
//                         <span>Model lifecycle, at a glance</span>
//                     </div>
//                 </div>
//             </aside>

//             <main className="main-content">
//                 <header className="topbar">
//                     <div className="breadcrumb">
//                         <span>Workspace</span>
//                         <span className="breadcrumb-divider">/</span>
//                         <strong>Model monitoring</strong>
//                     </div>
//                     <div className="topbar-right">
//                         <a
//                             className="environment-tag"
//                             href="https://deprecations.info/v1/feed.json"
//                             target="_blank"
//                             rel="noopener noreferrer"
//                         >
//                             <span className="online-dot" />
//                             Azure deprecation feed
//                             <ArrowUpRight size={14} />
//                         </a>
//                     </div>
//                 </header>

//                 <div className="dashboard-content">
//                     <section className="page-heading">
//                         <div className="page-heading-copy">
//                             <span className="page-eyebrow">
//                                 <span className="eyebrow-dot" />
//                                 AZURE MODEL LIFECYCLE
//                             </span>
//                             <h1>Stay ahead of model sunsets.</h1>
//                             <p>
//                                 Match your Azure inventory against announced
//                                 deprecations, then focus on what needs attention.
//                             </p>
//                             <div className="hero-details" aria-label="Analysis details">
//                                 <span><FileSpreadsheet size={15} /> XLSX inventory</span>
//                                 <span><Zap size={15} /> 10 MB maximum</span>
//                                 <span><ShieldCheck size={15} /> No account required</span>
//                             </div>
//                         </div>
//                         {results && (
//                             <button
//                                 type="button"
//                                 className="reset-button"
//                                 onClick={handleReset}
//                             >
//                                 <RefreshCw size={16} />
//                                 Start new analysis
//                             </button>
//                         )}
//                     </section>

//                     {!results && !loading && (
//                         <div className="analysis-grid">
//                             <FileUpload
//                                 onUpload={handleUpload}
//                                 loading={loading}
//                             />
//                             <aside className="workflow-card" aria-label="How analysis works">
//                                 <div className="workflow-heading">
//                                     <div className="workflow-heading-icon">
//                                         <Layers3 size={18} />
//                                     </div>
//                                     <div>
//                                         <span className="section-label">YOUR WORKFLOW</span>
//                                         <h2>From inventory to action</h2>
//                                     </div>
//                                 </div>
//                                 <div className="workflow-steps">
//                                     <div className="workflow-step">
//                                         <span className="workflow-step-number">01</span>
//                                         <div>
//                                             <strong>Upload your inventory</strong>
//                                             <p>Choose your Azure Services spreadsheet.</p>
//                                         </div>
//                                     </div>
//                                     <div className="workflow-step">
//                                         <span className="workflow-step-number">02</span>
//                                         <div>
//                                             <strong>Match against the feed</strong>
//                                             <p>Model IDs are checked against Azure notices.</p>
//                                         </div>
//                                     </div>
//                                     <div className="workflow-step">
//                                         <span className="workflow-step-number">03</span>
//                                         <div>
//                                             <strong>Prioritize what matters</strong>
//                                             <p>See risk levels, dates, and suggested replacements.</p>
//                                         </div>
//                                     </div>
//                                 </div>
//                                 <div className="workflow-note">
//                                     <ShieldCheck size={17} />
//                                     <span>Your spreadsheet is used only to run this analysis.</span>
//                                 </div>
//                             </aside>
//                         </div>
//                     )}

//                     {error && (
//                         <div className="global-error" role="alert">
//                             <AlertCircle size={19} />
//                             <span>{error}</span>
//                         </div>
//                     )}

//                     {loading && (
//                         <div className="loading-panel" role="status" aria-live="polite">
//                             <div className="loading-spinner" />
//                             <h3>Analyzing Azure models...</h3>
//                             <p>
//                                 Reading Excel inventory and checking
//                                 deprecation records.
//                             </p>
//                         </div>
//                     )}

//                     {results && !loading && (
//                         <div className="analysis-results" id="results">
//                             <div className="results-heading">
//                                 <div>
//                                     <span className="page-eyebrow results-eyebrow">
//                                         <span className="eyebrow-dot" />
//                                         ANALYSIS COMPLETE
//                                     </span>
//                                     <h2>Your lifecycle overview</h2>
//                                     <p>
//                                         Here’s what surfaced in your inventory.
//                                     </p>
//                                 </div>
//                             </div>
//                             <ResultsSummary results={results} />
//                             <ModelsTable models={results.matched_models} />
//                         </div>
//                     )}

//                     <footer className="dashboard-footer">
//                         <span>
//                             AzureWatch <span className="footer-divider">·</span>{" "}
//                             Model Lifecycle Monitoring
//                         </span>
//                         <a
//                             href="https://deprecations.info/"
//                             target="_blank"
//                             rel="noopener noreferrer"
//                         >
//                             Data sourced from deprecations.info
//                             <ArrowUpRight size={13} />
//                         </a>
//                     </footer>
//                 </div>
//             </main>
//         </div>
//     );
// }
import { useState } from "react";
import {
    Activity,
    Bell,
    Clock,
    Database,
    GitCompare,
    LayoutDashboard,
    LogOut,
    PanelLeftClose,
    PanelLeftOpen,
    Sliders,
} from "lucide-react";
import DashboardView from "./components/DashboardView";
import InventoryView from "./components/InventoryView";
import LifecycleView from "./components/LifecycleView";
import ApiChangesView from "./components/ApiChangesView";
import ParameterGuideView from "./components/ParameterGuideView";
import NotificationsView from "./components/NotificationsView";
import LoginView from "./components/LoginView";
import "./App.css";

const AUTH_STORAGE_KEY = "mlm_auth_session";

function loadStoredSession() {
    try {
        const raw = localStorage.getItem(AUTH_STORAGE_KEY);
        if (!raw) return null;
        const parsed = JSON.parse(raw);
        if (parsed?.token && parsed?.user?.email) {
            return parsed;
        }
    } catch {
        // Ignore malformed localStorage data
    }
    return null;
}

const NAV_ITEMS = [
    { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
    { id: "inventory", label: "Inventory", icon: Database },
    { id: "lifecycle", label: "Lifecycle", icon: Clock },
    { id: "api-changes", label: "API Changes", icon: GitCompare },
    { id: "parameter-guide", label: "Parameter Guide", icon: Sliders },
    { id: "notifications", label: "Notifications", icon: Bell },
];

export default function App() {
    const [session, setSession] = useState(loadStoredSession);
    const [activeSection, setActiveSection] = useState("inventory");
    const [sidebarCollapsed, setSidebarCollapsed] = useState(false);

    const handleLogin = (authData) => {
        localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(authData));
        setSession(authData);
        setActiveSection("inventory");
    };

    const handleLogout = () => {
        localStorage.removeItem(AUTH_STORAGE_KEY);
        setSession(null);
        setActiveSection("inventory");
    };

    if (!session) {
        return <LoginView onLogin={handleLogin} />;
    }

    const activeItem = NAV_ITEMS.find((item) => item.id === activeSection);

    return (
        <div className="app-container" id="top">
            <aside className={`sidebar ${sidebarCollapsed ? "collapsed" : ""}`}>
                <div className="sidebar-header">
                    <div className="brand-title">
                        <span className="app-logo app-logo-sm" aria-hidden="true">
                            <Activity size={16} strokeWidth={2.3} />
                        </span>
                        {!sidebarCollapsed && (
                            <div className="brand-copy">
                                <strong>ModelWatch</strong>
                                <span>Model Lifecycle</span>
                            </div>
                        )}
                    </div>
                    <button
                        type="button"
                        className="sidebar-collapse-btn"
                        onClick={() => setSidebarCollapsed((prev) => !prev)}
                        aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                        title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
                    >
                        {sidebarCollapsed ? (
                            <PanelLeftOpen size={15} />
                        ) : (
                            <PanelLeftClose size={15} />
                        )}
                    </button>
                </div>

                <nav className="sidebar-nav" aria-label="Workspace">
                    {NAV_ITEMS.map((item) => {
                        const Icon = item.icon;
                        return (
                            <button
                                key={item.id}
                                type="button"
                                className={`nav-item ${activeSection === item.id ? "active" : ""}`}
                                onClick={() => setActiveSection(item.id)}
                                title={sidebarCollapsed ? item.label : undefined}
                            >
                                <Icon size={17} className="nav-item-icon" aria-hidden="true" />
                                {!sidebarCollapsed && <span>{item.label}</span>}
                            </button>
                        );
                    })}
                </nav>

                <div className="sidebar-user-footer">
                    {!sidebarCollapsed && (
                        <div className="sidebar-user-email" title={session.user.email}>
                            {session.user.email}
                        </div>
                    )}
                    <button
                        type="button"
                        className="logout-button"
                        onClick={handleLogout}
                        title={sidebarCollapsed ? `Sign out (${session.user.email})` : undefined}
                    >
                        <LogOut size={15} aria-hidden="true" />
                        {!sidebarCollapsed && <span>Sign out</span>}
                    </button>
                </div>
            </aside>

            <main className="main-content">
                <header className="workspace-topbar">
                    <div className="workspace-breadcrumb">
                        <span>ModelWatch</span>
                        <span className="breadcrumb-sep">/</span>
                        <strong>{activeItem?.label}</strong>
                    </div>
                    <div className="workspace-status-pill">
                        <span className="status-pulse" aria-hidden="true" />
                        <span>Lifecycle monitor active</span>
                    </div>
                </header>
                <div className="dashboard-content view-stage" key={activeSection}>
                    {activeSection === "dashboard" && (
                        <DashboardView onNavigate={setActiveSection} />
                    )}
                    {activeSection === "inventory" && <InventoryView />}
                    {activeSection === "lifecycle" && <LifecycleView />}
                    {activeSection === "api-changes" && <ApiChangesView />}
                    {activeSection === "parameter-guide" && <ParameterGuideView />}
                    {activeSection === "notifications" && <NotificationsView />}
                </div>
            </main>
        </div>
    );
}