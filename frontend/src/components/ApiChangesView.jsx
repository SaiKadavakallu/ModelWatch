import { useEffect, useState } from "react";
import { getParamChanges } from "../services/api";

const SEVERITIES = ["All", "Breaking", "Warning", "Info"];

export default function ApiChangesView() {
    const [severity, setSeverity] = useState("All");
    const [changes, setChanges] = useState([]);
    const [selected, setSelected] = useState(null);

    const load = () =>
        getParamChanges(severity).then((d) => {
            const list = d.changes || [];
            setChanges(list);
            setSelected(list[0] || null);
        });

    useEffect(() => { load(); }, [severity]);

    return (
        <div className="page-stack page-viewport">
            <div className="page-header-row">
                <div>
                    <h1>API Changes</h1>
                    <p className="muted-subtitle">Detected from Azure OpenAPI specs</p>
                </div>
            </div>

            <div className="filter-pills">
                {SEVERITIES.map((s) => (
                    <button
                        key={s}
                        className={`filter-pill ${severity === s ? "active" : ""}`}
                        onClick={() => setSeverity(s)}
                    >
                        {s === "All" ? "All severities" : s}
                    </button>
                ))}
            </div>

            <div className="panel-card fill-panel api-changes-table-panel">
                <div className="scroll-area">
                    <table className="clean-table sticky-table">
                        <thead>
                            <tr>
                                <th>Detected</th>
                                <th>Parameter</th>
                                <th>Change</th>
                                <th>Severity</th>
                            </tr>
                        </thead>
                        <tbody>
                            {changes.length === 0 ? (
                                <tr>
                                    <td colSpan={4} className="muted-subtitle">
                                        No parameter changes detected yet.
                                    </td>
                                </tr>
                            ) : (
                                changes.map((c) => (
                                    <tr key={c.id} onClick={() => setSelected(c)} style={{ cursor: "pointer" }}>
                                        <td>{c.detected_at}</td>
                                        <td><code>{c.parameter}</code></td>
                                        <td>{c.change}</td>
                                        <td>
                                            <span className={`pill pill-${c.severity === "Breaking" ? "red" : c.severity === "Warning" ? "amber" : "green"}`}>
                                                {c.severity}
                                            </span>
                                        </td>
                                    </tr>
                                ))
                            )}
                        </tbody>
                    </table>
                </div>
            </div>

            {selected && (
                <div className="diff-split">
                    <div className="diff-box diff-old">
                        <strong>Earlier API version ({selected.previous_version})</strong>
                        <pre>{JSON.stringify(selected.previous_snippet, null, 2)}</pre>
                    </div>
                    <div className="diff-box diff-new">
                        <strong>Latest API version ({selected.latest_version})</strong>
                        <pre>{JSON.stringify(selected.latest_snippet, null, 2)}</pre>
                    </div>
                </div>
            )}
        </div>
    );
}
