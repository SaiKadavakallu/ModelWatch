import { useEffect, useRef, useState } from "react";
import { compareAzureModels, deleteLifecycleModels, getLifecycleModels } from "../services/api";
import ModelComparisonDialog from "./ModelComparisonDialog";
import RowDeleteAction from "./RowDeleteAction";
import { capitalizeFirst } from "../utils/format";

const FILTERS = ["All", "Retiring", "Unsupported"];

export default function LifecycleView() {
    const [filter, setFilter] = useState("All");
    const [models, setModels] = useState([]);
    const [error, setError] = useState("");
    const [confirmRowKey, setConfirmRowKey] = useState("");
    const [deletingRowKey, setDeletingRowKey] = useState("");
    const [selected, setSelected] = useState(null);
    const [comparison, setComparison] = useState(null);
    const [comparisonError, setComparisonError] = useState("");
    const [comparisonLoading, setComparisonLoading] = useState(false);
    const comparisonRequest = useRef(0);

    useEffect(() => {
        setConfirmRowKey("");
        setError("");
        getLifecycleModels(filter)
            .then((d) => setModels(d.models || []))
            .catch((err) => setError(err.message || "Unable to load lifecycle models."));
    }, [filter]);

    const getRowKey = (row, idx) =>
        Array.isArray(row.deployment_ids) && row.deployment_ids.length > 0
            ? row.deployment_ids.join(",")
            : `${row.model}-${row.version}-${idx}`;

    const handleDeleteRow = async (row, rowKey) => {
        const ids = Array.isArray(row.deployment_ids) ? row.deployment_ids : [];
        if (ids.length === 0) return;

        setDeletingRowKey(rowKey);
        setError("");
        try {
            await deleteLifecycleModels(ids);
            const refreshed = await getLifecycleModels(filter);
            setModels(refreshed.models || []);
            setConfirmRowKey("");
        } catch (err) {
            setError(err.message || "Unable to delete the selected lifecycle row.");
        } finally {
            setDeletingRowKey("");
        }
    };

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

            {error && <div className="global-error">{error}</div>}

            <div className="panel-card fill-panel">
                <div className="scroll-area lifecycle-table-scroll">
                    <table className="clean-table sticky-table lifecycle-table">
                        <thead>
                            <tr>
                                <th>Model</th>
                                <th>Provider</th>
                                <th>Version</th>
                                <th>Retires</th>
                                <th>Projects</th>
                                <th>Successor</th>
                                <th>Action</th>
                            </tr>
                        </thead>
                        <tbody>
                            {models.length === 0 ? (
                                <tr>
                                    <td colSpan={7} className="muted-subtitle">
                                        No lifecycle models found.
                                    </td>
                                </tr>
                            ) : (
                                models.map((m, i) => {
                                    const successors = parseSuccessors(m.successor);
                                    const hasSuccessor = successors.length > 0;
                                    const rowKey = getRowKey(m, i);
                                    const isConfirming = confirmRowKey === rowKey;
                                    const isDeleting = deletingRowKey === rowKey;
                                    const deploySummary = `${m.deployments || 1} deployment${(m.deployments || 1) === 1 ? "" : "s"}`;
                                    return (
                                        <tr key={rowKey}>
                                            <td>{m.model}</td>
                                            <td>{capitalizeFirst(m.provider) || "—"}</td>
                                            <td>{m.version}</td>
                                            <td>
                                                <span className={`pill ${m.retires_in_days != null && m.retires_in_days <= 45 ? "pill-red" : "pill-amber"}`}>
                                                    {m.retires}{m.retires_in_days != null ? ` · ${m.retires_in_days} days` : ""}
                                                </span>
                                            </td>
                                            <td title={deploySummary}>
                                                {(m.projects || []).map(capitalizeFirst).filter(Boolean).join(", ") || "—"}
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
                                            <td>
                                                <RowDeleteAction
                                                    label={m.model}
                                                    deleteTitle={`Delete ${m.model} (${deploySummary})`}
                                                    confirmTitle={`Confirm delete ${m.model} (${deploySummary})`}
                                                    isConfirming={isConfirming}
                                                    isDeleting={isDeleting}
                                                    disabled={!m.deployment_ids || m.deployment_ids.length === 0}
                                                    onRequestConfirm={() => setConfirmRowKey(rowKey)}
                                                    onConfirm={() => handleDeleteRow(m, rowKey)}
                                                    onCancel={() => setConfirmRowKey("")}
                                                />
                                            </td>
                                        </tr>
                                    );
                                })
                            )}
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