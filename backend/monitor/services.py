
from datetime import date, datetime
import html
import json
import os
import re
import pandas as pd
import requests
from django.core.cache import cache
from django.db import transaction
from openpyxl import load_workbook
from .models import DeploymentInventory, ApiParameterChange, NotificationLog

# Public Azure OpenAPI Chat Completions spec snapshots (no Azure login required)
DEFAULT_PREVIOUS_SPEC_URL = (
    "https://raw.githubusercontent.com/Azure/azure-rest-api-specs/main/"
    "specification/cognitiveservices/data-plane/OpenAIInference/stable/2024-10-21/inference.json"
)
DEFAULT_LATEST_SPEC_URL = (
    "https://raw.githubusercontent.com/Azure/azure-rest-api-specs/main/"
    "specification/ai/data-plane/OpenAI.v1/azure-v1-v1-generated.json"
)

FEED_URL = "https://deprecations.info/v1/feed.json"

EXCEL_SHEET = "Azure Services"

REQUIRED_COLUMNS = {"model id", "version-name", "project-name"}


def normalize_model_id(value):
    """Normalize model IDs for case-insensitive matching."""

    if pd.isna(value):
        return None

    return str(value).strip().casefold()


def format_project_name(value):
    """Ensure a project name starts with an uppercase letter while preserving existing casing."""
    name = str(value or "").strip()
    if not name:
        return ""
    return name[0].upper() + name[1:]


def calculate_risk(shutdown_date):
    """Calculate lifecycle risk based on shutdown date."""

    if not shutdown_date:
        return "Unknown", None

    try:
        shutdown = date.fromisoformat(str(shutdown_date)[:10])
        days_remaining = (shutdown - date.today()).days

    except (ValueError, TypeError):
        return "Unknown", None

    if days_remaining < 0:
        risk = "Withdrawn"
    elif days_remaining <= 7:
        risk = "Critical"
    elif days_remaining <= 30:
        risk = "High"
    elif days_remaining <= 90:
        risk = "Medium"
    else:
        risk = "Low"

    return risk, days_remaining


def fetch_azure_deprecations(include_all_providers=False):
    """Fetch model deprecation information from deprecations.info (Azure-only or all providers)."""

    response = requests.get(FEED_URL, timeout=30)
    response.raise_for_status()

    feed = response.json()

    if not isinstance(feed.get("items"), list):
        raise ValueError("Unexpected deprecation feed structure.")

    records = []

    for item in feed.get("items", []):

        metadata = item.get("_deprecation") or {}

        provider = str(
            metadata.get("provider") or ""
        ).casefold()

        if not include_all_providers and "azure" not in provider:
            continue

        model_id = metadata.get("model_id")

        if not model_id:
            continue

        shutdown_date = metadata.get("shutdown_date")

        risk, days_remaining = calculate_risk(shutdown_date)

        records.append({
            "title": item.get("title"),
            "provider": metadata.get("provider"),
            "model_id": model_id,
            "shutdown_date": shutdown_date,
            "deprecation_date": metadata.get("deprecation_date"),
            "replacement_models": metadata.get("replacement_models"),
            "risk": risk,
            "days_remaining": days_remaining,
            "source_url": item.get("url")
        })

    return records


def fetch_all_deprecations():
    """Fetch deprecation records across all providers (OpenAI, Azure, Anthropic, Google, Cohere, etc.)."""
    return fetch_azure_deprecations(include_all_providers=True)


def read_excel_models(excel_file):
    """Read model IDs from the Azure Services worksheet."""

    df = pd.read_excel(
        excel_file,
        sheet_name=EXCEL_SHEET,
        engine="openpyxl"
    )

    df.columns = [
        str(column).strip().casefold()
        for column in df.columns
    ]

    missing_columns = REQUIRED_COLUMNS - set(df.columns)

    if missing_columns:
        raise ValueError(
            f"Missing Excel columns: {', '.join(sorted(missing_columns))}"
        )

    df = df[["model id", "version-name", "project-name"]].copy()

    df["model id"] = df["model id"].apply(normalize_model_id)
    df["project-name"] = df["project-name"].apply(
        lambda value: format_project_name(value) if pd.notna(value) and str(value).strip() else None
    )

    df = df.dropna(subset=["model id"])

    return df.drop_duplicates(subset=["model id", "project-name"])


def match_deprecated_models(excel_models, azure_records):
    """Match Excel model IDs against Azure deprecation records."""

    excel_model_ids = set(excel_models["model id"])
    project_names_by_model = (
        excel_models.groupby("model id")["project-name"]
        .agg(lambda names: list(dict.fromkeys(name for name in names if name)))
        .to_dict()
    )

    matched_records = []
    matched_ids = set()

    for record in azure_records:

        api_model_id = normalize_model_id(record["model_id"])

        if api_model_id in excel_model_ids:
            matched_records.append({
                **record,
                "project_name": ", ".join(
                    project_names_by_model.get(api_model_id, [])
                ) or None
            })
            matched_ids.add(api_model_id)

    unmatched_ids = excel_model_ids - matched_ids

    return {
        "total_excel_models": len(excel_model_ids),
        "matched_count": len(matched_ids),
        "matched_records_count": len(matched_records),
        "unmatched_count": len(unmatched_ids),
        "matched_models": matched_records,
        "unmatched_models": sorted(unmatched_ids)
    }


def process_excel_file(excel_file):
    """Complete Excel-to-deprecation matching workflow."""

    excel_models = read_excel_models(excel_file)

    azure_records = fetch_azure_deprecations()

    results = match_deprecated_models(
        excel_models,
        azure_records
    )

    return results


def _parse_iso_date(val):
    if not val:
        return None
    try:
        return date.fromisoformat(str(val)[:10])
    except (ValueError, TypeError):
        return None


_VERSION_SUFFIX_RE = re.compile(r"[-:@](?:\d{4}-\d{2}-\d{2}|\d{8})$")


def _normalize_provider(value):
    p = str(value or "").strip().casefold()
    if not p:
        return ""
    if "azure" in p:
        return "azure"
    if "openai" in p:
        return "openai"
    if "anthropic" in p or "claude" in p:
        return "anthropic"
    if "google" in p or "gemini" in p or "vertex" in p:
        return "google"
    if "cohere" in p:
        return "cohere"
    if "groq" in p:
        return "groq"
    if "xai" in p or "x-ai" in p or "grok" in p:
        return "xai"
    if "fireworks" in p:
        return "fireworks"
    if "aws" in p or "bedrock" in p:
        return "aws"
    return p


def _infer_provider_from_model(model_name):
    m = normalize_model_id(model_name) or ""
    short = m.rsplit("/", 1)[-1]
    if short.startswith(("gpt-", "o1", "o3", "o4", "chatgpt-", "whisper", "tts-", "text-embedding", "dall-e", "codex-")):
        return "OpenAI"
    if short.startswith("claude"):
        return "Anthropic"
    if short.startswith(("gemini", "gemma", "palm", "imagen")):
        return "Google"
    if short.startswith(("command", "embed-", "rerank-", "c4ai-")):
        return "Cohere"
    if short.startswith("grok"):
        return "xAI"
    if short.startswith(("llama", "meta-llama")):
        return "Meta"
    if short.startswith("deepseek"):
        return "DeepSeek"
    if short.startswith(("mistral", "codestral", "ministral", "pixtral")):
        return "Mistral"
    return ""


