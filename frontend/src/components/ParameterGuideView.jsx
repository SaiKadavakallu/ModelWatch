import { useEffect, useState } from "react";
import { getParameterGuidance } from "../services/api";

export default function ParameterGuideView() {
    const [params, setParams] = useState([]);
    const [selectedName, setSelectedName] = useState("temperature");

    useEffect(() => {
        getParameterGuidance().then((d) => {
            const list = d.parameters || [];
            setParams(list);
            if (list.length > 0) setSelectedName(list[0].name);
        });
    }, []);

    const active = params.find((p) => p.name === selectedName);

    return (
        <div className="page-stack page-viewport">
            <div>
                <h1>Parameter Guide</h1>
                <p className="muted-subtitle">What each parameter does and the values we suggest</p>
            </div>

            <div className="guide-layout guide-layout-fill">
                <div className="panel-card guide-sidebar-list">
                    {params.map((p) => (
                        <button
                            key={p.name}
                            type="button"
                            className={`guide-param-btn ${p.name === selectedName ? "active" : ""}`}
                            onClick={() => setSelectedName(p.name)}
                        >
                            {p.name}
                        </button>
                    ))}
                </div>

                {active && (
                    <div className="panel-card guide-detail-card">
                        <h2>{active.name}</h2>
                        <p className="muted-subtitle">{active.description}</p>

                        <div className="table-scroll-region" style={{ marginTop: 16 }}>
                            <table className="clean-table">
                                <thead>
                                    <tr>
                                        <th>Type</th>
                                        <th>Range</th>
                                        <th>Default</th>
                                        <th>Reasoning models</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    <tr>
                                        <td>{active.data_type}</td>
                                        <td>{active.range}</td>
                                        <td>{active.default}</td>
                                        <td>
                                            <span className={`pill ${active.reasoning_models === "Supported" ? "pill-green" : "pill-amber"}`}>
                                                {active.reasoning_models}
                                            </span>
                                        </td>
                                    </tr>
                                </tbody>
                            </table>
                        </div>

                        {active.recommended_by_use_case?.length > 0 && (
                            <>
                                <h3 style={{ marginTop: 22 }}>Recommended by use case</h3>
                                <div className="table-scroll-region">
                                    <table className="clean-table">
                                        <thead>
                                            <tr>
                                                <th>Use case</th>
                                                <th>Value</th>
                                                <th>Why</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {active.recommended_by_use_case.map((u) => (
                                                <tr key={u.use_case}>
                                                    <td>{u.use_case}</td>
                                                    <td>{u.value}</td>
                                                    <td>{u.why}</td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                </div>
                            </>
                        )}

                        {active.compatible_models?.length > 0 && (
                            <div style={{ marginTop: 18 }}>
                                <h3>Compatible models in inventory</h3>
                                <div className="filter-pills" style={{ flexWrap: "wrap", marginTop: 8 }}>
                                    {active.compatible_models.map((m) => (
                                        <span key={m} className="pill" style={{ background: "#f1f5f9", color: "#334155" }}>
                                            {m}
                                        </span>
                                    ))}
                                </div>
                            </div>
                        )}

                        {active.tip && <div className="guide-tip-box">{active.tip}</div>}
                    </div>
                )}
            </div>
        </div>
    );
}
