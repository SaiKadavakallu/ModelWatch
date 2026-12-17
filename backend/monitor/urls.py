from django.urls import path
from .views import *

urlpatterns = [
    path(
        "health/",
        health_check,
        name="health-check"
    ),
    path(
        "models/upload-excel/",
        AzureModelUploadView.as_view(),
        name="upload-azure-models"
    ),
    path(
        "models/compare/",
        ModelComparisonView.as_view(),
        name="compare-models"
    ),
    path("dashboard/summary/", dashboard_summary),
path("inventory/upload/", inventory_upload),
path("inventory/", inventory_list),
path("inventory/<int:pk>/", inventory_delete),
path("lifecycle/", lifecycle_list),
path("lifecycle/delete/", lifecycle_delete),
    path("param-changes/refresh/", param_changes_refresh),
    path("param-changes/", param_changes_list),
    path("guidance/parameters/", guidance_parameters),
    path("param-lint/", param_lint),
    path("deployments/<int:pk>/parameters/", deployment_parameters),
    path("notifications/preview/", notifications_preview),
    path("notifications/send/", notifications_send),
    path("notifications/send-due/", notifications_send_due),
    path("notifications/log/", notifications_log),
    path("auth/login/", login_view, name="auth-login"),
    path("auth/register/", register_view, name="auth-register"),
]
