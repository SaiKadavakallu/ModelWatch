import { Check, Trash2, X } from "lucide-react";

export default function RowDeleteAction({
    label,
    deleteTitle,
    confirmTitle,
    isConfirming,
    isDeleting,
    disabled = false,
    onRequestConfirm,
    onConfirm,
    onCancel,
}) {
    if (isConfirming) {
        return (
            <div className="row-delete-confirm">
                <button
                    type="button"
                    className="table-confirm-btn"
                    title={confirmTitle || `Confirm delete ${label}`}
                    aria-label={`Confirm delete ${label}`}
                    disabled={isDeleting}
                    onClick={onConfirm}
                >
                    <Check size={13} />
                </button>
                <button
                    type="button"
                    className="table-cancel-btn"
                    title="Cancel delete"
                    aria-label={`Cancel delete ${label}`}
                    disabled={isDeleting}
                    onClick={onCancel}
                >
                    <X size={13} />
                </button>
            </div>
        );
    }

    return (
        <button
            type="button"
            className="table-delete-btn"
            title={deleteTitle || `Delete ${label}`}
            aria-label={`Delete ${label}`}
            disabled={disabled}
            onClick={onRequestConfirm}
        >
            <Trash2 size={14} />
        </button>
    );
}
