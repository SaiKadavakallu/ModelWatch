from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
import re
from urllib.parse import quote

import requests
from django.core.cache import cache

from .model_matcher import match_model
from .normalization import model_search_terms, strip_recognized_date_suffix


OPENROUTER_MODEL_URL = "https://openrouter.ai/api/v1/model/"
OPENROUTER_SEARCH_URL = "https://openrouter.ai/api/v1/models"
MODELS_DEV_PROVIDER_URL = "https://models.dev/experimental/v2.0/providers/{provider}.json"
MODELS_DEV_API_URL = "https://models.dev/experimental/v2.0/api.json"
LITELLM_PRICES_URL = "https://raw.githubusercontent.com/BerriAI/litellm/main/model_prices_and_context_window.json"
OPENROUTER_TIMEOUT = 10
CATALOG_TIMEOUT = 20
MODEL_CACHE_TIMEOUT = 60 * 60
SEARCH_CACHE_TIMEOUT = 15 * 60
SEARCH_RESULT_LIMIT = 100

DISPLAYED_METADATA_FIELDS = {
    "architecture",
    "context_length",
    "description",
    "id",
    "name",
    "pricing",
    "supported_parameters",
    "top_provider",
}


class ModelComparisonError(Exception):
    status_code = 502
    error_code = "comparison_error"


class OpenRouterModelNotFoundError(ModelComparisonError):
    status_code = 404
    error_code = "openrouter_model_not_found"

    def __init__(self, role, openrouter_id):
        self.role = role
        super().__init__(
            f"OpenRouter has no metadata for the {role} model "
            f"{openrouter_id}."
        )


class OpenRouterTimeoutError(ModelComparisonError):
    status_code = 504
    error_code = "openrouter_timeout"


class OpenRouterResponseError(ModelComparisonError):
    status_code = 502
    error_code = "invalid_openrouter_response"


class OpenRouterRequestError(ModelComparisonError):
    status_code = 502
    error_code = "openrouter_request_failed"


class ModelNotFoundError(ModelComparisonError):
    status_code = 422
    error_code = "model_not_found"

    def __init__(self, role, provider, model_id):
        self.role = role
        super().__init__(
            f"No OpenRouter model candidate was found for {role} model "
            f"{provider}: {model_id}."
        )


class ModelConfirmationError(ModelComparisonError):
    status_code = 400
    error_code = "invalid_model_confirmation"


def _search_model_candidates(provider, model_id):
    candidates_by_id = {}

    for query in model_search_terms(model_id, provider=provider):
        cache_key = f"openrouter-model-search:{query}"
        candidates = cache.get(cache_key)
        if candidates is None:
            try:
                response = requests.get(
                    OPENROUTER_SEARCH_URL,
                    params={
                        "q": query,
                        "limit": SEARCH_RESULT_LIMIT,
                        "output_modalities": "all",
                    },
                    timeout=OPENROUTER_TIMEOUT,
                )
            except requests.Timeout as error:
                raise OpenRouterTimeoutError(
                    "OpenRouter model search timed out."
                ) from error
            except requests.RequestException as error:
                raise OpenRouterRequestError(
                    "Unable to search OpenRouter model metadata."
                ) from error

            try:
                response.raise_for_status()
            except requests.RequestException as error:
                raise OpenRouterRequestError(
                    f"OpenRouter returned HTTP {response.status_code} during "
                    "model search."
                ) from error

            try:
                payload = response.json()
            except ValueError as error:
                raise OpenRouterResponseError(
                    "OpenRouter returned invalid model search JSON."
                ) from error

            candidates = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(candidates, list):
                raise OpenRouterResponseError(
                    "OpenRouter returned an invalid model search response."
                )
            cache.set(cache_key, candidates, SEARCH_CACHE_TIMEOUT)

        for candidate in candidates:
            if isinstance(candidate, dict) and isinstance(candidate.get("id"), str):
                candidates_by_id[candidate["id"]] = candidate

    return list(candidates_by_id.values())


