import { useEffect, useRef, useState } from "react";
import { getInventory, uploadInventoryExcel } from "../services/api";

const MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024;

export default function InventoryView() {
    const inputRef = useRef(null);
    const [deployments, setDeployments] = useState([]);
    const [selectedFile, setSelectedFile] = useState(null);
    const [dragging, setDragging] = useState(false);
    const [analyzing, setAnalyzing] = useState(false);
    const [statusMsg, setStatusMsg] = useState("");
    const [error, setError] = useState("");

    const load = () => getInventory().then((d) => setDeployments(d.deployments || [])).catch((e) => setError(e.message));

    useEffect(() => { load(); }, []);

    const stageFile = (file) => {
        if (!file) return;
        setError("");
        setStatusMsg("");

        if (!file.name.toLowerCase().endsWith(".xlsx")) {
            setSelectedFile(null);
            setError("Only .xlsx files are supported.");
            return;
        }
        if (file.size > MAX_FILE_SIZE_BYTES) {
            setSelectedFile(null);
            setError("Maximum file size is 10 MB.");
            return;
        }

        setSelectedFile(file);
    };

    const handleFileChange = (e) => {
        stageFile(e.target.files?.[0]);
        e.target.value = "";
    };

    const handleDrop = (e) => {
        e.preventDefault();
        setDragging(false);
        if (analyzing) return;
        stageFile(e.dataTransfer.files?.[0]);
    };

    const clearSelectedFile = () => {
        setSelectedFile(null);
        setError("");
        if (inputRef.current) {
            inputRef.current.value = "";
        }
    };

    const handleAnalyze = async () => {
        if (!selectedFile || analyzing) return;
        const fileToAnalyze = selectedFile;
        setAnalyzing(true);
        setError("");
        setStatusMsg("");
        try {
            const res = await uploadInventoryExcel(fileToAnalyze);
            await load();
            setSelectedFile(null);
            setStatusMsg(
                `Added ${res.saved_count} new deployment(s); skipped ${res.skipped_count} existing deployment(s) from ${fileToAnalyze.name}.`
            );
        } catch (err) {
            setError(err.message);
        } finally {
            setAnalyzing(false);
        }
    };

    return (
        <div className="page-stack page-viewport">
            <div className="page-header-row">
                <div>
                    <h1>Inventory</h1>
                    <p className="muted-subtitle">Excel upload · {deployments.length} deployments</p>
                </div>
            </div>

            <div className="panel-card upload-box">
                <label
                    className={`dropzone-card ${dragging ? "dragging" : ""}`}
                    onDragOver={(e) => {
                        e.preventDefault();
                        if (!analyzing) setDragging(true);
                    }}
                    onDragLeave={() => setDragging(false)}
                    onDrop={handleDrop}
                >
                    <input
                        ref={inputRef}
                        type="file"
                        accept=".xlsx"
                        onChange={handleFileChange}
                        hidden
                        disabled={analyzing}
                    />
                    <strong>Drop your .xlsx here or choose a file</strong>
                    <span className="muted-subtitle">
                        Columns: Project, Model, Version, Provider, API Version, Rep Email
                    </span>
                </label>

                <div className="upload-actions-row">
                    {selectedFile ? (
                        <div className="selected-file-chip">
                            <span>
                                <strong>{selectedFile.name}</strong> ({(selectedFile.size / 1024).toFixed(1)} KB)
                            </span>
                            <button
                                type="button"
                                className="clear-file-btn"
                                onClick={clearSelectedFile}
                                disabled={analyzing}
                                aria-label="Remove selected file"
                            >
                                ×
                            </button>
                        </div>
                    ) : (
                        <span className="muted-subtitle">Choose an .xlsx file, then click Analyze inventory</span>
                    )}

                    <button
                        type="button"
                        className="primary-btn"
                        onClick={handleAnalyze}
                        disabled={!selectedFile || analyzing}
                    >
                        {analyzing ? "Analyzing..." : "Analyze inventory"}
                    </button>
                </div>
            </div>

            {statusMsg && <div className="upload-status">{statusMsg}</div>}
            {error && <div className="global-error">{error}</div>}

            <div className="panel-card fill-panel">
                <div className="scroll-area inventory-table-scroll">
                    <table className="clean-table sticky-table">
                        <thead>
                            <tr>
                                <th>Deployment</th>
                                <th>Model</th>
                                <th>Version</th>
                                <th>Project</th>
                                <th>Provider</th>
                                <th>Representative</th>
                            </tr>
                        </thead>
                        <tbody>
                            {deployments.length === 0 ? (
                                <tr>
                                    <td colSpan={6} className="muted-subtitle">
                                        No deployments uploaded yet.
                                    </td>
                                </tr>
                            ) : (
                                deployments.map((d) => {
                                    const provider = d.provider || d.azure_service || "";
                                    return (
                                        <tr key={d.id}>
                                            <td className="link-text">{d.deployment_id}</td>
                                            <td>{d.model}</td>
                                            <td>{d.version}</td>
                                            <td>{d.project}</td>
                                            <td>
                                                {provider
                                                    ? `${provider.charAt(0).toUpperCase()}${provider.slice(1)}`
                                                    : "—"}
                                            </td>
                                            <td>{d.rep_name}</td>
                                        </tr>
                                    );
                                })
                            )}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    );
}