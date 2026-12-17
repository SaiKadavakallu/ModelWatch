import { useEffect } from "react";
import { AlertCircle, X } from "lucide-react";

function formatValue(value) {
    if (value == null) return "Not listed in source metadata";
    if (typeof value === "number") return value.toLocaleString();
    return String(value);
}

function ComparisonMetric({ label, metric, pricing = false, originalName, replacementName }) {
    const format = (side) => {
        if (pricing) {
            const amount = metric[`${side}_per_million_tokens`];
            const raw = metric[side];
            if (amount == null) return "Not listed in source metadata";
            return `$${amount.toLocaleString(undefined, {
                maximumSignificantDigits: 6,
            })} / 1M tokens (source: $${raw} / token)`;
        }
        if (metric[side] == null) return "Not listed in source metadata";
        return formatValue(metric[side]);
    };

    const changeLabels = {
        improvement: "Improvement",
        reduction: "Reduction",
        unchanged: "Unchanged",
        changed: "Different",
        not_listed: "Not listed",
    };

    return (
        <div className="comparison-metric">
            <strong>{label}</strong>
            <div className="comparison-metric-values">
                <span><b>{originalName}</b>{format("original")}</span>
                <span><b>{replacementName}</b>{format("replacement")}</span>
                <span className={`comparison-change ${metric.change}`}>
                    {changeLabels[metric.change] || "Not comparable"}
                </span>
            </div>
        </div>
    );
}

function ComparisonList({ title, comparison, originalName, replacementName }) {
    const statusText = (side) => (
        comparison[`${side}_status`] === "not_listed"
            ? "Not listed in source metadata"
            : null
    );

    return (
        <div className="comparison-list">
            <h4>{title}</h4>
            {(statusText("original") || statusText("replacement")) && (
                <p className="comparison-note">
                    {statusText("original") && <>{originalName}: {statusText("original")}. </>}
                    {statusText("replacement") && <>{replacementName}: {statusText("replacement")}.</>}
                </p>
            )}
            {comparison.shared.length > 0 && (
                <p><b>Listed for both:</b> {comparison.shared.join(", ")}</p>
            )}
            {comparison.original_only.length > 0 && (
                <p><b>Listed only for {originalName}:</b> {comparison.original_only.join(", ")}</p>
            )}
            {comparison.replacement_only.length > 0 && (
                <p><b>Listed only for {replacementName}:</b> {comparison.replacement_only.join(", ")}</p>
            )}
            {comparison.shared.length === 0 &&
                comparison.original_only.length === 0 &&
                comparison.replacement_only.length === 0 &&
                !statusText("original") &&
                !statusText("replacement") && (
                    <p>Source metadata lists no values for either model.</p>
                )}
        </div>
    );
}