def _clean_cell_value(val):
    if val is None:
        return ""
    if isinstance(val, datetime):
        if val.hour == 0 and val.minute == 0 and val.second == 0 and val.microsecond == 0:
            return val.date().isoformat()
        return val.isoformat(sep=" ")
    if isinstance(val, date):
        return val.isoformat()
    return str(val).strip()


def _clean_version(value):
    s = _clean_cell_value(value)
    if s.endswith(" 00:00:00"):
        s = s[:-9].strip()
    if s.casefold() in {"n/a", "na", "none", "null", "-"}:
        return ""
    return s


def _version_forms(model_version):
    v = _clean_version(model_version)
    if not v:
        return []
    forms = [v]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        forms.append(v.replace("-", ""))
    elif re.fullmatch(r"\d{8}", v):
        forms.append(f"{v[:4]}-{v[4:6]}-{v[6:8]}")
    return list(dict.fromkeys(forms))


def _normalize_header(value):
    return re.sub(r"[\s_-]+", " ", str(value or "").strip().lower()).strip()


def build_deprecation_matcher():
    """Fetch deprecations across all providers once and return a (model_name, model_version, provider) -> lifecycle dict matcher."""
    try:
        records = fetch_all_deprecations()
    except Exception:
        records = []

    by_raw_prov_model = {}
    by_prov_model = {}
    by_model = {}
    by_raw_prov_base = {}
    by_prov_base = {}
    versioned_bases_by_prov = {}
    versioned_bases_any = set()
    all_bases_by_prov = {}

    def _index_entry(rec, use_short=False):
        raw_prov = str(rec.get("provider") or "").strip().casefold()
        norm_prov = _normalize_provider(rec.get("provider"))
        full_key = normalize_model_id(rec.get("model_id"))
        if not full_key:
            return
        if use_short:
            if "/" not in full_key:
                return
            key = full_key.rsplit("/", 1)[-1]
        else:
            key = full_key

        base_key = _VERSION_SUFFIX_RE.sub("", key)
        is_versioned = base_key != key

        if raw_prov:
            by_raw_prov_model.setdefault((raw_prov, key), rec)
            prev = by_raw_prov_base.get((raw_prov, base_key))
            if prev is None or str(rec.get("shutdown_date") or "") > str(prev.get("shutdown_date") or ""):
                by_raw_prov_base[(raw_prov, base_key)] = rec
        if norm_prov:
            by_prov_model.setdefault((norm_prov, key), rec)
            all_bases_by_prov.setdefault(norm_prov, set()).add(base_key)
            if is_versioned:
                versioned_bases_by_prov.setdefault(norm_prov, set()).add(base_key)
            prev = by_prov_base.get((norm_prov, base_key))
            if prev is None or str(rec.get("shutdown_date") or "") > str(prev.get("shutdown_date") or ""):
                by_prov_base[(norm_prov, base_key)] = rec

        by_model.setdefault(key, rec)
        if is_versioned:
            versioned_bases_any.add(base_key)

    for rec in records:
        _index_entry(rec, use_short=False)
    for rec in records:
        _index_entry(rec, use_short=True)

    def match(model_name, model_version="", provider=""):
        m = normalize_model_id(model_name)
        if not m:
            return {"status": "Active", "deprecated_date": None, "retirement_date": None, "successor": "", "provider": ""}

        model_forms = list(dict.fromkeys([m, m.rsplit("/", 1)[-1]]))
        base_key = _VERSION_SUFFIX_RE.sub("", model_forms[-1])
        ver_forms = _version_forms(model_version)

        versioned_candidates = []
        for mf in model_forms:
            for vf in ver_forms:
                vf_norm = vf.casefold()
                versioned_candidates.extend([
                    normalize_model_id(f"{mf}:{vf}"),
                    normalize_model_id(f"{mf}-{vf}"),
                    normalize_model_id(f"{mf}@{vf}"),
                ])
                if mf.endswith(f"-{vf_norm}") or mf.endswith(f":{vf_norm}") or mf.endswith(f"@{vf_norm}"):
                    versioned_candidates.append(mf)
        versioned_candidates = list(dict.fromkeys(c for c in versioned_candidates if c))
        base_candidates = [c for c in model_forms if c]

        raw_prov = str(provider or "").strip().casefold()
        norm_prov = _normalize_provider(provider)

        def _lookup_prov(cands):
            for c in cands:
                if raw_prov and (raw_prov, c) in by_raw_prov_model:
                    return by_raw_prov_model[(raw_prov, c)]
                if norm_prov and (norm_prov, c) in by_prov_model:
                    return by_prov_model[(norm_prov, c)]
            return None

        rec = None
        if norm_prov:
            if versioned_candidates:
                rec = _lookup_prov(versioned_candidates)
            if rec is None and (not ver_forms or base_key not in versioned_bases_by_prov.get(norm_prov, set())):
                rec = _lookup_prov(base_candidates)
            if rec is None and not ver_forms:
                if raw_prov and (raw_prov, base_key) in by_raw_prov_base:
                    rec = by_raw_prov_base[(raw_prov, base_key)]
                elif (norm_prov, base_key) in by_prov_base:
                    rec = by_prov_base[(norm_prov, base_key)]
            # Only cross-match another provider when the specified provider has no entries at all for this model
            if rec is None and base_key not in all_bases_by_prov.get(norm_prov, set()):
                if versioned_candidates:
                    rec = next((by_model[c] for c in versioned_candidates if c in by_model), None)
                if rec is None and (not ver_forms or base_key not in versioned_bases_any):
                    rec = next((by_model[c] for c in base_candidates if c in by_model), None)
        else:
            if versioned_candidates:
                rec = next((by_model[c] for c in versioned_candidates if c in by_model), None)
            if rec is None and (not ver_forms or base_key not in versioned_bases_any):
                rec = next((by_model[c] for c in base_candidates if c in by_model), None)

        if not rec:
            return {"status": "Active", "deprecated_date": None, "retirement_date": None, "successor": "", "provider": ""}

        dep_date = _parse_iso_date(rec.get("deprecation_date"))
        ret_date = _parse_iso_date(rec.get("shutdown_date"))
        today = date.today()
        if ret_date:
            status = "Unsupported" if ret_date < today else "Retiring"
        elif dep_date:
            status = "Unsupported" if dep_date < today else "Retiring"
        else:
            status = "Active"

        repl = rec.get("replacement_models") or ""
        if isinstance(repl, list):
            repl = ", ".join(str(x) for x in repl if x)

        return {
            "status": status,
            "deprecated_date": dep_date,
            "retirement_date": ret_date,
            "successor": str(repl),
            "provider": str(rec.get("provider") or ""),
        }

    return match


