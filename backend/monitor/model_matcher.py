from difflib import SequenceMatcher

from .normalization import normalize_model_name, normalize_provider


FUZZY_THRESHOLD = 0.45
MAX_SUGGESTIONS = 5


def _identifier_parts(identifier):
    if not isinstance(identifier, str):
        return None, ""
    value = identifier.lstrip("~")
    author, separator, slug = value.partition("/")
    if not separator:
        return None, value
    return normalize_provider(author), slug


def _candidate_identity(candidate):
    identifier = candidate.get("id", "")
    alias_target = candidate.get("alias_target")
    if isinstance(alias_target, dict):
        alias_target = alias_target.get("id")

    identity_identifier = alias_target if isinstance(alias_target, str) else identifier
    provider, slug = _identifier_parts(identity_identifier)
    if provider is None:
        name_prefix = str(candidate.get("name") or "").partition(":")[0].strip()
        provider = normalize_provider(name_prefix)

    names = {
        normalize_model_name(slug, provider=provider),
        normalize_model_name(candidate.get("name"), provider=provider),
        normalize_model_name(candidate.get("canonical_slug"), provider=provider),
    }

    if isinstance(alias_target, str):
        _, target_slug = _identifier_parts(alias_target)
        names.add(normalize_model_name(target_slug, provider=provider))

    return provider, {name for name in names if name}, alias_target


def _suggestion(candidate, provider, model_name, similarity):
    candidate_provider, _, alias_target = _candidate_identity(candidate)
    identifier = candidate.get("id")
    return {
        "openrouter_id": identifier,
        "name": candidate.get("name") or identifier,
        "provider": candidate_provider,
        "canonical_slug": candidate.get("canonical_slug"),
        "alias_id": identifier if isinstance(identifier, str) and identifier.startswith("~") else None,
        "alias_target": alias_target,
        "provider_matches": bool(provider and provider == candidate_provider),
        "similarity_score": round(similarity, 4),
        "reason": (
            "Similar model name; provider identity agrees, but confirmation is required."
            if provider and provider == candidate_provider
            else "Similar model name; provider identity differs or is unknown, "
            "so confirmation is required."
        ),
    }


def _variant_rank(candidate):
    identifier = str(candidate.get("id") or "")
    is_alias = identifier.startswith("~")
    has_variant = ":" in identifier.rsplit("/", 1)[-1]
    return is_alias, has_variant, identifier


def match_model(provider, model_name, candidates):
    """Match one feed identity against targeted OpenRouter search results."""
    normalized_provider = normalize_provider(provider)
    source_name = normalize_model_name(model_name, provider=provider)
    source_without_date = normalize_model_name(
        model_name,
        provider=provider,
        strip_date=True,
    )

    prepared = []
    for candidate in candidates:
        if not isinstance(candidate, dict) or not candidate.get("id"):
            continue
        candidate_provider, candidate_names, alias_target = _candidate_identity(candidate)
        if not candidate_names:
            continue
        prepared.append({
            "record": candidate,
            "provider": candidate_provider,
            "names": candidate_names,
            "alias_target": alias_target,
        })

    exact_matches = [
        item for item in prepared
        if normalized_provider is not None
        and item["provider"] == normalized_provider
        and source_name in item["names"]
    ]
    if exact_matches:
        selected = min(exact_matches, key=lambda item: _variant_rank(item["record"]))
        return {
            "status": "matched",
            "match_type": "exact",
            "reason": "Normalized provider and model name match.",
            **_suggestion(selected["record"], normalized_provider, source_name, 1.0),
        }

    dated_matches = [
        item for item in prepared
        if normalized_provider is not None
        and item["provider"] == normalized_provider
        and source_without_date
        and any(
            normalize_model_name(
                name,
                provider=provider,
                strip_date=True,
            ) == source_without_date
            for name in item["names"]
        )
    ]
    if dated_matches:
        selected = min(dated_matches, key=lambda item: _variant_rank(item["record"]))
        return {
            "status": "matched",
            "match_type": "date_stripped",
            "reason": "Provider agrees and a recognized terminal date suffix was ignored.",
            **_suggestion(selected["record"], normalized_provider, source_name, 1.0),
        }

    suggestions = []
    for item in prepared:
        similarity = max(
            SequenceMatcher(None, source_without_date, name).ratio()
            for name in item["names"]
        )
        if similarity >= FUZZY_THRESHOLD:
            suggestions.append(
                _suggestion(item["record"], normalized_provider, source_name, similarity)
            )

    suggestions.sort(
        key=lambda suggestion: (
            -suggestion["similarity_score"],
            not suggestion["provider_matches"],
            _variant_rank(
                next(
                    item["record"]
                    for item in prepared
                    if item["record"].get("id") == suggestion["openrouter_id"]
                )
            ),
        )
    )

    if suggestions:
        return {
            "status": "fuzzy_suggestions",
            "match_type": "fuzzy",
            "reason": "No exact provider/model match; ranked fuzzy suggestions are available.",
            "suggestions": suggestions[:MAX_SUGGESTIONS],
        }

    return {
        "status": "not_found",
        "match_type": None,
        "reason": "No matching OpenRouter candidates were found.",
        "suggestions": [],
    }