def _resolve_model(role, identity, confirmed_id=None):
    provider = identity.get("provider", "")
    model_id = identity["model_id"]
    candidates = _search_model_candidates(provider, model_id)
    match = match_model(provider, model_id, candidates)

    if match["status"] == "not_found":
        raise ModelNotFoundError(role, provider or "unknown provider", model_id)

    if match["status"] == "matched":
        return match

    if match["status"] != "fuzzy_suggestions":
        return match

    suggestions = match["suggestions"]
    selected = None
    match_type = "fuzzy_auto"
    reason = (
        "Automatically selected the highest-similarity OpenRouter suggestion."
    )
    if confirmed_id is not None:
        selected = next(
            (candidate for candidate in suggestions
             if candidate["openrouter_id"] == confirmed_id),
            None,
        )
        if selected is None:
            raise ModelConfirmationError(
                f"The selected {role} model was not among the returned suggestions."
            )
        match_type = "fuzzy_confirmed"
        reason = "Fuzzy suggestion explicitly confirmed by the caller."
    elif suggestions:
        selected = suggestions[0]

    return {
        "status": "matched",
        "match_type": match_type,
        "reason": reason,
        **selected,
    }


def _metadata_lookup_id(match):
    alias_target = match.get("alias_target")
    if isinstance(alias_target, dict):
        alias_target = alias_target.get("id")
    return alias_target if isinstance(alias_target, str) else match["openrouter_id"]


def _fetch_resolved_metadata(match, role):
    metadata = _fetch_model_metadata(_metadata_lookup_id(match), role)
    alias_target = metadata.get("alias_target")
    if isinstance(alias_target, dict):
        alias_target = alias_target.get("id")
    if isinstance(alias_target, str) and metadata.get("id") != alias_target:
        metadata = _fetch_model_metadata(alias_target, role)
    return metadata


def _fetch_model_metadata(openrouter_id, role):
    cache_key = f"openrouter-model-metadata:{openrouter_id}"
    cached_metadata = cache.get(cache_key)
    if cached_metadata is not None:
        return cached_metadata

    url = OPENROUTER_MODEL_URL + quote(openrouter_id, safe="/")
    try:
        response = requests.get(url, timeout=OPENROUTER_TIMEOUT)
    except requests.Timeout as error:
        raise OpenRouterTimeoutError(
            "OpenRouter did not respond before the request timed out."
        ) from error
    except requests.RequestException as error:
        raise OpenRouterRequestError(
            "Unable to retrieve model metadata from OpenRouter."
        ) from error

    if response.status_code == 404:
        raise OpenRouterModelNotFoundError(role, openrouter_id)

    try:
        response.raise_for_status()
    except requests.RequestException as error:
        raise OpenRouterRequestError(
            f"OpenRouter returned HTTP {response.status_code} while retrieving "
            f"the {role} model."
        ) from error

    try:
        payload = response.json()
    except ValueError as error:
        raise OpenRouterResponseError(
            "OpenRouter returned invalid JSON."
        ) from error

    metadata = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(metadata, dict) or not isinstance(metadata.get("id"), str):
        raise OpenRouterResponseError(
            f"OpenRouter did not return a valid model record for {openrouter_id}."
        )

    if metadata["id"] != openrouter_id:
        if not openrouter_id.startswith("~"):
            raise OpenRouterResponseError(
                f"OpenRouter returned {metadata['id']} for requested model "
                f"{openrouter_id}."
            )

    cache.set(cache_key, metadata, MODEL_CACHE_TIMEOUT)
    if metadata["id"] != openrouter_id:
        cache.set(
            f"openrouter-model-metadata:{metadata['id']}",
            metadata,
            MODEL_CACHE_TIMEOUT,
        )
    return metadata


def _decimal(value):
    try:
        if value is None:
            return None
        number = Decimal(str(value))
        return number if number.is_finite() else None
    except (InvalidOperation, ValueError):
        return None


def _dictionary(value):
    return value if isinstance(value, dict) else {}


def _metric(original, replacement, lower_is_better=False):
    if original is None or replacement is None:
        change = "not_listed"
    elif original == replacement:
        change = "unchanged"
    else:
        original_number = _decimal(original)
        replacement_number = _decimal(replacement)
        if original_number is None or replacement_number is None:
            change = "changed"
        elif lower_is_better:
            change = "improvement" if replacement_number < original_number else "reduction"
        else:
            change = "improvement" if replacement_number > original_number else "reduction"

    return {
        "original": original,
        "replacement": replacement,
        "change": change,
    }


def _list_comparison(original, replacement):
    original_listed = isinstance(original, list)
    replacement_listed = isinstance(replacement, list)
    original_values = original if original_listed else []
    replacement_values = replacement if replacement_listed else []

    return {
        "original": original_values,
        "replacement": replacement_values,
        "shared": [value for value in original_values if value in replacement_values],
        "original_only": [
            value for value in original_values if value not in replacement_values
        ],
        "replacement_only": [
            value for value in replacement_values if value not in original_values
        ],
        "original_status": "listed" if original_listed else "not_listed",
        "replacement_status": "listed" if replacement_listed else "not_listed",
    }