def ingest_inventory_excel(file_obj, match_deprecations_fn=None):
    """
    Reads .xlsx with columns:
    Project, Model, Deployment ID, Version, Provider (or Azure Service), Region, API Version, Rep Name, Rep Email
    Adds new deployments without deleting or updating existing inventory rows.
    """
    if match_deprecations_fn is None:
        match_deprecations_fn = build_deprecation_matcher()
    wb = load_workbook(file_obj, data_only=True)
    ws = wb[EXCEL_SHEET] if EXCEL_SHEET in wb.sheetnames else wb.active
    header_row = next(ws.iter_rows(min_row=1, max_row=1), None)
    if not header_row:
        raise ValueError("The uploaded Excel sheet is empty.")

    header_index = {}
    for idx, cell in enumerate(header_row):
        norm_h = _normalize_header(cell.value)
        if norm_h and norm_h not in header_index:
            header_index[norm_h] = idx

    def col(row_vals, *names):
        for name in names:
            norm_name = _normalize_header(name)
            if norm_name in header_index:
                idx = header_index[norm_name]
                if idx < len(row_vals):
                    val = _clean_cell_value(row_vals[idx])
                    if val:
                        return val
        return ""

    parsed_rows = []
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not any(cell is not None and str(cell).strip() != "" for cell in row):
            continue
        raw_projects = col(row, "project", "project_name", "project-name")
        projects = [format_project_name(p) for p in raw_projects.split(",") if p.strip()] or ["Unassigned"]
        model_name = col(row, "model", "model_name", "model id", "model_id", "model-id")
        model_version = _clean_version(col(row, "version", "model_version", "version-name", "version name"))
        if not model_name:
            continue

        excel_provider = col(
            row,
            "provider",
            "model provider",
            "model_provider",
            "provider name",
            "provider_name",
            "cloud provider",
            "service provider",
            "vendor",
            "azure service",
            "azure_service",
            "service",
        )
        explicit_dep_id = col(row, "deployment id", "deployment_id", "deployment")
        region_val = col(row, "region")
        api_version_val = _clean_version(col(row, "api version", "api_version"))
        rep_name_val = col(row, "rep name", "rep_name", "representative", "rep-name", "representative name", "representative-name", "owner")
        rep_email_val = col(row, "rep email", "rep_email", "email", "rep-email", "representative email", "representative-email", "owner email")
        if not rep_email_val and "@" in rep_name_val:
            rep_email_val = rep_name_val
            rep_name_val = rep_name_val.split("@")[0]

        try:
            lifecycle_info = match_deprecations_fn(model_name, model_version, excel_provider)
        except TypeError:
            lifecycle_info = match_deprecations_fn(model_name, model_version)

        provider_val = (
            excel_provider
            or lifecycle_info.get("provider")
            or _infer_provider_from_model(model_name)
            or "Unknown"
        )

        for project_name in projects:
            if explicit_dep_id:
                deployment_id = explicit_dep_id if len(projects) == 1 else f"{explicit_dep_id}-{project_name.lower().replace(' ', '-')}"
            else:
                deployment_id = f"{project_name}-{model_name}-{model_version or 'default'}".lower().replace(" ", "-")

            parsed_rows.append({
                "deployment_id": deployment_id,
                "defaults": {
                    "project_name": project_name,
                    "model_name": model_name,
                    "model_version": model_version,
                    "azure_service": provider_val,
                    "region": region_val,
                    "api_version": api_version_val,
                    "rep_name": rep_name_val,
                    "rep_email": rep_email_val,
                    "lifecycle_status": lifecycle_info.get("status", "Active"),
                    "deprecated_date": lifecycle_info.get("deprecated_date"),
                    "retirement_date": lifecycle_info.get("retirement_date"),
                    "successor_model": lifecycle_info.get("successor", ""),
                },
            })

    if not parsed_rows:
        raise ValueError("No valid deployment rows found in the uploaded Excel file.")

    saved_count = 0
    skipped_count = 0
    with transaction.atomic():
        existing_ids = set(
            DeploymentInventory.objects.values_list("deployment_id", flat=True)
        )
        for item in parsed_rows:
            deployment_id = item["deployment_id"]
            if deployment_id in existing_ids:
                skipped_count += 1
                continue

            DeploymentInventory.objects.create(
                deployment_id=deployment_id,
                **item["defaults"],
            )
            existing_ids.add(deployment_id)
            saved_count += 1

    if saved_count:
        sync_api_parameter_affected_models()

    return {"saved_count": saved_count, "skipped_count": skipped_count}


def _resolve_schema_ref(openapi_json, ref):
    if not ref or not ref.startswith("#/"):
        return {}
    node = openapi_json
    for part in ref.lstrip("#/").split("/"):
        node = node.get(part, {}) if isinstance(node, dict) else {}
    return node if isinstance(node, dict) else {}


def _collect_schema_properties(openapi_json, schema, seen=None):
    """Collect properties and required field names across direct schemas and allOf compositions."""
    if not isinstance(schema, dict):
        return {}, []
    if seen is None:
        seen = set()
    props = {}
    required = list(schema.get("required") or [])
    for item in schema.get("allOf") or []:
        if not isinstance(item, dict):
            continue
        sub = item
        if "$ref" in item:
            ref = item["$ref"]
            if ref in seen:
                continue
            seen = seen | {ref}
            sub = _resolve_schema_ref(openapi_json, ref)
        sub_props, sub_req = _collect_schema_properties(openapi_json, sub, seen)
        props.update(sub_props)
        for req_name in sub_req:
            if req_name not in required:
                required.append(req_name)
    if isinstance(schema.get("properties"), dict):
        props.update(schema["properties"])
    return props, required


def _normalize_property_schema(openapi_json, prop_schema):
    """Normalize OpenAPI 3.0/3.2 property schemas by resolving $ref and nullable anyOf/oneOf types."""
    if not isinstance(prop_schema, dict):
        return {}
    normalized = dict(prop_schema)

    def _inspect(node, seen):
        if not isinstance(node, dict):
            return None, None
        if "$ref" in node:
            ref = node["$ref"]
            if ref in seen:
                return None, None
            return _inspect(_resolve_schema_ref(openapi_json, ref), seen | {ref})
        node_type = node.get("type")
        if isinstance(node_type, list):
            non_null = [t for t in node_type if t != "null"]
            node_type = non_null[0] if len(non_null) == 1 else "|".join(non_null) or None
        node_enum = node.get("enum")
        if node_type or node_enum:
            return node_type, node_enum
        for combiner in ("anyOf", "oneOf", "allOf"):
            branches = node.get(combiner)
            if not isinstance(branches, list):
                continue
            types = []
            enums = None
            for branch in branches:
                bt, be = _inspect(branch, seen)
                if bt and bt != "null" and bt not in types:
                    types.append(bt)
                if be and enums is None:
                    enums = be
            if types:
                resolved_type = types[0] if len(types) == 1 else "|".join(types)
                return resolved_type, (enums if len(types) == 1 else None)
        if "properties" in node or "additionalProperties" in node or "unevaluatedProperties" in node:
            return "object", node_enum
        return None, node_enum

    if not normalized.get("type") or "enum" not in normalized:
        inferred_type, inferred_enum = _inspect(prop_schema, set())
        if not normalized.get("type") and inferred_type:
            normalized["type"] = inferred_type
        if "enum" not in normalized and inferred_enum:
            normalized["enum"] = inferred_enum
    return normalized


