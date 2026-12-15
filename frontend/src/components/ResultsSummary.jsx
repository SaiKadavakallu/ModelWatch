
import {
    Database,
    CheckCircle2,
    AlertCircle,
    AlertTriangle,
    ShieldCheck,
    Clock,
    XCircle
} from "lucide-react";

export default function ResultsSummary({ results }) {
    if (!results) return null;

    const riskCounts = {
        Critical: 0,
        High: 0,
        Medium: 0,
        Low: 0,
        Withdrawn: 0,
        Unknown: 0
    };

    results.matched_models?.forEach((model) => {
        const risk = model.risk || "Unknown";

        if (riskCounts[risk] !== undefined) {
            riskCounts[risk]++;
        } else {
            riskCounts.Unknown++;
        }
    });

    const cards = [
        {
            label: "Excel Models",
            value: results.total_excel_models,
            icon: Database,
            color: "blue"
        },
        {
            label: "Matched",
            value: results.matched_count,
            icon: CheckCircle2,
            color: "green"
        },
        {
            label: "Unmatched",
            value: results.unmatched_count,
            icon: AlertCircle,
            color: "orange"
        }
    ];

    const riskCards = [
        {
            label: "Critical",
            value: riskCounts.Critical,
            color: "critical",
            icon: AlertTriangle
        },
        {
            label: "High",
            value: riskCounts.High,
            color: "high",
            icon: AlertCircle
        },
        {
            label: "Medium",
            value: riskCounts.Medium,
            color: "medium",
            icon: Clock
        },
        {
            label: "Low",
            value: riskCounts.Low,
            color: "low",
            icon: ShieldCheck
        },
        {
            label: "Withdrawn",
            value: riskCounts.Withdrawn,
            color: "withdrawn",
            icon: XCircle
        }
    ];

    return (
        <section className="summary-section">

            <div className="section-heading">
                <div>
                    <span className="section-label">OVERVIEW</span>
                    <h2>Analysis Summary</h2>
                    <p>
                        Overview of the models identified
                        in your uploaded inventory.
                    </p>
                </div>
            </div>

            <div className="summary-grid">
                {cards.map((card) => {
                    const Icon = card.icon;

                    return (
                        <div
                            className={`summary-card ${card.color}`}
                            key={card.label}
                        >
                            <div className="summary-card-top">
                                <span>{card.label}</span>
                                <span className="summary-card-icon">
                                    <Icon size={18} />
                                </span>
                            </div>
                            <strong className="summary-card-value">
                                {card.value ?? 0}
                            </strong>
                            <span className="summary-card-caption">
                                {card.label === "Excel Models"
                                    ? "In uploaded inventory"
                                    : card.label === "Matched"
                                        ? "Found in deprecation feed"
                                        : "No deprecation notice found"}
                            </span>
                        </div>
                    );
                })}
            </div>

            <div className="risk-section">
                <div className="risk-heading">
                    <div>
                        <h3>Deprecation Risk Distribution</h3>
                        <p>
                            Risk classification of matched models
                        </p>
                    </div>
                </div>

                <div className="risk-grid">
                    {riskCards.map((card) => {
                        const Icon = card.icon;

                        return (
                            <div className={`risk-card ${card.color}`} key={card.label}>
                                <div className="risk-card-icon">
                                    <Icon size={19} />
                                </div>

                                <div>
                                    <strong>{card.value}</strong>
                                    <span>{card.label}</span>
                                </div>
                            </div>
                        );
                    })}
                </div>

                {riskCounts.Unknown > 0 && (
                    <p className="unknown-count">
                        {riskCounts.Unknown} matched model(s)
                        have an unknown risk classification.
                    </p>
                )}
            </div>

        </section>
    );
}
