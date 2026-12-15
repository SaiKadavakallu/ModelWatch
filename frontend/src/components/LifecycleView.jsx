import { useEffect, useRef, useState } from "react";
import { compareAzureModels, getLifecycleModels } from "../services/api";
import ModelComparisonDialog from "./ModelComparisonDialog";

const FILTERS = ["All", "Retiring", "Unsupported"];

export default function LifecycleView() {
    const [filter, setFilter] = useState("All");
    const [models, setModels] = useState([]);
    const [selected, setSelected] = useState(null);
    const [comparison, setComparison] = useState(null);
    const [comparisonError, setComparisonError] = useState("");
    const [comparisonLoading, setComparisonLoading] = useState(false);
    const comparisonRequest = useRef(0);

    useEffect(() => {
        getLifecycleModels(filter).then((d) => setModels(d.models || []));
    }, [filter]);

    const closeComparison = () => {
        comparisonRequest.current += 1;
        setSelected(null);
        setComparison(null);
        setComparisonError("");
    };

    const parseSuccessors = (raw) => {
        if (!raw || raw === "—") return [];
        return raw
            .split(",")
            .map((s) => s.trim())
            .filter((s) => s && s !== "—");
    };

    const handleCompare = async (row, successorId) => {
        const cleanSuccessor = (successorId || "").trim();
        if (!cleanSuccessor || cleanSuccessor === "—") return;

        const [sucProvider, sucModel] = cleanSuccessor.includes("/")
            ? cleanSuccessor.split("/", 2)
            : [row.provider || "", cleanSuccessor];

        const requestId = comparisonRequest.current + 1;
        comparisonRequest.current = requestId;
        setSelected({
            original: row.model,
            replacement: cleanSuccessor,
        });
        setComparison(null);
        setComparisonError("");
        setComparisonLoading(true);

        try {
            const result = await compareAzureModels({
                original: {
                    provider: row.provider || "",
                    model_id: row.model,
                },
                replacement: {
                    provider: sucProvider,
                    model_id: sucModel,
                },
            });
            if (comparisonRequest.current === requestId) {
                setComparison(result);
            }
        } catch (err) {
            if (comparisonRequest.current === requestId) {
                setComparisonError(err.message || "Unable to compare the selected models.");
            }
        } finally {
            if (comparisonRequest.current === requestId) {
                setComparisonLoading(false);
            }
        }
    };

    return (
        <div className="page-stack page-viewport">
            <div>
                <h1>Lifecycle</h1>
                <p className="muted-subtitle">Official dates matched to your inventory · click a successor to compare</p>
            </div>

            <div className="filter-pills">
                {FILTERS.map((f) => (
                    <button
                        key={f}
                        className={`filter-pill ${filter === f ? "active" : ""}`}
                        onClick={() => setFilter(f)}
                    >
                        {f}
                    </button>
                ))}
            </div>

            <div className="panel-card fill-panel">
                <div className="scroll-area lifecycle-table-scroll">
                    <table className="clean-table sticky-table lifecycle-table">
                        <thead>
                            <tr>
                                <th>Model</th>
                                <th>Provider</th>
                                <th>Version</th>
                                <th>Deprecated</th>
                                <th>Retires</th>
                                <th>Deployments</th>
                                <th>Successor</th>
                            </tr>
                        </thead>
                        <tbody>
                            {models.map((m, i) => {
                                const successors = parseSuccessors(m.successor);
                                const hasSuccessor = successors.length > 0;
                                return (
                                    <tr key={i}>
                                        <td>{m.model}</td>
                                        <td>
                                            {m.provider
                                                ? `${m.provider.charAt(0).toUpperCase()}${m.provider.slice(1)}`
                                                : "—"}
                                        </td>
                                        <td>{m.version}</td>
                                        <td>{m.deprecated}</td>
                                        <td>
                                            <span className={`pill ${m.retires_in_days != null && m.retires_in_days <= 45 ? "pill-red" : "pill-amber"}`}>
                                                {m.retires}{m.retires_in_days != null ? ` · ${m.retires_in_days} days` : ""}
                                            </span>
                                        </td>
                                        <td>
                                            <span
                                                className="deployment-count"
                                                title={`Projects: ${(m.projects || []).join(", ") || "No project names available"}`}
                                                aria-label={`${m.deployments} deployments. Projects: ${(m.projects || []).join(", ") || "No project names available"}`}
                                                tabIndex={0}
                                            >
                                                {m.deployments}
                                            </span>
                                        </td>
                                        <td>
                                            {hasSuccessor ? (
                                                <div className="replacement-list">
                                                    {successors.map((suc) => (
                                                        <button
                                                            key={suc}
                                                            type="button"
                                                            className="replacement-link"
                                                            onClick={(e) => {
                                                                e.stopPropagation();
                                                                handleCompare(m, suc);
                                                            }}
                                                        >
                                                            {suc}
                                                        </button>
                                                    ))}
                                                </div>
                                            ) : "—"}
                                        </td>
                                    </tr>
                                );
                            })}
                        </tbody>
                    </table>
                </div>
            </div>

            {selected && (
                <ModelComparisonDialog
                    selected={selected}
                    loading={comparisonLoading}
                    error={comparisonError}
                    result={comparison}
                    onClose={closeComparison}
                />
            )}
        </div>
    );
}