def _extract_chat_request_properties(openapi_json):
    """Extract request body properties for Chat Completions from an Azure OpenAPI JSON."""
    schemas = openapi_json.get("components", {}).get("schemas", {}) or openapi_json.get("definitions", {})
    for key in (
        "CreateChatCompletionRequest",
        "createChatCompletionRequest",
        "ChatCompletionsRequest",
        "ChatCompletions",
        "ChatCompletionsOptions",
    ):
        if key in schemas:
            props, req = _collect_schema_properties(openapi_json, schemas[key])
            if props:
                return {k: _normalize_property_schema(openapi_json, v) for k, v in props.items()}, req

    # Fallback: inspect paths ending with /chat/completions
    for path_key, path_item in (openapi_json.get("paths") or {}).items():
        if not path_key.endswith("/chat/completions") or not isinstance(path_item, dict):
            continue
        post_op = path_item.get("post") or {}
        req_schema = (
            post_op.get("requestBody", {}).get("content", {}).get("application/json", {}).get("schema")
        )
        if not req_schema:
            for param in post_op.get("parameters", []):
                if param.get("in") == "body":
                    req_schema = param.get("schema")
                    break
        if isinstance(req_schema, dict):
            if "$ref" in req_schema:
                req_schema = _resolve_schema_ref(openapi_json, req_schema["$ref"])
            props, req = _collect_schema_properties(openapi_json, req_schema)
            if props:
                return {k: _normalize_property_schema(openapi_json, v) for k, v in props.items()}, req
    return {}, []


FALLBACK_PREVIOUS_SPEC = {
    "info": {"version": "2024-10-21"},
    "components": {
        "schemas": {
            "CreateChatCompletionRequest": {
                "required": ["messages"],
                "properties": {
                    "messages": {"type": "array"},
                    "temperature": {"type": "number"},
                    "top_p": {"type": "number"},
                    "max_tokens": {"type": "integer", "deprecated": False},
                    "max_completion_tokens": {"type": "integer"},
                    "frequency_penalty": {"type": "number"},
                    "presence_penalty": {"type": "number"},
                    "data_sources": {"type": "array"},
                    "seed": {"type": "integer"},
                    "user": {"type": "string"},
                    "response_format": {"type": "object"},
                    "function_call": {"type": "string|object", "deprecated": True},
                    "functions": {"type": "array", "deprecated": True},
                },
            }
        }
    },
}

FALLBACK_LATEST_SPEC = {
    "info": {"version": "v1"},
    "components": {
        "schemas": {
            "CreateChatCompletionRequest": {
                "required": ["messages", "model"],
                "properties": {
                    "messages": {"type": "array"},
                    "model": {"type": "string"},
                    "temperature": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 2,
                        "default": 1,
                        "description": "Controls how random the next-token sampling is. Lower values give more repeatable answers, higher values give more varied ones.",
                    },
                    "top_p": {
                        "type": "number",
                        "minimum": 0,
                        "maximum": 1,
                        "default": 1,
                        "description": "Nucleus sampling cutoff. Only tokens whose cumulative probability reaches top_p are considered.",
                    },
                    "max_tokens": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 16384,
                        "deprecated": True,
                        "description": "Legacy cap on generated completion tokens. Prefer max_completion_tokens on newer and reasoning models.",
                    },
                    "max_completion_tokens": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 128000,
                        "description": "Upper bound on generated completion tokens, including reasoning tokens on reasoning models.",
                    },
                    "frequency_penalty": {
                        "type": "number",
                        "minimum": -2,
                        "maximum": 2,
                        "default": 0,
                        "description": "Penalizes new tokens based on how frequently they have appeared in the text so far.",
                    },
                    "presence_penalty": {
                        "type": "number",
                        "minimum": -2,
                        "maximum": 2,
                        "default": 0,
                        "description": "Penalizes tokens that have already appeared, encouraging the model to introduce new topics.",
                    },
                    "reasoning_effort": {
                        "type": "string",
                        "enum": ["none", "minimal", "low", "medium", "high", "xhigh"],
                        "default": "medium",
                        "description": "Controls how much reasoning compute a reasoning model spends before answering.",
                    },
                    "seed": {
                        "type": "integer",
                        "deprecated": True,
                        "description": "Enables best-effort deterministic sampling when paired with identical inputs and parameters.",
                    },
                    "user": {
                        "type": "string",
                        "deprecated": True,
                        "description": "Legacy end-user identifier; deprecated in favor of safety_identifier and prompt_cache_key.",
                    },
                    "safety_identifier": {"type": "string"},
                    "response_format": {
                        "type": "object",
                        "enum": ["text", "json_object", "json_schema"],
                        "default": "text",
                        "description": "Forces model output into plain text, a JSON object, or a strict JSON Schema.",
                    },
                    "function_call": {"type": "string|object", "deprecated": True},
                    "functions": {"type": "array", "deprecated": True},
                    "verbosity": {
                        "type": "string",
                        "enum": ["low", "medium", "high"],
                        "description": "Constrains the verbosity of the model's response.",
                    },
                    "store": {"type": "boolean"},
                },
            }
        }
    },
}


def _fetch_openrouter_param_models(max_per_provider=4):
    """Fetch live model -> supported_parameters mapping from OpenRouter API (cached 1 hour)."""
    cache_key = (
        "openrouter_param_models_map_v3"
        if max_per_provider == 4
        else f"openrouter_param_models_map_v3_{max_per_provider or 'all'}"
    )
    cached = cache.get(cache_key)
    if cached is not None:
        return cached

    priority_prefixes = ("openai/", "anthropic/", "google/", "mistralai/", "cohere/", "meta-llama/")

    def _provider_rank(model_id):
        for idx, prefix in enumerate(priority_prefixes):
            if model_id.startswith(prefix):
                return idx
        return len(priority_prefixes)

    param_models = {}
    seen_per_param = {}
    try:
        models = cache.get("openrouter_raw_models_v1")
        if models is None:
            resp = requests.get("https://openrouter.ai/api/v1/models", timeout=15)
            resp.raise_for_status()
            models = resp.json().get("data", [])
            cache.set("openrouter_raw_models_v1", models, 60 * 60)
        models = sorted(models, key=lambda m: (_provider_rank(str(m.get("id", ""))), m.get("id", "")))

        # Skip :batch/:free noise; optionally cap per provider for the Parameter Guide UI
        per_provider_count = {}
        for model in models:
            model_id = str(model.get("id", ""))
            if ":" in model_id:
                continue
            provider = model_id.split("/")[0] if "/" in model_id else "other"
            short_name = model_id.split("/")[-1] if "/" in model_id else model_id
            if not short_name:
                continue
            for param in model.get("supported_parameters") or []:
                counts = per_provider_count.setdefault(param, {})
                if max_per_provider is not None and counts.get(provider, 0) >= max_per_provider:
                    continue
                seen = seen_per_param.setdefault(param, set())
                if short_name not in seen:
                    seen.add(short_name)
                    param_models.setdefault(param, []).append(short_name)
                    counts[provider] = counts.get(provider, 0) + 1
    except Exception:
        return {}

    cache.set(cache_key, param_models, 60 * 60)
    return param_models