def _pricing_metric(original_price, replacement_price, key):
    original = original_price.get(key)
    replacement = replacement_price.get(key)
    original_number = _decimal(original)
    replacement_number = _decimal(replacement)
    metric = _metric(original, replacement, lower_is_better=True)
    metric["original_per_million_tokens"] = (
        float(original_number * 1_000_000) if original_number is not None else None
    )
    metric["replacement_per_million_tokens"] = (
        float(replacement_number * 1_000_000)
        if replacement_number is not None
        else None
    )
    return metric


def _other_metadata(original, replacement):
    original_extra = {
        key: value
        for key, value in original.items()
        if key not in DISPLAYED_METADATA_FIELDS
    }
    replacement_extra = {
        key: value
        for key, value in replacement.items()
        if key not in DISPLAYED_METADATA_FIELDS
    }
    fields = {}

    for key in sorted(set(original_extra) | set(replacement_extra)):
        original_value = original_extra.get(key)
        replacement_value = replacement_extra.get(key)
        fields[key] = {
            "original": original_value,
            "replacement": replacement_value,
            "status": (
                "not_listed"
                if key not in original_extra or key not in replacement_extra
                else "unchanged"
                if original_value == replacement_value
                else "different"
            ),
        }

    top_provider_fields = {}
    original_top_provider = original.get("top_provider")
    replacement_top_provider = replacement.get("top_provider")
    if isinstance(original_top_provider, dict) or isinstance(replacement_top_provider, dict):
        original_top_provider = _dictionary(original_top_provider)
        replacement_top_provider = _dictionary(replacement_top_provider)
        for key in sorted(set(original_top_provider) | set(replacement_top_provider)):
            if key in {"context_length", "max_completion_tokens"}:
                continue
            top_provider_fields[key] = {
                "original": original_top_provider.get(key),
                "replacement": replacement_top_provider.get(key),
                "status": (
                    "not_listed"
                    if key not in original_top_provider or key not in replacement_top_provider
                    else "unchanged"
                    if original_top_provider[key] == replacement_top_provider[key]
                    else "different"
                ),
            }

    if top_provider_fields:
        fields["top_provider"] = top_provider_fields

    original_architecture = _dictionary(original.get("architecture"))
    replacement_architecture = _dictionary(replacement.get("architecture"))
    architecture_fields = {}
    for key in sorted(set(original_architecture) | set(replacement_architecture)):
        if key in {"input_modalities", "output_modalities"}:
            continue
        architecture_fields[key] = {
            "original": original_architecture.get(key),
            "replacement": replacement_architecture.get(key),
            "status": (
                "not_listed"
                if key not in original_architecture or key not in replacement_architecture
                else "unchanged"
                if original_architecture[key] == replacement_architecture[key]
                else "different"
            ),
        }
    if architecture_fields:
        fields["architecture"] = architecture_fields

    original_pricing = _dictionary(original.get("pricing"))
    replacement_pricing = _dictionary(replacement.get("pricing"))
    pricing_fields = {}
    displayed_pricing_fields = {
        "prompt",
        "completion",
        "input_cache_read",
        "input_cache_write",
    }
    for key in sorted(
        (set(original_pricing) | set(replacement_pricing)) - displayed_pricing_fields
    ):
        pricing_fields[key] = {
            "original": original_pricing.get(key),
            "replacement": replacement_pricing.get(key),
            "status": (
                "not_listed"
                if key not in original_pricing or key not in replacement_pricing
                else "unchanged"
                if original_pricing[key] == replacement_pricing[key]
                else "different"
            ),
        }
    if pricing_fields:
        fields["pricing"] = pricing_fields

    return fields


