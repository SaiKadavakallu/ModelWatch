import re
from datetime import datetime


_PROVIDER_ALIASES = {
    "openai": "openai",
    "anthropic": "anthropic",
    "google": "google",
    "google vertex": "google-vertex",
    "google-vertex": "google-vertex",
    "cohere": "cohere",
    "groq": "groq",
    "xai": "x-ai",
    "x-ai": "x-ai",
    "fireworks": "fireworks-ai",
    "fireworks ai": "fireworks-ai",
    "fireworks-ai": "fireworks-ai",
    "azure": "azure",
}

_MODEL_VARIANTS = {"free", "batch", "tee", "thinking", "extended"}
_DATE_SUFFIX = re.compile(r"-(\d{4}-\d{2}-\d{2}|\d{8})$")


def normalize_provider(provider):
    """Return a known provider identifier; unknown providers are not inferred."""
    if not isinstance(provider, str) or not provider.strip():
        return None
    return _PROVIDER_ALIASES.get(provider.strip().casefold())


def _remove_provider_prefix(value, provider):
    if not provider:
        return value

    slash_prefix, separator, remainder = value.partition("/")
    if separator and normalize_provider(slash_prefix) == provider:
        return remainder

    display_prefix, separator, remainder = value.partition(":")
    if separator and normalize_provider(display_prefix.strip()) == provider:
        return remainder.strip()

    hyphen_prefix, separator, remainder = value.partition("-")
    if separator and normalize_provider(hyphen_prefix) == provider:
        return remainder

    return value


def strip_model_variant(model_name):
    if ":" not in model_name:
        return model_name
    base, suffix = model_name.rsplit(":", 1)
    if suffix in _MODEL_VARIANTS:
        return base
    return model_name


def strip_recognized_date_suffix(model_name):
    match = _DATE_SUFFIX.search(model_name)
    if not match:
        return model_name

    date_value = match.group(1)
    date_format = "%Y-%m-%d" if "-" in date_value else "%Y%m%d"
    try:
        datetime.strptime(date_value, date_format)
    except ValueError:
        return model_name
    return model_name[:match.start()]


def normalize_model_name(model_name, provider=None, strip_date=False):
    """Normalize case/prefix/known variant while preserving model separators."""
    if not isinstance(model_name, str):
        return ""

    normalized_provider = normalize_provider(provider)
    value = model_name.strip().casefold()
    value = _remove_provider_prefix(value, normalized_provider)
    value = strip_model_variant(value)
    if strip_date:
        value = strip_recognized_date_suffix(value)
    return value.strip()


def model_search_terms(model_name, provider=None):
    exact = normalize_model_name(model_name, provider=provider)
    date_stripped = strip_recognized_date_suffix(exact)
    return list(dict.fromkeys(term for term in (exact, date_stripped) if term))