NON_CHAT_MODEL_RE = re.compile(
    r"(?:^|[-_/:.\s])("
    r"embed|embedding|embeddings|"
    r"whisper|tts|transcribe|"
    r"dall-e|gpt-image|imagen|lyria|veo|sora|"
    r"moderation|rerank"
    r")(?:$|[-_/:.\s\d])",
    re.IGNORECASE,
)


def is_chat_completion_model(model_name):
    """Return True if a model name represents a chat/text-completion model rather than embedding/audio/image."""
    name = (model_name or "").strip()
    if not name:
        return False
    return not bool(NON_CHAT_MODEL_RE.search(name))


def _inventory_chat_models():
    """Return distinct chat-completion-eligible model names from DeploymentInventory."""
    return [
        name
        for name in DeploymentInventory.objects.values_list("model_name", flat=True).distinct()
        if is_chat_completion_model(name)
    ]


def _models_for_parameter(param):
    """Resolve models supporting a Chat Completions parameter via OpenRouter, falling back to chat inventory models."""
    param_map = _fetch_openrouter_param_models(max_per_provider=None)
    if param_map.get(param):
        return param_map[param]
    inventory_models = _inventory_chat_models()
    if inventory_models:
        return inventory_models
    return ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini"]


def sync_api_parameter_affected_models():
    """Refresh stored ApiParameterChange.affected_models when inventory changes."""
    changes = list(ApiParameterChange.objects.all())
    if not changes:
        return
    param_map = _fetch_openrouter_param_models(max_per_provider=None)
    if not param_map:
        return
    inventory_models = _inventory_chat_models()
    for change in changes:
        if param_map.get(change.parameter_name):
            new_models = param_map[change.parameter_name]
        elif inventory_models:
            new_models = inventory_models
        else:
            continue
        if change.affected_models != new_models:
            change.affected_models = new_models
            change.save(update_fields=["affected_models"])


def match_deployments_for_api_change(change, deployments=None):
    """Return Excel inventory deployments and distinct Excel model names matching an ApiParameterChange."""
    if deployments is None:
        deployments = DeploymentInventory.objects.all()

    affected_set = {
        normalize_model_id(model)
        for model in (change.affected_models or [])
        if normalize_model_id(model)
    }
    if not affected_set:
        return [], []

    matched_deployments = []
    matched_models_by_key = {}
    for dep in deployments:
        if not is_chat_completion_model(dep.model_name):
            continue
        base_name = normalize_model_id(dep.model_name)
        if not base_name:
            continue
        candidates = [base_name]
        for ver in _version_forms(dep.model_version):
            ver_norm = ver.casefold()
            candidates.extend([
                f"{base_name}-{ver_norm}",
                f"{base_name}:{ver_norm}",
                f"{base_name}@{ver_norm}",
            ])
        if any(cand in affected_set for cand in candidates):
            matched_deployments.append(dep)
            matched_models_by_key.setdefault(base_name, dep.model_name)

    matched_models = sorted(matched_models_by_key.values(), key=lambda name: name.casefold())
    return matched_deployments, matched_models


def _format_countdown_text(retirement_date, today):
    days = (retirement_date - today).days
    if days == 0:
        return f"Retires today (0 days remaining, {retirement_date.isoformat()})"
    if days < 0:
        overdue = abs(days)
        unit = "day" if overdue == 1 else "days"
        return f"Past retirement date by {overdue} {unit} (retired {retirement_date.isoformat()})"
    unit = "day" if days == 1 else "days"
    return f"{days} {unit} remaining (retires {retirement_date.isoformat()})"


def get_project_rep(deployments):
    deps_list = list(deployments)
    rep_dep = next((d for d in deps_list if d.rep_email), None) or (deps_list[0] if deps_list else None)
    if not rep_dep:
        return "Project rep", ""
    proj_label = format_project_name(rep_dep.project_name) or "Project"
    name = rep_dep.rep_name or f"{proj_label} rep"
    email = rep_dep.rep_email or (name if "@" in name else "")
    if "@" in name and email == name:
        name = name.split("@")[0]
    return name, email


def build_manual_notification_digest(
    project_name,
    rep_name=None,
    days_window=60,
    include_retiring=True,
    include_deprecated=True,
    include_param_changes=True,
):
    """Build structured manual notification email content with model deprecations, countdowns, and successors."""
    today = date.today()
    display_project = format_project_name(project_name) or project_name
    deployments = list(DeploymentInventory.objects.filter(project_name__iexact=project_name))
    resolved_rep_name, rep_email = get_project_rep(deployments)
    if rep_name is None:
        rep_name = resolved_rep_name

    model_lines = []
    for deployment in deployments:
        model_label = (
            f"{deployment.model_name} (v{deployment.model_version})"
            if deployment.model_version
            else deployment.model_name
        )
        successor = deployment.successor_model or "TBD"
        if deployment.retirement_date and include_retiring:
            days = (deployment.retirement_date - today).days
            if days <= days_window:
                countdown = _format_countdown_text(deployment.retirement_date, today)
                model_lines.append(
                    f"{model_label} [Deployment: {deployment.deployment_id}] — "
                    f"Countdown: {countdown} | Successor: {successor}"
                )
        elif include_deprecated and deployment.lifecycle_status in (
            "Deprecated",
            "Retiring",
            "Unsupported",
        ):
            status_detail = (
                _format_countdown_text(deployment.retirement_date, today)
                if deployment.retirement_date
                else f"Status: {deployment.lifecycle_status}"
            )
            model_lines.append(
                f"{model_label} [Deployment: {deployment.deployment_id}] — "
                f"{status_detail} | Successor: {successor}"
            )

    items_count = len(model_lines)
    subject = f"Action needed: {items_count} item(s) in {display_project} affected"

    models_section = (
        "\n".join(f"• {line}" for line in model_lines)
        if model_lines
        else "• No models are scheduled for deprecation under current rules."
    )
    models_html_items = (
        "".join(f"<li>{html.escape(line)}</li>" for line in model_lines)
        if model_lines
        else "<li>No models are scheduled for deprecation under current rules.</li>"
    )

    body = (
        f"Hi {rep_name},\n\n"
        f"Here is the lifecycle update for project {display_project}:\n\n"
        "Models Going to Deprecate\n"
        "-------------------------\n"
        f"{models_section}\n\n"
        "Open the full report for migration steps.\n\n"
        "Regards,\nModel Lifecycle Team"
    )

    html_body = (
        '<div style="font-family: Arial, Helvetica, sans-serif; font-size: 14px; line-height: 1.6; color: #1e293b;">'
        f"<p>Hi {html.escape(rep_name)},</p>"
        f"<p>Here is the lifecycle update for project {html.escape(display_project)}:</p>"
        '<h3 style="margin: 18px 0 6px; font-size: 15px; font-weight: 700; color: #0f172a;">'
        "<strong>Models Going to Deprecate</strong></h3>"
        f'<ul style="margin: 0 0 14px; padding-left: 20px;">{models_html_items}</ul>'
        "<p>Open the full report for migration steps.</p>"
        "<p>Regards,<br/>Model Lifecycle Team</p>"
        "</div>"
    )

    return {
        "deployments": deployments,
        "rep_name": rep_name,
        "rep_email": rep_email,
        "model_lines": model_lines,
        "items_count": items_count,
        "subject": subject,
        "body": body,
        "html_body": html_body,
    }