def _build_comparison(original_id, replacement_id, original, replacement):
    original_architecture = _dictionary(original.get("architecture"))
    replacement_architecture = _dictionary(replacement.get("architecture"))
    original_provider = original_id.split("/", 1)[0]
    replacement_provider = replacement_id.split("/", 1)[0]
    original_top_provider = _dictionary(original.get("top_provider"))
    replacement_top_provider = _dictionary(replacement.get("top_provider"))
    original_pricing = _dictionary(original.get("pricing"))
    replacement_pricing = _dictionary(replacement.get("pricing"))

    return {
        "model_information": {
            "original": {
                "name": original.get("name"),
                "provider": original_provider,
                "openrouter_id": original_id,
                "description": original.get("description"),
            },
            "replacement": {
                "name": replacement.get("name"),
                "provider": replacement_provider,
                "openrouter_id": replacement_id,
                "description": replacement.get("description"),
            },
        },
        "limits": {
            "context_length": _metric(
                original.get("context_length"),
                replacement.get("context_length"),
            ),
            "max_completion_tokens": _metric(
                original_top_provider.get("max_completion_tokens"),
                replacement_top_provider.get("max_completion_tokens"),
            ),
        },
        "pricing": {
            "source": "OpenRouter model metadata",
            "currency": "USD",
            "unit": "per token; normalized per 1 million tokens",
            "input": _pricing_metric(original_pricing, replacement_pricing, "prompt"),
            "output": _pricing_metric(
                original_pricing, replacement_pricing, "completion"
            ),
            "cached_input_read": _pricing_metric(
                original_pricing, replacement_pricing, "input_cache_read"
            ),
            "cached_input_write": _pricing_metric(
                original_pricing, replacement_pricing, "input_cache_write"
            ),
        },
        "modalities": {
            "input": _list_comparison(
                original_architecture.get("input_modalities"),
                replacement_architecture.get("input_modalities"),
            ),
            "output": _list_comparison(
                original_architecture.get("output_modalities"),
                replacement_architecture.get("output_modalities"),
            ),
        },
        "supported_parameters": _list_comparison(
            original.get("supported_parameters"),
            replacement.get("supported_parameters"),
        ),
        "other_metadata": _other_metadata(original, replacement),
    }


def compare_models(
    original_identity,
    replacement_identity,
    confirmed_matches=None,
):
    confirmed_matches = confirmed_matches or {}
    original_match = _resolve_model(
        "original",
        original_identity,
        confirmed_matches.get("original"),
    )
    replacement_match = _resolve_model(
        "replacement",
        replacement_identity,
        confirmed_matches.get("replacement"),
    )

    original_metadata = _fetch_resolved_metadata(original_match, "original")
    replacement_metadata = _fetch_resolved_metadata(replacement_match, "replacement")
    original_id = original_metadata["id"]
    replacement_id = replacement_metadata["id"]

    return {
        "status": "compared",
        "source": "OpenRouter",
        "original": {
            "openrouter_id": original_id,
            "matched_openrouter_id": original_match["openrouter_id"],
            "match_type": original_match["match_type"],
            "match_reason": original_match["reason"],
            "match_similarity_score": original_match.get("similarity_score"),
            "alias_id": original_match.get("alias_id"),
            "alias_target": (
                original_match.get("alias_target")
                or original_metadata.get("alias_target")
            ),
            "metadata": original_metadata,
        },
        "replacement": {
            "openrouter_id": replacement_id,
            "matched_openrouter_id": replacement_match["openrouter_id"],
            "match_type": replacement_match["match_type"],
            "match_reason": replacement_match["reason"],
            "match_similarity_score": replacement_match.get("similarity_score"),
            "alias_id": replacement_match.get("alias_id"),
            "alias_target": (
                replacement_match.get("alias_target")
                or replacement_metadata.get("alias_target")
            ),
            "metadata": replacement_metadata,
        },
        "comparison": _build_comparison(
            original_id,
            replacement_id,
            original_metadata,
            replacement_metadata,
        ),
    }


_CATALOG_PROVIDER_MAP = {
    "azure": "azure",
    "azure openai": "azure",
    "azure_ai": "azure",
    "openai": "openai",
    "anthropic": "anthropic",
    "claude": "anthropic",
    "google": "google",
    "gemini": "google",
    "google vertex": "google-vertex",
    "vertex": "google-vertex",
    "vertex_ai": "google-vertex",
    "cohere": "cohere",
    "groq": "groq",
    "xai": "xai",
    "x-ai": "xai",
    "aws": "amazon-bedrock",
    "bedrock": "amazon-bedrock",
    "amazon-bedrock": "amazon-bedrock",
    "mistral": "mistral",
    "deepseek": "deepseek",
    "meta": "meta",
}

_PROVIDER_PRIORITY = ("azure", "openai", "anthropic", "google", "cohere", "groq", "amazon-bedrock")
_CONTEXT_SUFFIX_RE = re.compile(r"-(?:4096|8192|16384|32768|65536|131072)$")
_FAST_MODE_SUFFIX_RE = re.compile(r"-(?:fast|preview|latest)$")


def _catalog_provider(provider):
    p = str(provider or "").strip().casefold()
    if not p:
        return ""
    if p in _CATALOG_PROVIDER_MAP:
        return _CATALOG_PROVIDER_MAP[p]
    for key, mapped in _CATALOG_PROVIDER_MAP.items():
        if key in p:
            return mapped
    return p