function SupportedParametersTable({ comparison, originalName, replacementName }) {
    const originalListed = comparison.original_status === "listed";
    const replacementListed = comparison.replacement_status === "listed";
    const originalParameters = Array.isArray(comparison.original)
        ? comparison.original
        : [];
    const replacementParameters = Array.isArray(comparison.replacement)
        ? comparison.replacement
        : [];
    const parameters = [...new Set([
        ...originalParameters,
        ...replacementParameters,
    ])].sort((a, b) => a.localeCompare(b));

    if (!originalListed && !replacementListed) {
        return (
            <p className="comparison-note">
                Supported parameters are not listed in source metadata for either model.
            </p>
        );
    }

    if (parameters.length === 0) {
        return (
            <p className="comparison-note">
                {originalListed
                    ? `${originalName} metadata lists no parameters.`
                    : `${originalName} parameter metadata is not listed.`}{" "}
                {replacementListed
                    ? `${replacementName} metadata lists no parameters.`
                    : `${replacementName} parameter metadata is not listed.`}
            </p>
        );
    }

    const renderStatus = (isListed, metadataAvailable) => {
        const label = !metadataAvailable
            ? "Metadata unavailable"
            : isListed
                ? "Listed"
                : "Not listed";
        const className = !metadataAvailable
            ? "unavailable"
            : isListed
                ? "listed"
                : "not-listed";

        return (
            <span className={`parameter-status ${className}`}>
                {label}
            </span>
        );
    };

    return (
        <>
            <div className="parameter-table-wrapper">
                <table className="parameter-table">
                    <caption className="visually-hidden">
                        Supported parameters listed for {originalName} and {replacementName}
                    </caption>
                    <thead>
                        <tr>
                            <th scope="col">PARAMETER</th>
                            <th scope="col">{originalName}</th>
                            <th scope="col">{replacementName}</th>
                        </tr>
                    </thead>
                    <tbody>
                        {parameters.map((parameter) => (
                            <tr key={parameter}>
                                <th scope="row">{parameter}</th>
                                <td>{renderStatus(
                                    originalParameters.includes(parameter),
                                    originalListed
                                )}</td>
                                <td>{renderStatus(
                                    replacementParameters.includes(parameter),
                                    replacementListed
                                )}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <p className="comparison-note">
                “Not listed” does not mean the parameter is unsupported.
            </p>
        </>
    );
}

export default function ModelComparisonDialog({
    selected,
    loading,
    error,
    result,
    onClose,
}) {
    useEffect(() => {
        const closeOnEscape = (event) => {
            if (event.key === "Escape") onClose();
        };
        window.addEventListener("keydown", closeOnEscape);
        return () => window.removeEventListener("keydown", closeOnEscape);
    }, [onClose]);

    const comparison = result?.comparison;
    const sourceLabel = result?.source ? `${result.source} METADATA` : "MODEL METADATA";
    const originalName =
        selected?.original ||
        comparison?.model_information?.original?.name ||
        comparison?.model_information?.original?.openrouter_id ||
        "Original model";
    const replacementName =
        selected?.replacement ||
        comparison?.model_information?.replacement?.name ||
        comparison?.model_information?.replacement?.openrouter_id ||
        "Replacement model";

    return (
        <div
            className="comparison-overlay"
            onMouseDown={(event) => {
                if (event.target === event.currentTarget) onClose();
            }}
        >
            <section
                className="comparison-dialog"
                role="dialog"
                aria-modal="true"
                aria-labelledby="comparison-title"
            >
                <header className="comparison-dialog-header">
                    <div>
                        <span className="section-label">{sourceLabel}</span>
                        <h2 id="comparison-title">Model comparison</h2>
                        <p>
                            {selected.original} <span className="comparison-arrow" aria-hidden="true">→</span>{" "}
                            {selected.replacement}
                        </p>
                    </div>
                    <button
                        type="button"
                        className="comparison-close"
                        onClick={onClose}
                        aria-label="Close model comparison"
                    >
                        <X size={19} />
                    </button>
                </header>

                {loading && (
                    <div className="comparison-loading" role="status">
                        <span className="loading-spinner" />
                        <p>Fetching metadata for the selected models...</p>
                    </div>
                )}

                {error && (
                    <div className="comparison-error" role="alert">
                        <AlertCircle size={18} />
                        <div>
                            <strong>Comparison unavailable</strong>
                            <p>{error}</p>
                        </div>
                    </div>
                )}

                {comparison && (
                    <div className="comparison-content">
                        <section className="comparison-section">
                            <h3>Model information</h3>
                            <div className="comparison-models">
                                {["original", "replacement"].map((side) => {
                                    const model = comparison.model_information[side];
                                    const trace = result[side];
                                    return (
                                        <article className="comparison-model-card" key={side}>
                                            <span>{side === "original" ? "Original" : "Replacement"}</span>
                                            <strong>{model.name || model.openrouter_id}</strong>
                                            <small>{model.provider} · {model.openrouter_id}</small>
                                            <small>
                                                {trace.match_type === "fuzzy_auto" && trace.match_similarity_score != null
                                                    ? `Matched by similarity (${(trace.match_similarity_score * 100).toFixed(1)}%)`
                                                    : trace.match_reason}
                                            </small>
                                            {trace.alias_id && (
                                                <small>
                                                    Alias {trace.alias_id}
                                                    {trace.alias_target && ` targets ${trace.alias_target}`}
                                                </small>
                                            )}
                                            {model.description && <p>{model.description}</p>}
                                        </article>
                                    );
                                })}
                            </div>
                        </section>

                        <section className="comparison-section">
                            <h3>Context and token limits</h3>
                            <ComparisonMetric
                                label="Context length"
                                metric={comparison.limits.context_length}
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                            <ComparisonMetric
                                label="Maximum completion tokens"
                                metric={comparison.limits.max_completion_tokens}
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                        </section>

                        <section className="comparison-section">
                            <h3>Pricing comparison</h3>
                            <p className="comparison-note">
                                {result.source || comparison.pricing.source} · {comparison.pricing.currency} ·{" "}
                                {comparison.pricing.unit}.
                            </p>
                            <ComparisonMetric
                                label="Input"
                                metric={comparison.pricing.input}
                                pricing
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                            <ComparisonMetric
                                label="Output"
                                metric={comparison.pricing.output}
                                pricing
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                        </section>

                        <section className="comparison-section">
                            <h3>Supported modalities</h3>
                            <ComparisonList
                                title="Input modalities"
                                comparison={comparison.modalities.input}
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                            <ComparisonList
                                title="Output modalities"
                                comparison={comparison.modalities.output}
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                        </section>

                        <section className="comparison-section">
                            <h3>Supported parameters</h3>
                            <SupportedParametersTable
                                comparison={comparison.supported_parameters}
                                originalName={originalName}
                                replacementName={replacementName}
                            />
                        </section>
                    </div>
                )}
            </section>
        </div>
    );
}