def build_project_digest_items(
    project_name,
    days_window=60,
    include_retiring=True,
    include_deprecated=True,
    include_param_changes=True,
):
    """Build project reminder lines for retiring models and affected API changes."""
    today = date.today()
    deployments = list(DeploymentInventory.objects.filter(project_name__iexact=project_name))
    changes = list(ApiParameterChange.objects.filter(severity__in=["Breaking", "Warning"]))
    matched_ids_by_change = {}
    if include_param_changes:
        matched_ids_by_change = {
            change.id: {
                deployment.id
                for deployment in match_deployments_for_api_change(change, deployments)[0]
            }
            for change in changes
        }

    lines = []
    for deployment in deployments:
        if deployment.retirement_date and include_retiring:
            days = (deployment.retirement_date - today).days
            if days <= days_window:
                lines.append(
                    f"{deployment.deployment_id}: {deployment.model_name} "
                    f"{deployment.model_version} retires in {days} days. "
                    f"Successor: {deployment.successor_model or 'TBD'}."
                )
        elif include_deprecated and deployment.lifecycle_status in (
            "Deprecated",
            "Retiring",
            "Unsupported",
        ):
            lines.append(
                f"{deployment.deployment_id}: {deployment.model_name} "
                f"{deployment.model_version} is {deployment.lifecycle_status}. "
                f"Successor: {deployment.successor_model or 'TBD'}."
            )

        if include_param_changes:
            for change in changes:
                if deployment.id in matched_ids_by_change.get(change.id, set()):
                    lines.append(
                        f"{deployment.deployment_id}: {change.parameter_name} — "
                        f"{change.summary}."
                    )

    return deployments, lines


DEPRECATED_PARAM_REPLACEMENTS = {
    "max_tokens": "max_completion_tokens",
    "user": "safety_identifier",
    "function_call": "tool_choice",
    "functions": "tools",
}


def refresh_api_parameter_changes(prev_url=DEFAULT_PREVIOUS_SPEC_URL, latest_url=DEFAULT_LATEST_SPEC_URL):
    """Fetch two public Azure OpenAPI specs, diff Chat Completions parameters, and store ApiParameterChange rows."""
    try:
        r1 = requests.get(prev_url, timeout=15)
        r2 = requests.get(latest_url, timeout=15)
        r1.raise_for_status()
        r2.raise_for_status()
        prev_spec = r1.json()
        latest_spec = r2.json()
        prev_props, prev_req = _extract_chat_request_properties(prev_spec)
        latest_props, latest_req = _extract_chat_request_properties(latest_spec)
        if not prev_props or not latest_props:
            raise ValueError("Chat Completions properties not found in remote spec.")
    except Exception:
        prev_spec = FALLBACK_PREVIOUS_SPEC
        latest_spec = FALLBACK_LATEST_SPEC
        prev_props, prev_req = _extract_chat_request_properties(prev_spec)
        latest_props, latest_req = _extract_chat_request_properties(latest_spec)

    prev_ver = prev_spec.get("info", {}).get("version", "previous")
    latest_ver = latest_spec.get("info", {}).get("version", "latest")

    ApiParameterChange.objects.all().delete()
    changes = []

    # 1. Removed parameters -> Breaking
    for param in sorted(set(prev_props) - set(latest_props)):
        changes.append(
            ApiParameterChange.objects.create(
                parameter_name=param,
                change_type="removed",
                severity="Breaking",
                summary=f"{param} removed from Chat Completions",
                previous_version=prev_ver,
                latest_version=latest_ver,
                previous_snippet={"model": "", "messages": ["..."], param: "..."},
                latest_snippet={"model": "", "messages": ["..."]},
                affected_models=_models_for_parameter(param),
                spec_source=latest_url,
            )
        )

    # 2. Added parameters -> Info
    for param in sorted(set(latest_props) - set(prev_props)):
        changes.append(
            ApiParameterChange.objects.create(
                parameter_name=param,
                change_type="added",
                severity="Info",
                summary=f"Optional parameter {param} added",
                previous_version=prev_ver,
                latest_version=latest_ver,
                previous_snippet={"model": "", "messages": ["..."]},
                latest_snippet={"model": "", "messages": ["..."], param: "..."},
                affected_models=_models_for_parameter(param),
                spec_source=latest_url,
            )
        )

    # 3. Modified parameters (type, required, deprecated, default)
    for param in sorted(set(prev_props) & set(latest_props)):
        p_old, p_new = prev_props[param], latest_props[param]
        if p_old.get("type") != p_new.get("type"):
            changes.append(
                ApiParameterChange.objects.create(
                    parameter_name=param,
                    change_type="type_changed",
                    severity="Breaking",
                    summary=f"{param} type changed from {p_old.get('type')} to {p_new.get('type')}",
                    previous_version=prev_ver,
                    latest_version=latest_ver,
                    previous_snippet={param: p_old.get("type")},
                    latest_snippet={param: p_new.get("type")},
                    affected_models=_models_for_parameter(param),
                    spec_source=latest_url,
                )
            )
        elif param not in prev_req and param in latest_req:
            changes.append(
                ApiParameterChange.objects.create(
                    parameter_name=param,
                    change_type="required_changed",
                    severity="Breaking",
                    summary=f"{param} is now required",
                    previous_version=prev_ver,
                    latest_version=latest_ver,
                    previous_snippet={"required": False},
                    latest_snippet={"required": True},
                    affected_models=_models_for_parameter(param),
                    spec_source=latest_url,
                )
            )
        elif not p_old.get("deprecated") and p_new.get("deprecated"):
            replacement = DEPRECATED_PARAM_REPLACEMENTS.get(param)
            latest_snippet = {"model": "", "messages": ["..."]}
            if replacement and replacement in latest_props:
                latest_snippet[replacement] = "..."
            changes.append(
                ApiParameterChange.objects.create(
                    parameter_name=param,
                    change_type="deprecated",
                    severity="Warning",
                    summary=f"{param} marked deprecated",
                    previous_version=prev_ver,
                    latest_version=latest_ver,
                    previous_snippet={"model": "", "messages": ["..."], param: "..."},
                    latest_snippet=latest_snippet,
                    affected_models=_models_for_parameter(param),
                    spec_source=latest_url,
                )
            )

    return len(changes)


