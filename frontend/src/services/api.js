const API_BASE_URL = (
    import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000/api/v1"
).replace(/\/+$/, "");

export async function uploadAzureExcel(file) {
    const formData = new FormData();

    formData.append("file", file);

    const response = await fetch(
        `${API_BASE_URL}/models/upload-excel/`,
        {
            method: "POST",
            body: formData,
        }
    );

    const data = await response.json();

    if (!response.ok) {
        throw new Error(
            data.error || "Unable to process Excel file"
        );
    }

    return data;
}

export async function compareAzureModels({ original, replacement }) {
    const response = await fetch(
        `${API_BASE_URL}/models/compare/`,
        {
            method: "POST",
            headers: {
                "Content-Type": "application/json",
            },
            body: JSON.stringify({
                original,
                replacement
            }),
        }
    );

    let data;
    try {
        data = await response.json();
    } catch {
        throw new Error("The comparison service returned an invalid response.");
    }

    if (!response.ok) {
        throw new Error(
            data.error || "Unable to compare the selected models."
        );
    }

    return data;
}

async function requestJson(path, options = {}) {
    const response = await fetch(`${API_BASE_URL}${path}`, options);
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
        throw new Error(data.error || "Request failed.");
    }
    return data;
}

export const getDashboardSummary = () => requestJson("/dashboard/summary/");

export async function uploadInventoryExcel(file) {
    const formData = new FormData();
    formData.append("file", file);
    return requestJson("/inventory/upload/", { method: "POST", body: formData });
}

export const getInventory = () => requestJson("/inventory/");

export const getLifecycleModels = (status = "All") =>
    requestJson(`/lifecycle/?status=${encodeURIComponent(status)}`);

export const refreshParamChanges = () =>
    requestJson("/param-changes/refresh/", { method: "POST" });

export const getParamChanges = (severity = "All") =>
    requestJson(`/param-changes/?severity=${encodeURIComponent(severity)}`);


export const getParameterGuidance = () => requestJson("/guidance/parameters/");

export const lintParameters = (payload, model = "") =>
    requestJson("/param-lint/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ payload, model }),
    });

export const getDeploymentParameters = (id, useCase = "RAG Q&A") =>
    requestJson(`/deployments/${id}/parameters/?use_case=${encodeURIComponent(useCase)}`);

export const previewNotification = (project, rules = {}) =>
    requestJson("/notifications/preview/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ project, ...rules }),
    });

export const sendNotification = (data) =>
    requestJson("/notifications/send/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(data),
    });

export const sendDueNotifications = (rules = {}) =>
    requestJson("/notifications/send-due/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(rules),
    });

export const getNotificationLogs = (daysWindow = 60) =>
    requestJson(`/notifications/log/?days_window=${encodeURIComponent(daysWindow)}`);

export const loginUser = ({ email, password }) =>
    requestJson("/auth/login/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
    });

export const registerUser = ({ email, password }) =>
    requestJson("/auth/register/", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
    });
