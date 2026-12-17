
from rest_framework import serializers
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.views import APIView
from datetime import date, timedelta
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.core.signing import TimestampSigner
from django.core.validators import validate_email
from django.db.models import Count, Q
from django.db.models.functions import Lower
from .openrouter import ModelComparisonError, compare_models_catalog
from .services import process_excel_file
from rest_framework.response import Response
from rest_framework import status as http_status


from .models import DeploymentInventory, ApiParameterChange, NotificationLog, RetirementReminder
from .services import (
    build_manual_notification_digest,
    build_project_digest_items,
    build_deprecation_matcher,
    format_project_name,
    get_dynamic_parameter_guide,
    get_project_rep,
    ingest_inventory_excel,
    lint_request_parameters,
    match_deployments_for_api_change,
    refresh_api_parameter_changes,
    send_email_notification,
)

class ModelIdentitySerializer(serializers.Serializer):
    provider = serializers.CharField(
        max_length=100,
        required=False,
        allow_blank=True,
        default="",
    )
    model_id = serializers.CharField(max_length=200)


class ModelComparisonRequestSerializer(serializers.Serializer):
    original = ModelIdentitySerializer()
    replacement = ModelIdentitySerializer()
    confirmed_matches = serializers.DictField(
        child=serializers.CharField(max_length=300),
        required=False,
    )

    def validate_confirmed_matches(self, value):
        unknown_roles = set(value) - {"original", "replacement"}
        if unknown_roles:
            raise serializers.ValidationError(
                "Only original and replacement confirmation IDs are accepted."
            )
        return value


@api_view(["GET"])
def health_check(request):
    return Response({
        "status": "running",
        "application": "Azure Lifecycle Monitor",
        "message": "Backend is working successfully!"
    })