USE_CASE_ADVISORY = {
    "temperature": {
        "reasoning_models": "Not supported",
        "tip": "Tune either temperature or top_p, not both.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "0", "why": "Same input, same output"},
            {"use_case": "RAG Q&A", "value": "0 – 0.2", "why": "Stay close to retrieved text"},
            {"use_case": "Chat", "value": "0.5 – 0.8", "why": "Natural, varied tone"},
            {"use_case": "Creative", "value": "0.8 – 1.2", "why": "More diverse wording"},
        ],
    },
    "top_p": {
        "reasoning_models": "Not supported",
        "tip": "Leave at 1 if temperature is already tuned.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "1", "why": "Use temperature=0 instead"},
            {"use_case": "RAG Q&A", "value": "1", "why": "Avoid double-constraining sampling"},
            {"use_case": "Chat", "value": "0.9 – 1", "why": "Balanced diversity"},
            {"use_case": "Creative", "value": "0.9 – 0.95", "why": "Trim unlikely tail tokens"},
        ],
    },
    "max_tokens": {
        "reasoning_models": "Deprecated",
        "tip": "Replace with max_completion_tokens for reasoning models.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "256 – 512", "why": "Short structured output"},
            {"use_case": "RAG Q&A", "value": "500 – 1000", "why": "Expected answer size plus margin"},
            {"use_case": "Chat", "value": "800 – 1500", "why": "Prevents runaway replies"},
            {"use_case": "Creative", "value": "1500 – 4000", "why": "Long-form generation"},
        ],
    },
    "max_completion_tokens": {
        "reasoning_models": "Supported",
        "tip": "Set higher limits on reasoning models because reasoning tokens count toward this cap.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "512", "why": "JSON schema response"},
            {"use_case": "RAG Q&A", "value": "1024", "why": "Grounded answer with citations"},
            {"use_case": "Chat", "value": "2048", "why": "Multi-turn conversational replies"},
            {"use_case": "Creative", "value": "4096+", "why": "Long-form drafting"},
        ],
    },
    "seed": {
        "reasoning_models": "Supported",
        "tip": "Set primarily for automated tests and reproducible evaluations.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "42 (tests)", "why": "Reproducible QA checks"},
            {"use_case": "RAG Q&A", "value": "42 (evals)", "why": "Consistent benchmark runs"},
            {"use_case": "Chat", "value": "Unset", "why": "Not needed in live chat"},
            {"use_case": "Creative", "value": "Unset", "why": "Allow natural variation"},
        ],
    },
    "response_format": {
        "reasoning_models": "Supported",
        "tip": "Use json_schema for production extraction pipelines.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "json_schema", "why": "Guaranteed schema compliance"},
            {"use_case": "RAG Q&A", "value": "text or json_object", "why": "Structured citations if needed"},
            {"use_case": "Chat", "value": "text", "why": "Natural prose"},
            {"use_case": "Creative", "value": "text", "why": "Unconstrained formatting"},
        ],
    },
    "reasoning_effort": {
        "reasoning_models": "Supported",
        "tip": "Only supported on reasoning models.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "low", "why": "Faster latency for simple parsing"},
            {"use_case": "RAG Q&A", "value": "medium", "why": "Balanced synthesis and speed"},
            {"use_case": "Chat", "value": "low – medium", "why": "Responsive user experience"},
            {"use_case": "Creative", "value": "medium – high", "why": "Deeper planning"},
        ],
    },
    "frequency_penalty": {
        "reasoning_models": "Not supported",
        "tip": "Keep at 0 unless the model repeats phrases.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "0", "why": "Do not penalize repeated JSON keys"},
            {"use_case": "RAG Q&A", "value": "0", "why": "Preserve exact terminology"},
            {"use_case": "Chat", "value": "0 – 0.3", "why": "Lightly reduce repetition"},
            {"use_case": "Creative", "value": "0.3 – 0.6", "why": "Encourage varied phrasing"},
        ],
    },
    "presence_penalty": {
        "reasoning_models": "Not supported",
        "tip": "Avoid raising above 0 for strict extraction or RAG tasks.",
        "recommended_by_use_case": [
            {"use_case": "Extraction", "value": "0", "why": "Stick strictly to source fields"},
            {"use_case": "RAG Q&A", "value": "0", "why": "Stay on retrieved topic"},
            {"use_case": "Chat", "value": "0 – 0.2", "why": "Natural topic progression"},
            {"use_case": "Creative", "value": "0.4 – 0.8", "why": "Explore broader ideas"},
        ],
    },
}


PLAIN_DESCRIPTIONS = {
    "temperature": "Controls creativity vs. predictability. Use 0 for consistent, factual answers and 0.7–1.2 for more creative wording.",
    "top_p": "Limits the model to the most likely words whose combined probability adds up to this number (e.g., 0.9 = top 90%). Usually leave at 1 if you already adjust temperature.",
    "max_tokens": "Sets the maximum length of the reply (in tokens). Older parameter—use max_completion_tokens for newer and reasoning models.",
    "max_completion_tokens": "Sets the maximum number of tokens the model can generate in its reply (including internal thinking tokens on reasoning models).",
    "frequency_penalty": "Reduces word-for-word repetition. Higher values stop the model from repeating the same phrases over and over.",
    "presence_penalty": "Encourages the model to bring up new topics instead of sticking to words it already used.",
    "reasoning_effort": "Controls how hard a reasoning model thinks before answering (low = faster, high = deeper analysis).",
    "seed": "Helps produce the same output for the same prompt—useful for automated tests and reproducible demos.",
    "response_format": "Forces the reply into a specific format such as plain text, valid JSON, or a strict JSON schema.",
    "top_k": "Restricts the model to picking only from the top K most likely next words at each step.",
    "min_p": "Filters out unlikely words whose probability is below this fraction of the top choice, keeping responses coherent.",
    "repetition_penalty": "Discourages the model from repeating words or loops (values above 1.0 penalize repetition).",
    "stop": "Custom text sequence(s) that tell the model to stop generating immediately when encountered.",
    "tools": "List of functions or external tools the model is allowed to call to look up data or perform actions.",
    "tool_choice": "Controls whether the model decides to call a tool automatically, never calls one, or must call a specific tool.",
    "parallel_tool_calls": "Allows the model to call multiple tools at the same time in a single turn instead of one by one.",
    "structured_outputs": "Ensures the model's response strictly matches a predefined JSON structure.",
    "logprobs": "Returns the probability scores of each generated token—useful for confidence checks and debugging.",
    "top_logprobs": "Shows the top alternative words the model considered at each step along with their probabilities.",
    "reasoning": "Configures how reasoning models expose or limit their step-by-step thinking tokens.",
    "include_reasoning": "Controls whether the model's internal reasoning steps are included in the API response.",
    "verbosity": "Controls how brief or detailed the model's final answer should be.",
    "web_search_options": "Enables and configures live web search grounding for models that support it.",
}