def _catalog_key_forms(model_id):
    raw = str(model_id or "").strip().casefold()
    if not raw:
        return []
    short = raw.rsplit("/", 1)[-1]
    stripped_date = strip_recognized_date_suffix(short)
    forms = [
        raw,
        short,
        stripped_date,
        short.replace(".", "-"),
        short.replace("-", "."),
        stripped_date.replace(".", "-"),
        stripped_date.replace("-", "."),
        _CONTEXT_SUFFIX_RE.sub("", short),
        _FAST_MODE_SUFFIX_RE.sub("", short),
    ]
    for prefix in ("cohere-", "openai-", "azure-"):
        if short.startswith(prefix):
            forms.append(short[len(prefix):])
        else:
            forms.append(f"{prefix}{short}")
    if "llama3-" in short:
        forms.append(short.replace("llama3-", "llama-3-"))
        forms.append(_CONTEXT_SUFFIX_RE.sub("", short).replace("llama3-", "llama-3-"))
    if short == "whisper":
        forms.extend(["whisper-1", "whisper-large-v3"])
    return list(dict.fromkeys(f for f in forms if f))


def _compact_key(value):
    return re.sub(r"[^a-z0-9]", "", str(value or "").casefold())


def _per_million_to_per_token_str(price_per_million):
    num = _decimal(price_per_million)
    if num is None:
        return None
    return format(num / Decimal("1000000"), "f").rstrip("0").rstrip(".") or "0"


def _simplify_modalities(values):
    if not isinstance(values, list):
        return None
    out = []
    for v in values:
        s = str(v or "").strip().casefold()
        if not s:
            continue
        if "/" in s:
            base = s.split("/", 1)[0]
            s = "pdf" if s == "application/pdf" else base
        if s not in out:
            out.append(s)
    return out


def _fetch_models_dev_provider(provider_id):
    if not provider_id:
        return None
    cache_key = f"models-dev-provider:{provider_id}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        resp = requests.get(
            MODELS_DEV_PROVIDER_URL.format(provider=quote(provider_id, safe="")),
            timeout=CATALOG_TIMEOUT,
        )
        if resp.status_code == 404:
            cache.set(cache_key, {}, MODEL_CACHE_TIMEOUT)
            return {}
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict) and isinstance(data.get("models"), dict):
            cache.set(cache_key, data, MODEL_CACHE_TIMEOUT)
            return data
    except Exception:
        return None
    return None