class AzureModelUploadView(APIView):

    parser_classes = [MultiPartParser, FormParser]

    def post(self, request):

        excel_file = request.FILES.get("file")

        if not excel_file:
            return Response(
                {"error": "Please upload an Excel file."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not excel_file.name.lower().endswith(".xlsx"):
            return Response(
                {"error": "Only .xlsx files are supported."},
                status=status.HTTP_400_BAD_REQUEST
            )

        if excel_file.size > 10 * 1024 * 1024:
            return Response(
                {"error": "Maximum file size is 10 MB."},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:

            results = process_excel_file(excel_file)

            return Response(results, status=status.HTTP_200_OK)

        except ValueError as error:

            return Response(
                {"error": str(error)},
                status=status.HTTP_400_BAD_REQUEST
            )

        except Exception:

            return Response(
                {"error": "Unable to process the Excel file or retrieve the deprecation feed."},
                status=status.HTTP_502_BAD_GATEWAY
            )


class ModelComparisonView(APIView):

    def post(self, request):
        serializer = ModelComparisonRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST
            )

        try:
            comparison = compare_models_catalog(
                serializer.validated_data["original"],
                serializer.validated_data["replacement"],
                serializer.validated_data.get("confirmed_matches"),
            )
        except ModelComparisonError as error:
            response_data = {
                "error": str(error),
                "code": error.error_code,
            }
            if hasattr(error, "role"):
                response_data["model_role"] = error.role
            return Response(response_data, status=error.status_code)

        return Response(comparison, status=status.HTTP_200_OK)


def _compute_lifecycle_status(retirement_date, deprecated_date, today):
    """Compute lifecycle status from retirement/deprecation dates relative to today."""
    if retirement_date:
        return "Unsupported" if retirement_date < today else "Retiring"
    if deprecated_date:
        return "Unsupported" if deprecated_date < today else "Retiring"
    return "Active"


def _parse_non_negative_int(value, default=None):
    """Parse a non-negative integer query parameter, falling back to default on invalid input."""
    if value is None or str(value).strip() == "":
        return default
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


VALID_LIFECYCLE_FILTERS = {
    "retiring": "Retiring",
    "unsupported": "Unsupported",
}

VALID_RETIREMENT_WINDOWS = {
    "already_retired": "Already Retired",
    "next_30": "Next 30 Days",
    "next_60": "Next 60 Days",
    "next_90": "Next 90 Days",
    "more_than_90": "More Than 90 Days",
}


def _lifecycle_status_q(status_label, today):
    """Build a Django Q expression matching the existing _compute_lifecycle_status rules."""
    if status_label == "Unsupported":
        return (
            Q(retirement_date__isnull=False, retirement_date__lt=today)
            | Q(retirement_date__isnull=True, deprecated_date__isnull=False, deprecated_date__lt=today)
        )
    if status_label == "Retiring":
        return (
            Q(retirement_date__isnull=False, retirement_date__gte=today)
            | Q(retirement_date__isnull=True, deprecated_date__isnull=False, deprecated_date__gte=today)
        )
    return Q(retirement_date__isnull=True, deprecated_date__isnull=True)


def _retirement_window_q(window_key, today):
    """Build a Django Q expression for dashboard retirement_window filters."""
    if window_key == "already_retired":
        return Q(retirement_date__isnull=False, retirement_date__lte=today)
    if window_key == "next_30":
        return Q(
            retirement_date__isnull=False,
            retirement_date__gte=today,
            retirement_date__lte=today + timedelta(days=30),
        )
    if window_key == "next_60":
        return Q(
            retirement_date__isnull=False,
            retirement_date__gte=today,
            retirement_date__lte=today + timedelta(days=60),
        )
    if window_key == "next_90":
        return Q(
            retirement_date__isnull=False,
            retirement_date__gte=today,
            retirement_date__lte=today + timedelta(days=90),
        )
    if window_key == "more_than_90":
        return Q(retirement_date__isnull=False, retirement_date__gt=today + timedelta(days=90))
    return Q()


def _normalize_filter_param(raw_value):
    cleaned = (raw_value or "").strip()
    if not cleaned or cleaned.casefold() == "all":
        return ""
    return cleaned


@api_view(["GET"])
def dashboard_summary(request):
    today = date.today()
    kpi_days = _parse_non_negative_int(request.GET.get("kpi_days"), default=90)
    upcoming_days = _parse_non_negative_int(request.GET.get("upcoming_days"), default=None)

    project_filter = _normalize_filter_param(request.GET.get("project"))
    provider_filter = _normalize_filter_param(request.GET.get("provider"))
    raw_lifecycle = _normalize_filter_param(request.GET.get("lifecycle_status"))
    raw_window = _normalize_filter_param(request.GET.get("retirement_window"))

    lifecycle_filter = ""
    if raw_lifecycle:
        lifecycle_filter = VALID_LIFECYCLE_FILTERS.get(raw_lifecycle.casefold(), "")
        if not lifecycle_filter:
            return Response(
                {
                    "error": (
                        f"Invalid lifecycle_status '{raw_lifecycle}'. "
                        "Expected one of: All, Retiring, Unsupported."
                    )
                },
                status=http_status.HTTP_400_BAD_REQUEST,
            )

    window_filter = ""
    if raw_window:
        window_key = raw_window.casefold()
        if window_key not in VALID_RETIREMENT_WINDOWS:
            return Response(
                {
                    "error": (
                        f"Invalid retirement_window '{raw_window}'. "
                        "Expected one of: all, already_retired, next_30, next_60, next_90, more_than_90."
                    )
                },
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        window_filter = window_key

    in_90_days = today + timedelta(days=90)
    in_kpi_days = today + timedelta(days=kpi_days)
    in_30_days = today + timedelta(days=30)

    effective_qs = DeploymentInventory.objects.all()
    if project_filter:
        effective_qs = effective_qs.filter(project_name__iexact=project_filter)
    if provider_filter:
        effective_qs = effective_qs.filter(azure_service__iexact=provider_filter)
    if window_filter:
        effective_qs = effective_qs.filter(_retirement_window_q(window_filter, today))
    if lifecycle_filter:
        effective_qs = effective_qs.filter(_lifecycle_status_q(lifecycle_filter, today))

    deployments_list = list(effective_qs)
    retiring_90 = effective_qs.filter(retirement_date__isnull=False, retirement_date__lte=in_90_days, retirement_date__gte=today)
    retiring_kpi = effective_qs.filter(retirement_date__isnull=False, retirement_date__lte=in_kpi_days, retirement_date__gte=today)
    retiring_30 = effective_qs.filter(retirement_date__isnull=False, retirement_date__lte=in_30_days, retirement_date__gte=today)
    deprecated_in_use_rows = [
        d
        for d in deployments_list
        if _compute_lifecycle_status(d.retirement_date, d.deprecated_date, today)
        in ("Deprecated", "Retiring")
    ]
    unsupported_count = sum(
        1
        for d in deployments_list
        if _compute_lifecycle_status(d.retirement_date, d.deprecated_date, today)
        == "Unsupported"
    )
    unique_model_versions = len({
        (
            (d.model_name or "").strip().casefold(),
            (d.model_version or "").strip().casefold(),
        )
        for d in deployments_list
        if (d.model_name or "").strip()
    })
    attention_q = _lifecycle_status_q("Retiring", today) | _lifecycle_status_q("Unsupported", today)
    projects_affected = (
        effective_qs.filter(attention_q)
        .exclude(project_name="")
        .aggregate(total=Count(Lower("project_name"), distinct=True))["total"]
        or 0
    )
    sent_reminder_pairs = set(
        RetirementReminder.objects.filter(
            deployment__in=effective_qs,
            status=RetirementReminder.Status.SENT,
        ).values_list("deployment_id", "retirement_date")
    )
    automatic_emails_sent = sum(
        1
        for d in deployments_list
        if d.retirement_date and (d.id, d.retirement_date) in sent_reminder_pairs
    )
    breaking_changes = ApiParameterChange.objects.filter(severity="Breaking")

    upcoming_qs = effective_qs.filter(retirement_date__isnull=False)
    if upcoming_days is not None:
        upcoming_qs = upcoming_qs.filter(
            retirement_date__gte=today,
            retirement_date__lte=today + timedelta(days=upcoming_days),
        )

    upcoming = [
        {
            "deployment_id": d.deployment_id,
            "model": d.model_name,
            "version": d.model_version,
            "project": format_project_name(d.project_name),
            "provider": d.azure_service,
            "retirement_date": d.retirement_date.isoformat() if d.retirement_date else None,
            "retires_in_days": (d.retirement_date - today).days,
            "successor": d.successor_model,
            "email_sent": (d.id, d.retirement_date) in sent_reminder_pairs,
        }
        for d in upcoming_qs.order_by("retirement_date")
    ]

    api_changes = []
    for c in ApiParameterChange.objects.all():
        matching, matched_models = match_deployments_for_api_change(c, deployments_list)
        api_changes.append({
            "id": c.id,
            "severity": c.severity,
            "parameter": c.parameter_name,
            "summary": c.summary,
            "affected_models": matched_models,
            "affected_projects": sorted({format_project_name(d.project_name) for d in matching if d.project_name}),
            "affected_deployments": len(matching),
        })

    distinct_meta = DeploymentInventory.objects.values_list("project_name", "azure_service").distinct()
    available_projects = sorted(
        {format_project_name(p) for p, _ in distinct_meta if p and p.strip()},
        key=str.casefold,
    )
    providers_by_key = {}
    for _, prov in distinct_meta:
        cleaned = (prov or "").strip()
        if not cleaned:
            continue
        key = cleaned.casefold()
        existing = providers_by_key.get(key)
        # Merge case variants (e.g. "azure" and "Azure") so the filter dropdown has no duplicates.
        if existing is None or (not existing[0].isupper() and cleaned[0].isupper()) or (
            existing[0].isupper() == cleaned[0].isupper() and cleaned < existing
        ):
            providers_by_key[key] = cleaned
    available_providers = sorted(providers_by_key.values(), key=str.casefold)

    return Response({
        "kpis": {
            "total_deployments": len(deployments_list),
            "retiring_within_90_days": retiring_90.count(),
            "retiring_within_days": retiring_kpi.count(),
            "retiring_window_days": kpi_days,
            "retiring_this_month": retiring_30.count(),
            "deprecated_in_use": len(deprecated_in_use_rows),
            "unsupported_deployments": unsupported_count,
            "unique_model_versions": unique_model_versions,
            "projects_affected": projects_affected,
            "breaking_api_changes": breaking_changes.count(),
            "automatic_emails_sent": automatic_emails_sent,
            "emails_queued": sum(1 for d in deprecated_in_use_rows if (d.rep_email or "").strip()),
        },
        "filters": {
            "project": format_project_name(project_filter) if project_filter else "all",
            "provider": provider_filter or "all",
            "lifecycle_status": lifecycle_filter or "all",
            "retirement_window": window_filter or "all",
        },
        "filter_options": {
            "projects": available_projects,
            "providers": available_providers,
            "lifecycle_statuses": list(VALID_LIFECYCLE_FILTERS.values()),
            "retirement_windows": [
                {"value": key, "label": label}
                for key, label in VALID_RETIREMENT_WINDOWS.items()
            ],
        },
        "upcoming_window_days": upcoming_days,
        "upcoming_retirements": upcoming,
        "api_parameter_changes": api_changes,
        "last_sync": "today",
    })


@api_view(["POST"])
def inventory_upload(request):
    file_obj = request.FILES.get("file")
    if not file_obj:
        return Response({"error": "No .xlsx file provided."}, status=http_status.HTTP_400_BAD_REQUEST)
    if not file_obj.name.lower().endswith(".xlsx"):
        return Response({"error": "Only .xlsx files are supported."}, status=http_status.HTTP_400_BAD_REQUEST)

    try:
        result = ingest_inventory_excel(file_obj, match_deprecations_fn=build_deprecation_matcher())
    except ValueError as exc:
        return Response({"error": str(exc)}, status=http_status.HTTP_400_BAD_REQUEST)
    except Exception as exc:
        return Response({"error": f"Unable to process Excel file: {exc}"}, status=http_status.HTTP_400_BAD_REQUEST)

    saved = result["saved_count"]
    skipped = result["skipped_count"]
    return Response({
        "saved_count": saved,
        "skipped_count": skipped,
        "message": f"Added {saved} new deployment(s); skipped {skipped} existing deployment(s).",
    })


@api_view(["GET"])
def inventory_list(request):
    items = []
    for d in DeploymentInventory.objects.all().order_by("project_name", "deployment_id"):
        items.append({
            "id": d.id,
            "deployment_id": d.deployment_id,
            "model": d.model_name,
            "version": d.model_version,
            "project": format_project_name(d.project_name),
            "provider": d.azure_service,
            "azure_service": d.azure_service,
            "region": d.region,
            "api_version": d.api_version,
            "rep_name": d.rep_name or "Not provided",
            "rep_email": d.rep_email,
        })
    return Response({"count": len(items), "deployments": items})


@api_view(["GET"])
def lifecycle_list(request):
    today = date.today()
    status_filter = request.GET.get("status", "All")
    qs = DeploymentInventory.objects.all()

    group_fields = (
        "model_name",
        "model_version",
        "azure_service",
        "deprecated_date",
        "retirement_date",
        "successor_model",
        "lifecycle_status",
    )
    grouped_rows = {}
    for row in qs.values("id", *group_fields, "project_name").order_by("retirement_date", "id"):
        key = tuple(row[field] for field in group_fields)
        grouped_row = grouped_rows.get(key)
        if grouped_row is None:
            grouped_row = {
                field: row[field]
                for field in group_fields
            }
            grouped_row["deployments_count"] = 0
            grouped_row["deployment_ids"] = []
            grouped_row["projects"] = set()
            grouped_rows[key] = grouped_row
        grouped_row["deployments_count"] += 1
        grouped_row["deployment_ids"].append(row["id"])
        if row["project_name"]:
            grouped_row["projects"].add(format_project_name(row["project_name"]))

    rows = []
    for g in grouped_rows.values():
        ret = g["retirement_date"]
        dep = g["deprecated_date"]
        computed_status = _compute_lifecycle_status(ret, dep, today)
        if status_filter != "All" and not computed_status.lower() == status_filter.lower():
            continue
        rows.append({
            "model": g["model_name"],
            "version": g["model_version"],
            "provider": g["azure_service"] or "",
            "deprecated": dep.isoformat() if dep else "—",
            "retires": ret.isoformat() if ret else "—",
            "retires_in_days": (ret - today).days if ret else None,
            "deployments": g["deployments_count"],
            "deployment_ids": g["deployment_ids"],
            "projects": sorted(g["projects"]),
            "successor": g["successor_model"] or "—",
            "status": computed_status,
        })
    return Response({"models": rows})


def _delete_deployments_by_ids(deployment_ids):
    """Delete DeploymentInventory rows by IDs and return a Response with the deleted count."""
    _, deleted_by_model = DeploymentInventory.objects.filter(id__in=deployment_ids).delete()
    deleted_count = deleted_by_model.get(DeploymentInventory._meta.label, 0)
    if deleted_count == 0:
        return Response(
            {"error": "No matching deployments found."},
            status=http_status.HTTP_404_NOT_FOUND,
        )
    return Response({"deleted_count": deleted_count})


@api_view(["DELETE", "POST"])
def inventory_delete(request, pk):
    return _delete_deployments_by_ids([pk])


@api_view(["POST", "DELETE"])
def lifecycle_delete(request):
    raw_ids = request.data.get("deployment_ids") if isinstance(request.data, dict) else None
    if not isinstance(raw_ids, list) or not raw_ids:
        return Response(
            {"error": "Provide a non-empty list of deployment_ids to delete."},
            status=http_status.HTTP_400_BAD_REQUEST,
        )

    deployment_ids = []
    for item in raw_ids:
        if isinstance(item, bool) or not isinstance(item, int) or item <= 0:
            return Response(
                {"error": "deployment_ids must contain positive integers."},
                status=http_status.HTTP_400_BAD_REQUEST,
            )
        deployment_ids.append(item)

    return _delete_deployments_by_ids(deployment_ids)


@api_view(["POST"])
def param_changes_refresh(request):
    count = refresh_api_parameter_changes()
    return Response({"detected_changes": count})


@api_view(["GET"])
def param_changes_list(request):
    severity = request.GET.get("severity", "All")
    qs = ApiParameterChange.objects.all()
    if severity != "All":
        qs = qs.filter(severity__iexact=severity)

    deployments_list = list(DeploymentInventory.objects.all())
    rows = []
    for c in qs:
        matching, matched_models = match_deployments_for_api_change(c, deployments_list)
        rows.append({
            "id": c.id,
            "detected_at": c.detected_at.strftime("%Y-%m-%d"),
            "parameter": c.parameter_name,
            "change": c.summary,
            "severity": c.severity,
            "affected_models": matched_models,
            "affected_projects": sorted({format_project_name(d.project_name) for d in matching if d.project_name}),
            "affected_deployments": len(matching),
            "previous_version": c.previous_version,
            "latest_version": c.latest_version,
            "previous_snippet": c.previous_snippet,
            "latest_snippet": c.latest_snippet,
        })
    return Response({"changes": rows})


@api_view(["GET"])
def guidance_parameters(request):
    inventory_models = {
        model_name.strip().casefold()
        for model_name in DeploymentInventory.objects.values_list("model_name", flat=True)
        if model_name and model_name.strip()
    }
    parameters = [
        {
            **parameter,
            "compatible_models": [
                model
                for model in parameter["compatible_models"]
                if model.strip().casefold() in inventory_models
            ],
        }
        for parameter in get_dynamic_parameter_guide()
    ]
    return Response({"parameters": parameters})


@api_view(["POST"])
def param_lint(request):
    payload = request.data.get("payload", request.data)
    model = request.data.get("model", "")
    try:
        result = lint_request_parameters(payload, model_override=model)
    except Exception as exc:
        return Response({"error": str(exc)}, status=http_status.HTTP_400_BAD_REQUEST)
    return Response(result)


@api_view(["GET"])
def deployment_parameters(request, pk):
    dep = DeploymentInventory.objects.filter(pk=pk).first()
    if not dep:
        return Response({"error": "Deployment not found."}, status=http_status.HTTP_404_NOT_FOUND)
    use_case = request.GET.get("use_case", "RAG Q&A")
    removed = set(ApiParameterChange.objects.filter(change_type="removed").values_list("parameter_name", flat=True))
    rows = []
    for p in get_dynamic_parameter_guide():
        rec = next((u["value"] for u in p["recommended_by_use_case"] if u["use_case"] == use_case), p["default"])
        status_label = "Removed" if p["name"] in removed else ("Supported" if not p["compatible_models"] or dep.model_name in p["compatible_models"] else "Unsupported")
        rows.append({
            "parameter": p["name"],
            "purpose": p["description"],
            "recommended": rec,
            "status": status_label,
        })
    return Response({
        "deployment_id": dep.deployment_id,
        "model": dep.model_name,
        "version": dep.model_version,
        "project": format_project_name(dep.project_name),
        "use_case": use_case,
        "parameters": rows,
    })


def _get_project_rep(deployments):
    return get_project_rep(deployments)


def _build_project_digest_items(
    project_name,
    days_window=60,
    include_retiring=True,
    include_deprecated=True,
    include_param_changes=True,
):
    return build_project_digest_items(
        project_name,
        days_window=days_window,
        include_retiring=include_retiring,
        include_deprecated=include_deprecated,
        include_param_changes=include_param_changes,
    )


@api_view(["POST"])
def notifications_preview(request):
    project_name = request.data.get("project")
    if not project_name:
        first = DeploymentInventory.objects.first()
        project_name = first.project_name if first else "Project Alpha"
    project_name = format_project_name(project_name)

    days_window = int(request.data.get("days_window", 60))
    include_retiring = bool(request.data.get("include_retiring", True))
    include_deprecated = bool(request.data.get("include_deprecated", True))
    include_param_changes = bool(request.data.get("include_param_changes", True))

    digest = build_manual_notification_digest(
        project_name,
        days_window=days_window,
        include_retiring=include_retiring,
        include_deprecated=include_deprecated,
        include_param_changes=include_param_changes,
    )

    return Response({
        "project": project_name,
        "to_name": digest["rep_name"],
        "to_email": digest["rep_email"],
        "email_missing": not bool(digest["rep_email"]),
        "subject": digest["subject"],
        "body": digest["body"],
        "html_body": digest["html_body"],
        "items_count": digest["items_count"],
    })


@api_view(["POST"])
def notifications_send(request):
    project_name = format_project_name(request.data.get("project", "Unassigned")) or "Unassigned"
    to_email = request.data.get("to_email", "").strip()
    to_name = request.data.get("to_name", "")
    subject = request.data.get("subject", "Model Lifecycle Notification")
    body = request.data.get("body", "")
    html_body = request.data.get("html_body") or None

    if not to_email:
        return Response({"error": "Recipient email is missing."}, status=http_status.HTTP_400_BAD_REQUEST)

    try:
        mode, delivery_status = send_email_notification(to_email, subject, body, html_body=html_body)
    except Exception as exc:
        NotificationLog.objects.create(
            project_name=project_name,
            recipient_name=to_name,
            recipient_email=to_email,
            subject=subject,
            body=body,
            delivery_mode="Graph",
            status="Failed",
        )
        return Response({"error": f"Send failed: {exc}"}, status=http_status.HTTP_502_BAD_GATEWAY)

    log = NotificationLog.objects.create(
        project_name=project_name,
        recipient_name=to_name,
        recipient_email=to_email,
        subject=subject,
        body=body,
        delivery_mode=mode,
        status=delivery_status,
    )
    return Response({
        "id": log.id,
        "status": log.status,
        "delivery_mode": log.delivery_mode,
        "sent_at": log.sent_at.isoformat(),
    })


@api_view(["POST"])
def notifications_send_due(request):
    days_window = int(request.data.get("days_window", 60))
    include_retiring = bool(request.data.get("include_retiring", True))
    include_deprecated = bool(request.data.get("include_deprecated", True))
    include_param_changes = bool(request.data.get("include_param_changes", True))

    projects = sorted(
        {
            format_project_name(p)
            for p in DeploymentInventory.objects.values_list("project_name", flat=True)
            if p and p.strip()
        },
        key=str.casefold,
    )
    results = []
    sent_count = 0
    skipped_count = 0
    failed_count = 0

    for proj in projects:
        digest = build_manual_notification_digest(
            proj,
            days_window=days_window,
            include_retiring=include_retiring,
            include_deprecated=include_deprecated,
            include_param_changes=include_param_changes,
        )
        if digest["items_count"] == 0:
            skipped_count += 1
            continue

        rep_name = digest["rep_name"]
        rep_email = digest["rep_email"]
        if not rep_email:
            skipped_count += 1
            results.append({"project": proj, "status": "Skipped", "reason": "Recipient email missing"})
            continue

        subject = digest["subject"]
        body = digest["body"]
        html_body = digest["html_body"]

        try:
            mode, delivery_status = send_email_notification(rep_email, subject, body, html_body=html_body)
        except Exception as exc:
            failed_count += 1
            NotificationLog.objects.create(
                project_name=proj,
                recipient_name=rep_name,
                recipient_email=rep_email,
                subject=subject,
                body=body,
                delivery_mode="Graph",
                status="Failed",
            )
            results.append({"project": proj, "email": rep_email, "status": "Failed", "error": str(exc)})
            continue

        NotificationLog.objects.create(
            project_name=proj,
            recipient_name=rep_name,
            recipient_email=rep_email,
            subject=subject,
            body=body,
            delivery_mode=mode,
            status=delivery_status,
        )
        sent_count += 1
        results.append({"project": proj, "email": rep_email, "status": delivery_status, "delivery_mode": mode})

    return Response({
        "sent_count": sent_count,
        "skipped_count": skipped_count,
        "failed_count": failed_count,
        "results": results,
    })


@api_view(["GET"])
def notifications_log(request):
    days_window = int(request.GET.get("days_window", 60))
    projects = sorted(
        {
            format_project_name(p)
            for p in DeploymentInventory.objects.values_list("project_name", flat=True)
            if p and p.strip()
        },
        key=str.casefold,
    )
    sent_projects = {
        format_project_name(p).casefold()
        for p in NotificationLog.objects.filter(status="Sent").values_list("project_name", flat=True)
        if p and p.strip()
    }
    next_digest = []
    for proj in projects:
        digest = build_manual_notification_digest(proj, days_window=days_window)
        if digest["items_count"] == 0:
            continue

        rep_name = digest["rep_name"]
        rep_email = digest["rep_email"]
        if proj.casefold() in sent_projects:
            digest_status = "Sent"
        elif rep_email:
            digest_status = "Ready"
        else:
            digest_status = "Email missing"
        next_digest.append({
            "project": proj,
            "representative": rep_name,
            "email": rep_email,
            "items": digest["items_count"],
            "status": digest_status,
        })

    logs = [
        {
            "id": l.id,
            "project": format_project_name(l.project_name),
            "recipient_email": l.recipient_email,
            "subject": l.subject,
            "delivery_mode": l.delivery_mode,
            "status": l.status,
            "sent_at": l.sent_at.strftime("%Y-%m-%d %H:%M"),
        }
        for l in NotificationLog.objects.all()[:20]
    ]
    return Response({"next_digest": next_digest, "logs": logs})


def _issue_auth_token(user):
    signer = TimestampSigner()
    return signer.sign(str(user.pk))


def _normalize_and_validate_email(raw_email):
    email = (raw_email or "").strip().lower()
    if not email:
        raise ValidationError("Email is required.")
    validate_email(email)
    return email


@api_view(["POST"])
def login_view(request):
    try:
        email = _normalize_and_validate_email(request.data.get("email"))
    except ValidationError:
        return Response(
            {"error": "Please enter a valid email address."},
            status=http_status.HTTP_400_BAD_REQUEST,
        )

    password = request.data.get("password") or ""
    if not password:
        return Response(
            {"error": "Password is required."},
            status=http_status.HTTP_400_BAD_REQUEST,
        )

    user = User.objects.filter(email__iexact=email).first()
    if not user or not user.is_active or not user.check_password(password):
        return Response(
            {"error": "Invalid email or password."},
            status=http_status.HTTP_401_UNAUTHORIZED,
        )

    return Response({
        "token": _issue_auth_token(user),
        "user": {"email": user.email},
    })


@api_view(["POST"])
def register_view(request):
    try:
        email = _normalize_and_validate_email(request.data.get("email"))
    except ValidationError:
        return Response(
            {"error": "Please enter a valid email address."},
            status=http_status.HTTP_400_BAD_REQUEST,
        )

    password = request.data.get("password") or ""
    if len(password) < 6:
        return Response(
            {"error": "Password must be at least 6 characters."},
            status=http_status.HTTP_400_BAD_REQUEST,
        )

    if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
        return Response(
            {"error": "An account with this email already exists."},
            status=http_status.HTTP_409_CONFLICT,
        )

    user = User.objects.create_user(username=email, email=email, password=password)
    return Response(
        {
            "token": _issue_auth_token(user),
            "user": {"email": user.email},
        },
        status=http_status.HTTP_201_CREATED,
    )