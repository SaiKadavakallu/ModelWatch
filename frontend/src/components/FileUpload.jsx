
import { useRef, useState } from "react";
import {
    AlertCircle,
    ArrowRight,
    FileCheck2,
    FileSpreadsheet,
    UploadCloud,
    X
} from "lucide-react";

export default function FileUpload({ onUpload, loading }) {
    const inputRef = useRef(null);

    const [file, setFile] = useState(null);
    const [error, setError] = useState("");
    const [dragging, setDragging] = useState(false);

    const handleFile = (selectedFile) => {
        setError("");

        if (!selectedFile) return;

        if (!selectedFile.name.toLowerCase().endsWith(".xlsx")) {
            setFile(null);
            setError("Please select a valid .xlsx Excel file.");
            return;
        }

        if (selectedFile.size > 10 * 1024 * 1024) {
            setFile(null);
            setError("File size must not exceed 10 MB.");
            return;
        }

        setFile(selectedFile);
    };

    const handleDrop = (event) => {
        event.preventDefault();
        setDragging(false);

        if (loading) return;

        const droppedFile = event.dataTransfer.files?.[0];
        handleFile(droppedFile);
    };

    const removeFile = () => {
        setFile(null);
        setError("");

        if (inputRef.current) {
            inputRef.current.value = "";
        }
    };

    const handleSubmit = () => {
        if (!file) {
            setError("Please select an Excel file first.");
            return;
        }

        onUpload(file);
    };

    return (
        <section className="upload-card" id="upload">
            <div className="upload-card-header">
                <div className="section-heading">
                    <span className="section-label">STEP 01</span>
                    <h2>Upload Azure inventory</h2>
                    <p>
                        Start with the spreadsheet your team already uses.
                    </p>
                </div>
                <div className="upload-card-icon" aria-hidden="true">
                    <FileSpreadsheet size={21} />
                </div>
            </div>

            <div
                className={`upload-zone ${dragging ? "dragging" : ""}`}
                role="button"
                tabIndex={loading ? -1 : 0}
                aria-disabled={loading}
                aria-describedby="upload-format"
                onDragOver={(event) => {
                    event.preventDefault();
                    if (!loading) setDragging(true);
                }}
                onDragLeave={() => setDragging(false)}
                onDrop={handleDrop}
                onClick={(event) => {
                    if (!loading && event.target !== inputRef.current) {
                        inputRef.current?.click();
                    }
                }}
                onKeyDown={(event) => {
                    if (!loading && (event.key === "Enter" || event.key === " ")) {
                        event.preventDefault();
                        inputRef.current?.click();
                    }
                }}
            >
                <input
                    ref={inputRef}
                    type="file"
                    accept=".xlsx"
                    hidden
                    disabled={loading}
                    onChange={(event) => {
                        handleFile(event.target.files?.[0]);
                        event.target.value = "";
                    }}
                />

                <div className="upload-icon">
                    <UploadCloud size={28} />
                </div>

                <h3>Drag and drop your file here</h3>

                <p>
                    or <span>browse files</span> on your computer
                </p>

                <div className="file-format" id="upload-format">
                    XLSX FILES <span>·</span> UP TO 10 MB
                </div>
            </div>

            {file && (
                <div className="selected-file">
                    <div className="file-details">
                        <div className="file-check-icon">
                            <FileCheck2 size={19} />
                        </div>
                        <div className="file-details-copy">
                            <strong title={file.name}>{file.name}</strong>
                            <span>
                                {(file.size / 1024).toFixed(1)} KB
                            </span>
                        </div>
                    </div>

                    <button
                        type="button"
                        className="remove-file"
                        onClick={removeFile}
                        disabled={loading}
                        aria-label={`Remove ${file.name}`}
                        title="Remove file"
                    >
                        <X size={18} />
                    </button>
                </div>
            )}

            {error && (
                <div className="upload-error" role="alert">
                    <AlertCircle size={15} />
                    {error}
                </div>
            )}

            <div className="upload-requirements">
                <div className="requirements-heading">
                    <strong>Before you upload</strong>
                    <span>Required columns</span>
                </div>
                <div className="requirements-details">
                    <div className="requirements-columns">
                        <code>model id</code>
                        <code>version-name</code>
                        <code>project-name</code>
                    </div>
                    <span>Worksheet: <strong>Azure Services</strong></span>
                </div>
            </div>

            <button
                type="button"
                className="process-button"
                onClick={handleSubmit}
                disabled={!file || loading}
            >
                {loading ? (
                    <>
                        <span className="button-spinner" />
                        Analyzing inventory...
                    </>
                ) : (
                    <>
                        Analyze my inventory
                        <ArrowRight size={17} />
                    </>
                )}
            </button>
        </section>
    );
}