def _fetch_models_dev_all():
    cache_key = "models-dev-all-v2"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        resp = requests.get(MODELS_DEV_API_URL, timeout=CATALOG_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            cache.set(cache_key, data, MODEL_CACHE_TIMEOUT)
            return data
    except Exception:
        return {}
    return {}


def _match_in_models_dev_dict(models_dict, model_id, allow_fuzzy=True):
    if not isinstance(models_dict, dict) or not models_dict:
        return None, None, 0.0

    forms = _catalog_key_forms(model_id)
    compact_forms = [_compact_key(f) for f in forms]

    # Index by exact lowercase key, compact key, and canonical_id short key
    by_lower = {}
    by_compact = {}
    for key, rec in models_dict.items():
        if not isinstance(rec, dict):
            continue
        kl = key.casefold()
        by_lower.setdefault(kl, (key, rec))
        by_compact.setdefault(_compact_key(kl), (key, rec))
        cid = str(rec.get("canonical_id") or "").casefold()
        if cid:
            by_lower.setdefault(cid, (key, rec))
            by_lower.setdefault(cid.rsplit("/", 1)[-1], (key, rec))
            by_compact.setdefault(_compact_key(cid.rsplit("/", 1)[-1]), (key, rec))

    for f in forms:
        if f in by_lower:
            k, rec = by_lower[f]
            return k, rec, 1.0
    for cf in compact_forms:
        if cf and cf in by_compact:
            k, rec = by_compact[cf]
            return k, rec, 0.98

    if not allow_fuzzy:
        return None, None, 0.0

    # Fuzzy fallback within provider (catches feed typos like Coher-embed-v5-fast -> cohere-embed-v5-fast)
    target = strip_recognized_date_suffix(str(model_id or "").strip().casefold().rsplit("/", 1)[-1])
    best = (None, None, 0.0)
    for key, rec in models_dict.items():
        if not isinstance(rec, dict):
            continue
        score = SequenceMatcher(None, target, key.casefold()).ratio()
        if score > best[2]:
            best = (key, rec, score)
    if best[2] >= 0.72:
        return best
    return None, None, 0.0


def _models_dev_to_metadata(provider_id, model_key, rec):
    limit = _dictionary(rec.get("limit"))
    cost = _dictionary(rec.get("cost"))
    text_cost = _dictionary(cost.get("text"))
    text_in = _dictionary(text_cost.get("input"))
    text_out = _dictionary(text_cost.get("output"))
    cache_cost = _dictionary(text_in.get("cache"))

    write_price = cache_cost.get("write")
    if isinstance(write_price, dict):
        write_price = next((v for v in write_price.values() if _decimal(v) is not None), None)

    modalities = _dictionary(rec.get("modalities"))
    caps = _dictionary(rec.get("capabilities"))
    reasoning = _dictionary(caps.get("reasoning"))
    tools = _dictionary(caps.get("tools"))

    supported_params = []
    if rec.get("type", "chat") == "chat":
        supported_params.append("max_completion_tokens")
    if caps.get("temperature"):
        supported_params.append("temperature")
    if caps.get("top_p"):
        supported_params.append("top_p")
    if caps.get("top_k"):
        supported_params.append("top_k")
    if caps.get("structured_output"):
        supported_params.extend(["structured_outputs", "response_format"])
    if tools.get("supported"):
        supported_params.extend(["tools", "tool_choice"])
    if reasoning.get("supported"):
        supported_params.append("reasoning")
        if reasoning.get("effort"):
            supported_params.append("reasoning_effort")

    canonical = rec.get("canonical_id") or f"{provider_id}/{model_key}"
    return {
        "id": f"{provider_id}/{model_key}",
        "name": rec.get("name") or model_key,
        "description": rec.get("description"),
        "canonical_slug": canonical,
        "context_length": limit.get("context"),
        "top_provider": {
            "max_completion_tokens": limit.get("output"),
        },
        "pricing": {
            "prompt": _per_million_to_per_token_str(text_in.get("price")),
            "completion": _per_million_to_per_token_str(text_out.get("price")),
            "input_cache_read": _per_million_to_per_token_str(cache_cost.get("read")),
            "input_cache_write": _per_million_to_per_token_str(write_price),
        },
        "architecture": {
            "input_modalities": _simplify_modalities(modalities.get("input")),
            "output_modalities": _simplify_modalities(modalities.get("output")),
        },
        "supported_parameters": supported_params,
        "release_date": rec.get("release_date"),
        "knowledge_cutoff": rec.get("knowledge"),
        "lifecycle_status": rec.get("status"),
    }


def _fetch_litellm_catalog():
    cache_key = "litellm-model-prices-v1"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    try:
        resp = requests.get(LITELLM_PRICES_URL, timeout=CATALOG_TIMEOUT)
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            cache.set(cache_key, data, MODEL_CACHE_TIMEOUT)
            return data
    except Exception:
        return {}
    return {}


def _match_in_litellm(provider_id, model_id, allow_fuzzy=True):
    litellm = _fetch_litellm_catalog()
    if not litellm:
        return None, None

    forms = _catalog_key_forms(model_id)
    prov_aliases = [provider_id] if provider_id else []
    if provider_id == "azure":
        prov_aliases.append("azure_ai")

    candidates = []
    for p in prov_aliases:
        for f in forms:
            candidates.append(f"{p}/{f}")
    candidates.extend(forms)

    by_lower = {k.casefold(): (k, v) for k, v in litellm.items() if isinstance(v, dict) and k != "sample_spec"}
    for cand in candidates:
        if cand in by_lower:
            return by_lower[cand]

    # Suffix/short-name search across LiteLLM entries
    for f in forms:
        suffix = f"/{f}"
        for kl, pair in by_lower.items():
            if kl.endswith(suffix):
                return pair

    if not allow_fuzzy:
        return None, None

    # Fuzzy fallback across LiteLLM keys
    target = _compact_key(strip_recognized_date_suffix(str(model_id or "").rsplit("/", 1)[-1]))
    best = (None, None, 0.0)
    for kl, pair in by_lower.items():
        short_k = _compact_key(kl.rsplit("/", 1)[-1])
        if not short_k:
            continue
        score = SequenceMatcher(None, target, short_k).ratio()
        if score > best[2]:
            best = (pair[0], pair[1], score)
    if best[2] >= 0.78:
        return best[0], best[1]
    return None, None


def _litellm_to_metadata(key, rec):
    in_modalities = rec.get("supported_modalities")
    if not isinstance(in_modalities, list):
        in_modalities = ["text"] if rec.get("mode") in ("chat", "embedding", None) else []
        if rec.get("supports_vision") and "image" not in in_modalities:
            in_modalities.append("image")
        if rec.get("supports_audio_input") and "audio" not in in_modalities:
            in_modalities.append("audio")

    out_modalities = rec.get("supported_output_modalities")
    if not isinstance(out_modalities, list):
        mode = rec.get("mode")
        if mode == "embedding":
            out_modalities = ["embedding"]
        elif mode == "image_generation":
            out_modalities = ["image"]
        else:
            out_modalities = ["text"]
            if rec.get("supports_audio_output"):
                out_modalities.append("audio")

    supported_params = []
    if rec.get("mode", "chat") == "chat":
        supported_params.extend(["temperature", "top_p", "max_tokens", "max_completion_tokens"])
    if rec.get("supports_function_calling"):
        supported_params.extend(["tools", "tool_choice"])
    if rec.get("supports_parallel_function_calling"):
        supported_params.append("parallel_tool_calls")
    if rec.get("supports_response_schema"):
        supported_params.extend(["response_format", "structured_outputs"])
    if rec.get("supports_reasoning"):
        supported_params.append("reasoning")
    if rec.get("reasoning_effort_levels"):
        supported_params.append("reasoning_effort")
    if rec.get("supports_web_search"):
        supported_params.append("web_search_options")

    prov = rec.get("litellm_provider") or (key.split("/", 1)[0] if "/" in key else "unknown")
    full_id = key if "/" in key else f"{prov}/{key}"
    return {
        "id": full_id,
        "name": key.rsplit("/", 1)[-1],
        "description": f"LiteLLM registry entry ({rec.get('mode', 'model')})",
        "context_length": rec.get("max_input_tokens") or rec.get("max_tokens"),
        "top_provider": {
            "max_completion_tokens": rec.get("max_output_tokens"),
        },
        "pricing": {
            "prompt": str(rec["input_cost_per_token"]) if rec.get("input_cost_per_token") is not None else None,
            "completion": str(rec["output_cost_per_token"]) if rec.get("output_cost_per_token") is not None else None,
            "input_cache_read": str(rec["cache_read_input_token_cost"]) if rec.get("cache_read_input_token_cost") is not None else None,
            "input_cache_write": str(rec["cache_creation_input_token_cost"]) if rec.get("cache_creation_input_token_cost") is not None else None,
        },
        "architecture": {
            "input_modalities": _simplify_modalities(in_modalities),
            "output_modalities": _simplify_modalities(out_modalities),
        },
        "supported_parameters": supported_params,
        "deprecation_date": rec.get("deprecation_date"),
        "successor_model": rec.get("successor_model"),
    }


def _resolve_from_catalogs(role, identity, confirmed_id=None):
    raw_provider = identity.get("provider", "")
    model_id = identity["model_id"]
    if "/" in model_id and not raw_provider:
        raw_provider = model_id.split("/", 1)[0]
    prov = _catalog_provider(raw_provider)

    # 1. Exact match in requested models.dev provider shard (zero cross-provider conflict)
    shard = _fetch_models_dev_provider(prov) if prov else None
    if shard and shard.get("models"):
        m_key, rec, score = _match_in_models_dev_dict(shard["models"], model_id, allow_fuzzy=False)
        if rec:
            meta = _models_dev_to_metadata(prov, m_key, rec)
            return {
                "openrouter_id": meta["id"],
                "matched_openrouter_id": meta["id"],
                "match_type": "exact",
                "reason": f"Matched in models.dev ({prov} catalog).",
                "similarity_score": round(score, 4),
                "alias_id": None,
                "alias_target": rec.get("canonical_id"),
                "source": "models.dev",
                "metadata": meta,
            }

    # 2. Exact match in models.dev across other providers (preferring major providers)
    all_mdev = _fetch_models_dev_all()
    if all_mdev:
        ordered_provs = list(_PROVIDER_PRIORITY) + [p for p in all_mdev if p not in _PROVIDER_PRIORITY]
        for p_id in ordered_provs:
            p_obj = all_mdev.get(p_id)
            if not isinstance(p_obj, dict) or not p_obj.get("models"):
                continue
            m_key, rec, score = _match_in_models_dev_dict(p_obj["models"], model_id, allow_fuzzy=False)
            if rec:
                meta = _models_dev_to_metadata(p_id, m_key, rec)
                return {
                    "openrouter_id": meta["id"],
                    "matched_openrouter_id": meta["id"],
                    "match_type": "exact",
                    "reason": f"Matched in models.dev ({p_id} catalog).",
                    "similarity_score": round(score, 4),
                    "alias_id": None,
                    "alias_target": rec.get("canonical_id"),
                    "source": "models.dev",
                    "metadata": meta,
                }

    # 3. Exact match in LiteLLM model_prices_and_context_window.json
    l_key, l_rec = _match_in_litellm(prov, model_id, allow_fuzzy=False)
    if l_rec:
        meta = _litellm_to_metadata(l_key, l_rec)
        return {
            "openrouter_id": meta["id"],
            "matched_openrouter_id": meta["id"],
            "match_type": "exact",
            "reason": "Matched in LiteLLM model registry.",
            "similarity_score": 1.0,
            "alias_id": None,
            "alias_target": None,
            "source": "LiteLLM",
            "metadata": meta,
        }

    # 4. Fuzzy match in requested models.dev provider shard (catches typos like Coher-embed-v5-fast)
    if shard and shard.get("models"):
        m_key, rec, score = _match_in_models_dev_dict(shard["models"], model_id, allow_fuzzy=True)
        if rec:
            meta = _models_dev_to_metadata(prov, m_key, rec)
            return {
                "openrouter_id": meta["id"],
                "matched_openrouter_id": meta["id"],
                "match_type": "fuzzy_auto",
                "reason": f"Fuzzy-matched in models.dev ({prov} catalog).",
                "similarity_score": round(score, 4),
                "alias_id": None,
                "alias_target": rec.get("canonical_id"),
                "source": "models.dev",
                "metadata": meta,
            }

    # 5. Fuzzy match in LiteLLM
    l_key, l_rec = _match_in_litellm(prov, model_id, allow_fuzzy=True)
    if l_rec:
        meta = _litellm_to_metadata(l_key, l_rec)
        return {
            "openrouter_id": meta["id"],
            "matched_openrouter_id": meta["id"],
            "match_type": "fuzzy_auto",
            "reason": "Fuzzy-matched in LiteLLM model registry.",
            "similarity_score": 0.85,
            "alias_id": None,
            "alias_target": None,
            "source": "LiteLLM",
            "metadata": meta,
        }

    # 4. Try OpenRouter as fallback
    try:
        or_match = _resolve_model(role, identity, confirmed_id)
        or_meta = _fetch_resolved_metadata(or_match, role)
        return {
            "openrouter_id": or_meta["id"],
            "matched_openrouter_id": or_match["openrouter_id"],
            "match_type": or_match["match_type"],
            "reason": or_match["reason"],
            "similarity_score": or_match.get("similarity_score"),
            "alias_id": or_match.get("alias_id"),
            "alias_target": or_match.get("alias_target") or or_meta.get("alias_target"),
            "source": "OpenRouter",
            "metadata": or_meta,
        }
    except ModelComparisonError:
        pass

    # 5. Guaranteed fallback so comparison never fails with a 404/422 error
    fallback_prov = prov or "unknown"
    fallback_id = model_id if "/" in model_id else f"{fallback_prov}/{model_id}"
    return {
        "openrouter_id": fallback_id,
        "matched_openrouter_id": fallback_id,
        "match_type": "inventory_fallback",
        "reason": "Model not listed in external catalogs; showing available inventory identity.",
        "similarity_score": None,
        "alias_id": None,
        "alias_target": None,
        "source": "Inventory",
        "metadata": {
            "id": fallback_id,
            "name": model_id,
            "description": "No external catalog metadata available for this model.",
        },
    }


def compare_models_catalog(
    original_identity,
    replacement_identity,
    confirmed_matches=None,
):
    """Compare two models using models.dev + LiteLLM + OpenRouter with guaranteed fallback."""
    confirmed_matches = confirmed_matches or {}
    original_res = _resolve_from_catalogs(
        "original",
        original_identity,
        confirmed_matches.get("original"),
    )
    replacement_res = _resolve_from_catalogs(
        "replacement",
        replacement_identity,
        confirmed_matches.get("replacement"),
    )

    sources = list(dict.fromkeys([original_res["source"], replacement_res["source"]]))
    return {
        "status": "compared",
        "source": " + ".join(sources),
        "original": {k: v for k, v in original_res.items() if k != "source"},
        "replacement": {k: v for k, v in replacement_res.items() if k != "source"},
        "comparison": _build_comparison(
            original_res["openrouter_id"],
            replacement_res["openrouter_id"],
            original_res["metadata"],
            replacement_res["metadata"],
        ),
    }
