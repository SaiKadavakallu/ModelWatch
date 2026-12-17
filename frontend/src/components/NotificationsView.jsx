import { useEffect, useRef, useState } from "react";
import { getNotificationLogs, previewNotification, sendDueNotifications, sendNotification } from "../services/api";
import { capitalizeFirst } from "../utils/format";

const THRESHOLDS = [90, 60, 30, 14, 7];
const EMAIL_HEADINGS = new Set(["Models Going to Deprecate"]);

function renderEmailPreviewBody(body) {
    const lines = (body || "").split("\n");
    const rendered = [];

    for (let i = 0; i < lines.length; i += 1) {
        const line = lines[i];
        if (EMAIL_HEADINGS.has(line)) {
            if (i + 1 < lines.length && /^-+$/.test(lines[i + 1])) {
                i += 1;
            }
            rendered.push(
                <div key={`h-${i}`} className="email-section-heading">
                    <strong>{line}</strong>
                </div>
            );
        } else {
            rendered.push(
                <div key={`l-${i}`} className="email-body-line">
                    {line || "\u00A0"}
                </div>
            );
        }
    }

    return rendered;
}

export default function NotificationsView() {
    const [nextDigest, setNextDigest] = useState([]);
    const [logs, setLogs] = useState([]);
    const [selectedProject, setSelectedProject] = useState("");
    const [preview, setPreview] = useState(null);
    const [rules, setRules] = useState({
        days_window: 60,
    });
    const [statusMsg, setStatusMsg] = useState("");
    const [error, setError] = useState("");
    const [sending, setSending] = useState(false);
    const [previewHeight, setPreviewHeight] = useState(null);
    const previewCardRef = useRef(null);

    const loadDigestAndPreview = async (projectOverride = selectedProject, activeRules = rules) => {
        const data = await getNotificationLogs(activeRules.days_window);
        const digest = data.next_digest || [];
        setNextDigest(digest);
        setLogs(data.logs || []);

        const targetProject = projectOverride || digest[0]?.project;
        if (targetProject) {
            setSelectedProject(targetProject);
            const p = await previewNotification(targetProject, activeRules);
            setPreview(p);
        }
    };

    useEffect(() => {
        let active = true;
        getNotificationLogs(60)
            .then(async (data) => {
                if (!active) return;
                const digest = data.next_digest || [];
                setNextDigest(digest);
                setLogs(data.logs || []);
                const targetProject = digest[0]?.project;
                if (targetProject) {
                    setSelectedProject(targetProject);
                    const p = await previewNotification(targetProject, {
                        days_window: 60,
                    });
                    if (active) setPreview(p);
                }
            })
            .catch((e) => {
                if (active) setError(e.message);
            });
        return () => {
            active = false;
        };
    }, []);

    useEffect(() => {
        const el = previewCardRef.current;
        if (!el || !preview) {
            setPreviewHeight(null);
            return undefined;
        }
        const updateHeight = () => {
            if (window.innerWidth <= 900) {
                setPreviewHeight(null);
                return;
            }
            const nextHeight = Math.ceil(el.getBoundingClientRect().height);
            setPreviewHeight((prev) => (prev === nextHeight ? prev : nextHeight));
        };
        updateHeight();
        const observer = new ResizeObserver(updateHeight);
        observer.observe(el);
        window.addEventListener("resize", updateHeight);
        return () => {
            observer.disconnect();
            window.removeEventListener("resize", updateHeight);
        };
    }, [preview]);

    const handleSelectProject = async (project) => {
        setError("");
        setStatusMsg("");
        setSelectedProject(project);
        try {
            const p = await previewNotification(project, rules);
            setPreview(p);
        } catch (err) {
            setError(err.message);
        }
    };

    const handleRuleChange = async (patch) => {
        const updated = { ...rules, ...patch };
        setRules(updated);
        setError("");
        try {
            await loadDigestAndPreview(selectedProject, updated);
        } catch (err) {
            setError(err.message);
        }
    };

    const handleSend = async () => {
        if (!preview) return;
        setSending(true);
        setError("");
        setStatusMsg("");
        try {
            const res = await sendNotification({
                project: preview.project,
                to_name: preview.to_name,
                to_email: preview.to_email,
                subject: preview.subject,
                body: preview.body,
                html_body: preview.html_body,
            });
            setStatusMsg(`Notification ${res.status} (${res.delivery_mode} mode) to ${preview.to_email}.`);
            const data = await getNotificationLogs(rules.days_window);
            setNextDigest(data.next_digest || []);
            setLogs(data.logs || []);
        } catch (err) {
            setError(err.message);
        } finally {
            setSending(false);
        }
    };

    const handleSendAllDue = async () => {
        setSending(true);
        setError("");
        setStatusMsg("");
        try {
            const res = await sendDueNotifications(rules);
            setStatusMsg(
                `Sent ${res.sent_count} email(s) to representatives (${res.skipped_count} skipped, ${res.failed_count} failed).`
            );
            const data = await getNotificationLogs(rules.days_window);
            setNextDigest(data.next_digest || []);
            setLogs(data.logs || []);
        } catch (err) {
            setError(err.message);
        } finally {
            setSending(false);
        }
    };

    return (
        <div className="page-stack">
            <div>
                <h1>Notifications</h1>
                <p className="muted-subtitle">Digest per representative · only retiring/deprecated models &amp; parameter changes</p>
            </div>

            {error && <div className="global-error">{error}</div>}
            {statusMsg && <div className="guide-tip-box">{statusMsg}</div>}

            <div className="two-col-split notification-split">
                <div
                    className="page-stack notification-left-column"
                    style={previewHeight ? { height: `${previewHeight}px` } : undefined}
                >
                    <section className="panel-card">
                        <h3>Rules</h3>
                        <p className="muted-subtitle">Include models retiring within</p>
                        <div className="filter-pills" style={{ margin: "10px 0 0" }}>
                            {THRESHOLDS.map((d) => (
                                <button
                                    key={d}
                                    type="button"
                                    className={`rule-threshold-btn ${rules.days_window === d ? "active" : ""}`}
                                    onClick={() => handleRuleChange({ days_window: d })}
                                >
                                    {d} d
                                </button>
                            ))}
                        </div>
                    </section>

                    <section className="panel-card notification-digest-panel">
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, marginBottom: 8 }}>
                            <h3 style={{ margin: 0 }}>Next digest</h3>
                            <button
                                type="button"
                                className="primary-btn"
                                onClick={handleSendAllDue}
                                disabled={sending || nextDigest.length === 0}
                            >
                                {sending ? "Sending..." : `Send all due (${rules.days_window}d)`}
                            </button>
                        </div>
                        <div className="notification-scroll-region">
                            <table className="clean-table sticky-table">
                                <thead>
                                    <tr>
                                        <th>Representative</th>
                                        <th>Project</th>
                                        <th>Items</th>
                                        <th>Status</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {nextDigest.map((row) => (
                                        <tr
                                            key={row.project}
                                            className={selectedProject === row.project ? "selected-row" : ""}
                                            onClick={() => handleSelectProject(row.project)}
                                            style={{ cursor: "pointer" }}
                                        >
                                            <td>{row.representative}</td>
                                            <td>{capitalizeFirst(row.project)}</td>
                                            <td>{row.items}</td>
                                            <td>
                                                <span className={`pill ${row.status === "Email missing" ? "pill-red" : "pill-green"}`}>
                                                    {row.status}
                                                </span>
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    </section>
                </div>

                <section ref={previewCardRef} className="panel-card notification-preview-panel">
                    <h3>Email preview</h3>
                    {preview ? (
                        <div className="email-preview-box">
                            <div>
                                <p style={{ display: "flex", alignItems: "center", gap: 8 }}>
                                    <strong>To:</strong>
                                    <input
                                        type="email"
                                        value={preview.to_email}
                                        onChange={(e) => setPreview({ ...preview, to_email: e.target.value })}
                                        style={{ flex: 1, padding: "6px 10px", border: "1px solid var(--line)", borderRadius: 8 }}
                                        placeholder="Enter representative email (or add Rep Email in Excel)"
                                    />
                                </p>
                                <p><strong>Subject:</strong> {preview.subject}</p>
                                <div className="email-body-pre">{renderEmailPreviewBody(preview.body)}</div>
                            </div>
                            <div style={{ display: "flex", gap: 10, marginTop: 14 }}>
                                <button type="button" className="filter-pill" onClick={() => handleSend()} disabled={sending}>
                                    Send test to me
                                </button>
                                <button type="button" className="primary-btn" onClick={() => handleSend()} disabled={sending}>
                                    {sending ? "Sending..." : "Approve & send"}
                                </button>
                            </div>
                        </div>
                    ) : (
                        <p className="muted-subtitle">Upload an inventory to preview project digests.</p>
                    )}
                </section>
            </div>

            {logs.length > 0 && (
                <section className="panel-card">
                    <h3>Notification log</h3>
                    <div className="notification-scroll-region">
                        <table className="clean-table sticky-table">
                            <thead>
                                <tr>
                                    <th>Sent at</th>
                                    <th>Project</th>
                                    <th>Recipient</th>
                                    <th>Subject</th>
                                    <th>Mode</th>
                                    <th>Status</th>
                                </tr>
                            </thead>
                            <tbody>
                                {logs.map((l) => (
                                    <tr key={l.id}>
                                        <td>{l.sent_at}</td>
                                        <td>{capitalizeFirst(l.project)}</td>
                                        <td>{l.recipient_email}</td>
                                        <td>{l.subject}</td>
                                        <td>{l.delivery_mode}</td>
                                        <td><span className="pill pill-green">{l.status}</span></td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    </div>
                </section>
            )}
        </div>
    );
}