def get_dynamic_parameter_guide():
    """
    Build the parameter guide dynamically from:
    1. Official Azure OpenAPI Chat Completions schema (type, min/max, default, description)
    2. OpenRouter /api/v1/models (live compatible_models per parameter)
    3. Curated USE_CASE_ADVISORY & PLAIN_DESCRIPTIONS overlay
    """
    cached = cache.get("dynamic_parameter_guide_v6")
    if cached is not None:
        return cached

    fallback_props, _ = _extract_chat_request_properties(FALLBACK_LATEST_SPEC)
    try:
        spec = requests.get(DEFAULT_LATEST_SPEC_URL, timeout=15).json()
        props, _ = _extract_chat_request_properties(spec)
        if not props:
            props = fallback_props
    except Exception:
        props = fallback_props

    openrouter_map = _fetch_openrouter_param_models(max_per_provider=None)
    guide = []
    all_names = list(USE_CASE_ADVISORY.keys()) + [
        k for k in sorted(set(props.keys()) | set(openrouter_map.keys()))
        if k not in USE_CASE_ADVISORY and k not in ("messages", "model")
    ]

    for name in all_names:
        schema = {**fallback_props.get(name, {}), **(props.get(name) or {})}
        if not schema and name not in USE_CASE_ADVISORY and name not in openrouter_map:
            continue
        advisory = USE_CASE_ADVISORY.get(name, {})
        p_type = schema.get("type", "string")
        p_min = schema.get("minimum")
        p_max = schema.get("maximum")
        enum_vals = schema.get("enum")
        if enum_vals:
            range_str = " | ".join(str(v) for v in enum_vals)
        elif p_min is not None and p_max is not None:
            range_str = f"{p_min} – {p_max}"
        else:
            range_str = "Provider / model dependent"

        guide.append({
            "name": name,
            "description": PLAIN_DESCRIPTIONS.get(name) or schema.get("description") or f"Supported parameter ({name}) discovered from OpenRouter / OpenAPI.",
            "data_type": p_type,
            "range": range_str,
            "min": p_min,
            "max": p_max,
            "default": str(schema.get("default")) if schema.get("default") is not None else "null",
            "reasoning_models": advisory.get("reasoning_models", "Model dependent"),
            "compatible_models": openrouter_map.get(name, []),
            "tip": advisory.get("tip", ""),
            "recommended_by_use_case": advisory.get("recommended_by_use_case", []),
            "source": "OpenAPI + OpenRouter",
        })

    cache.set("dynamic_parameter_guide_v6", guide, 60 * 60)
    return guide


def lint_request_parameters(payload, model_override=""):
    """Validate a Chat Completions JSON request against dynamic OpenAPI rules & detected API changes."""
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict):
        raise ValueError("Request payload must be a JSON object.")

    model = str(model_override or payload.get("model") or "").strip()
    guide_by_name = {p["name"]: p for p in get_dynamic_parameter_guide()}
    removed_params = set(
        ApiParameterChange.objects.filter(change_type="removed").values_list("parameter_name", flat=True)
    )
    deprecated_params = set(
        ApiParameterChange.objects.filter(change_type="deprecated").values_list("parameter_name", flat=True)
    )

    findings = []
    if "temperature" in payload and "top_p" in payload:
        findings.append({
            "parameter": "temperature",
            "status": "Warn",
            "message": "temperature and top_p both set. Tune one.",
        })

    for key, val in payload.items():
        if key in ("model", "messages"):
            continue
        if key in removed_params or key == "data_sources":
            findings.append({
                "parameter": key,
                "status": "Error",
                "message": f"{key} is removed. Delete it from the request.",
            })
            continue
        spec = guide_by_name.get(key)
        if not spec:
            findings.append({
                "parameter": key,
                "status": "Warn",
                "message": f"{key} was not found in the active OpenAPI Chat Completions schema.",
            })
            continue
        if key in deprecated_params:
            findings.append({
                "parameter": key,
                "status": "Warn",
                "message": f"{key} is marked deprecated in the latest spec; prefer max_completion_tokens.",
            })
            continue
        if spec["data_type"] in ("number", "float", "integer") and not isinstance(val, (int, float)):
            findings.append({
                "parameter": key,
                "status": "Error",
                "message": f"{key} expects a {spec['data_type']}, got {type(val).__name__}.",
            })
            continue
        if spec["min"] is not None and isinstance(val, (int, float)) and val < spec["min"]:
            findings.append({
                "parameter": key,
                "status": "Error",
                "message": f"{key} value {val} is below minimum {spec['min']}.",
            })
            continue
        if spec["max"] is not None and isinstance(val, (int, float)) and val > spec["max"]:
            findings.append({
                "parameter": key,
                "status": "Error",
                "message": f"{key} value {val} exceeds maximum {spec['max']}.",
            })
            continue
        findings.append({
            "parameter": key,
            "status": "OK",
            "message": f"{key} within supported range.",
        })

    return {"model": model or "unspecified", "findings": findings}


def send_email_notification(to_email, subject, body, html_body=None):
    """
    Send via Microsoft Graph using AZURE_TENANT_ID / AZURE_CLIENT_ID / AZURE_CLIENT_SECRET / GRAPH_SENDER_EMAIL.
    """
    from pathlib import Path
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")

    tenant = os.getenv("AZURE_TENANT_ID") or os.getenv("TENANT_ID")
    client_id = os.getenv("AZURE_CLIENT_ID") or os.getenv("CLIENT_ID")
    client_secret = os.getenv("AZURE_CLIENT_SECRET") or os.getenv("CLIENT_SECRET")
    sender = (
        os.getenv("GRAPH_SENDER_EMAIL")
        or os.getenv("SENDER_EMAIL")
        or os.getenv("AZURE_SENDER_EMAIL")
        or os.getenv("FROM_EMAIL")
    )

    missing = [
        name for name, val in [
            ("AZURE_TENANT_ID", tenant),
            ("AZURE_CLIENT_ID", client_id),
            ("AZURE_CLIENT_SECRET", client_secret),
            ("GRAPH_SENDER_EMAIL", sender),
        ] if not val
    ]
    if missing:
        raise ValueError(f"Missing in .env: {', '.join(missing)}")

    if tenant and client_id and client_secret and sender:
        token_resp = requests.post(
            f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": "https://graph.microsoft.com/.default",
                "grant_type": "client_credentials",
            },
            timeout=15,
        )
        token_resp.raise_for_status()
        access_token = token_resp.json()["access_token"]
        email_body = (
            {"contentType": "HTML", "content": html_body}
            if html_body
            else {"contentType": "Text", "content": body}
        )
        send_resp = requests.post(
            f"https://graph.microsoft.com/v1.0/users/{sender}/sendMail",
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
            json={
                "message": {
                    "subject": subject,
                    "body": email_body,
                    "toRecipients": [{"emailAddress": {"address": to_email}}],
                },
                "saveToSentItems": True,
            },
            timeout=15,
        )
        if not send_resp.ok:
            raise RuntimeError(f"Graph sendMail error {send_resp.status_code}: {send_resp.text}")
        return "Graph", "Sent"

    return "Simulated", "Simulated"