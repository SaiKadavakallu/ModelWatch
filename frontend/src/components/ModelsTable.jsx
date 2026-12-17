
import { useRef, useState } from "react";
import {
    AlertTriangle,
    CheckCircle2,
    Clock,
    XCircle,
    Search,
} from "lucide-react";
import { compareAzureModels } from "../services/api";
import ModelComparisonDialog from "./ModelComparisonDialog";
import { capitalizeFirst } from "../utils/format";

export default function ModelsTable({ models = [] }) {
    const [selected, setSelected] = useState(null);
    const [comparison, setComparison] = useState(null);
    const [comparisonError, setComparisonError] = useState("");
    const [comparisonLoading, setComparisonLoading] = useState(false);
    const comparisonRequest = useRef(0);

    const closeComparison = () => {
        comparisonRequest.current += 1;
        setSelected(null);
        setComparison(null);
        setComparisonError("");
    };

    const handleCompare = async (model, replacement, confirmedMatches) => {
        const requestId = comparisonRequest.current + 1;
        comparisonRequest.current = requestId;
        setSelected({
            original: model.model_id,
            replacement,
            provider: model.provider || "",
        });
        setComparison(null);
        setComparisonError("");
        setComparisonLoading(true);

        try {
            const result = await compareAzureModels({
                original: {
                    provider: model.provider || "",
                    model_id: model.model_id
                },
                replacement: {
                    provider: model.provider || "",
                    model_id: replacement
                },
                confirmedMatches,
            });
            if (comparisonRequest.current === requestId) {
                setComparison(result);
            }
        } catch (error) {
            if (comparisonRequest.current === requestId) {
                setComparisonError(
                    error.message || "Unable to compare the selected models."
                );
            }
        } finally {
            if (comparisonRequest.current === requestId) {
                setComparisonLoading(false);
            }
        }
    };

    const getRiskClass = (risk) => {
        const classes = {
            Critical: "risk-critical",
            High: "risk-high",
            Medium: "risk-medium",
            Low: "risk-low",
            Withdrawn: "risk-withdrawn",
            Unknown: "risk-unknown"
        };

        return classes[risk] || "risk-unknown";
    };

    const getRiskIcon = (risk) => {
        const icons = {
            Critical: AlertTriangle,
            High: AlertTriangle,
            Medium: Clock,
            Low: CheckCircle2,
            Withdrawn: XCircle,
            Unknown: Clock
        };

        return icons[risk] || Clock;
    };

    return (
        <section className="models-section">

            <div className="section-heading models-heading">
                <div className="models-heading-copy">
                    <span className="section-label">MODEL INVENTORY</span>
                    <h2>Matched Deprecated Models</h2>
                    <p>
                        Azure models from your Excel inventory
                        with deprecation records in the feed.
                    </p>
                </div>

                <div className="model-count">
                    {models.length} Records
                </div>
            </div>

            {models.length === 0 ? (
                <div className="empty-state">
                    <Search size={34} />

                    <h3>No matching deprecation records</h3>

                    <p>
                        No models from the uploaded inventory
                        were found in the deprecation feed.
                    </p>
                </div>
            ) : (
                <div className="models-table-wrapper table-scroll-region">
                    <table className="models-table">
                        <caption className="visually-hidden">
                            Azure models matched to deprecation notices
                        </caption>
                        <thead>
                            <tr>
                                <th>MODEL ID</th>
                                <th>PROJECT NAME</th>
                                <th>SHUTDOWN DATE</th>
                                <th>REPLACEMENT</th>
                                <th>DAYS LEFT</th>
                                <th>RISK</th>
                            </tr>
                        </thead>

                        <tbody>
                            {models.map((model, index) => {
                                const RiskIcon = getRiskIcon(model.risk);
                                const replacements = Array.isArray(model.replacement_models)
                                    ? model.replacement_models
                                    : model.replacement_models
                                        ? [model.replacement_models]
                                        : [];

                                return (
                                    <tr key={`${model.model_id}-${index}`}>
                                        <td>
                                            <strong className="model-name">
                                                {model.model_id}
                                            </strong>
                                        </td>

                                        <td>
                                            {capitalizeFirst(model.project_name) || "—"}
                                        </td>

                                        <td>
                                            {model.shutdown_date || "Not specified"}
                                        </td>

                                        <td>
                                            {replacements.length > 0 ? (
                                                <div className="replacement-list">
                                                    {replacements.map((replacement, replacementIndex) => (
                                                        <button
                                                            type="button"
                                                            className="replacement-link"
                                                            key={`${replacement}-${replacementIndex}`}
                                                            onClick={() => handleCompare(model, replacement)}
                                                        >
                                                            {replacement}
                                                        </button>
                                                    ))}
                                                </div>
                                            ) : "—"}
                                        </td>

                                        <td>
                                            {model.days_remaining == null
                                                ? "—"
                                                : model.days_remaining < 0
                                                    ? <span className="days-passed">Passed</span>
                                                    : `${model.days_remaining} days`}
                                        </td>

                                        <td>
                                            <span
                                                className={`risk-badge ${getRiskClass(model.risk)}`}
                                            >
                                                <RiskIcon size={14} />
                                                {model.risk || "Unknown"}
                                            </span>
                                        </td>

                                    </tr>
                                );
                            })}
                        </tbody>
                    </table>

                </div>
            )}

            {selected && (
                <ModelComparisonDialog
                    selected={selected}
                    loading={comparisonLoading}
                    error={comparisonError}
                    result={comparison}
                    onClose={closeComparison}
                />
            )}
        </section>
    );
}
