from datetime import date, datetime, timedelta
from io import BytesIO
from unittest.mock import Mock, patch

import pandas as pd
import requests
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase
from openpyxl import Workbook
from rest_framework.test import APIClient

from .models import ApiParameterChange, DeploymentInventory, NotificationLog, RetirementReminder

from .openrouter import (
    ModelConfirmationError,
    ModelNotFoundError,
    OpenRouterModelNotFoundError,
    OpenRouterRequestError,
    OpenRouterResponseError,
    OpenRouterTimeoutError,
    compare_models,
)
from .model_matcher import match_model
from .normalization import (
    model_search_terms,
    normalize_model_name,
    normalize_provider,
    strip_recognized_date_suffix,
)
from .services import (
    DEFAULT_LATEST_SPEC_URL,
    DEFAULT_PREVIOUS_SPEC_URL,
    _extract_chat_request_properties,
    build_deprecation_matcher,
    fetch_azure_deprecations,
    match_deprecated_models,
    read_excel_models,
    refresh_api_parameter_changes,
)


class OpenRouterComparisonTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def metadata_response(self, model_id, **metadata_fields):
        metadata = {
            "id": model_id,
            "name": model_id,
            **metadata_fields,
        }
        response = Mock(status_code=200)
        response.raise_for_status.return_value = None
        response.json.return_value = {"data": metadata}
        return response

    def search_response(self, *models):
        response = Mock(status_code=200)
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "data": list(models),
            "total_count": len(models),
            "links": {"next": None},
        }
        return response

    def test_comparison_fetches_and_compares_two_models(self):
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response({
                    "id": "openai/gpt-4o",
                    "name": "OpenAI: GPT-4o",
                    "canonical_slug": "openai/gpt-4o",
                }),
                self.search_response({
                    "id": "openai/gpt-5.1",
                    "name": "OpenAI: GPT-5.1",
                    "canonical_slug": "openai/gpt-5.1",
                }),
                self.metadata_response(
                    "openai/gpt-4o",
                    context_length=8000,
                    top_provider={"max_completion_tokens": 1000},
                    pricing={"prompt": "0.000002", "completion": "0.00001"},
                    architecture={
                        "input_modalities": ["text"],
                        "output_modalities": ["text"],
                    },
                    supported_parameters=["temperature", "top_p"],
                ),
                self.metadata_response(
                    "openai/gpt-5.1",
                    context_length=16000,
                    top_provider={"max_completion_tokens": 2000},
                    pricing={"prompt": "0.000001", "completion": "0.00002"},
                    architecture={
                        "input_modalities": ["text", "image"],
                        "output_modalities": ["text"],
                    },
                    supported_parameters=["temperature", "tools"],
                ),
            ],
        ) as get:
            result = compare_models(
                {"provider": "OpenAI", "model_id": "gpt-4o"},
                {"provider": "OpenAI", "model_id": "gpt-5.1"},
            )

        self.assertEqual(get.call_count, 4)
        self.assertEqual(get.call_args_list[0].args[0], "https://openrouter.ai/api/v1/models")
        self.assertEqual(
            get.call_args_list[0].kwargs["params"]["q"],
            "gpt-4o",
        )
        self.assertEqual(
            get.call_args_list[0].kwargs["params"]["output_modalities"],
            "all",
        )
        self.assertEqual(
            get.call_args_list[0].kwargs["params"]["limit"],
            100,
        )
        self.assertEqual(
            [call.args[0] for call in get.call_args_list[2:]],
            [
                "https://openrouter.ai/api/v1/model/openai/gpt-4o",
                "https://openrouter.ai/api/v1/model/openai/gpt-5.1",
            ],
        )
        self.assertEqual(result["original"]["match_type"], "exact")
        self.assertEqual(result["status"], "compared")
        self.assertEqual(
            result["comparison"]["limits"]["context_length"]["change"],
            "improvement",
        )
        self.assertEqual(
            result["comparison"]["pricing"]["input"][
                "original_per_million_tokens"
            ],
            2.0,
        )
        self.assertEqual(
            result["comparison"]["supported_parameters"]["shared"],
            ["temperature"],
        )
        self.assertEqual(
            result["comparison"]["supported_parameters"]["original_only"],
            ["top_p"],
        )
        self.assertEqual(
            result["comparison"]["supported_parameters"]["replacement_only"],
            ["tools"],
        )

    def test_missing_metadata_fields_do_not_break_comparison(self):
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response({
                    "id": "openai/gpt-4o",
                    "name": "OpenAI: GPT-4o",
                }),
                self.search_response({
                    "id": "openai/gpt-5.1",
                    "name": "OpenAI: GPT-5.1",
                }),
                self.metadata_response("openai/gpt-4o"),
                self.metadata_response("openai/gpt-5.1"),
            ],
        ):
            result = compare_models(
                {"provider": "OpenAI", "model_id": "gpt-4o"},
                {"provider": "OpenAI", "model_id": "gpt-5.1"},
            )

        self.assertEqual(
            result["comparison"]["limits"]["context_length"]["change"],
            "not_listed",
        )
        self.assertEqual(
            result["comparison"]["modalities"]["input"]["original_status"],
            "not_listed",
        )
        self.assertEqual(
            result["comparison"]["supported_parameters"]["replacement_status"],
            "not_listed",
        )

    def test_missing_openrouter_metadata_is_reported(self):
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response({
                    "id": "openai/gpt-4o",
                    "name": "OpenAI: GPT-4o",
                }),
                self.search_response({
                    "id": "openai/gpt-5.1",
                    "name": "OpenAI: GPT-5.1",
                }),
                Mock(status_code=404),
            ],
        ):
            with self.assertRaises(OpenRouterModelNotFoundError):
                compare_models(
                    {"provider": "OpenAI", "model_id": "gpt-4o"},
                    {"provider": "OpenAI", "model_id": "gpt-5.1"},
                )

        with patch(
            "monitor.openrouter.requests.get",
            return_value=self.search_response(),
        ):
            with self.assertRaises(ModelNotFoundError):
                compare_models(
                    {"provider": "OpenAI", "model_id": "missing-model"},
                    {"provider": "OpenAI", "model_id": "another-missing-model"},
                )

    def test_openrouter_timeout_and_search_errors_are_reported(self):
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=requests.Timeout(),
        ):
            with self.assertRaises(OpenRouterTimeoutError):
                compare_models(
                    {"provider": "OpenAI", "model_id": "gpt-4o"},
                    {"provider": "OpenAI", "model_id": "gpt-5.1"},
                )

        error_response = Mock(status_code=503)
        error_response.raise_for_status.side_effect = requests.HTTPError("unavailable")
        with patch("monitor.openrouter.requests.get", return_value=error_response):
            with self.assertRaises(OpenRouterRequestError):
                compare_models(
                    {"provider": "OpenAI", "model_id": "gpt-4o"},
                    {"provider": "OpenAI", "model_id": "gpt-5.1"},
                )

    def test_openrouter_http_and_invalid_response_errors_are_reported(self):
        error_response = Mock(status_code=503)
        error_response.raise_for_status.side_effect = requests.HTTPError("unavailable")
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response({
                    "id": "openai/gpt-4o",
                    "name": "OpenAI: GPT-4o",
                }),
                self.search_response({
                    "id": "openai/gpt-5.1",
                    "name": "OpenAI: GPT-5.1",
                }),
                self.metadata_response("openai/gpt-4o"),
                error_response,
            ],
        ):
            with self.assertRaises(OpenRouterRequestError):
                compare_models(
                    {"provider": "OpenAI", "model_id": "gpt-4o"},
                    {"provider": "OpenAI", "model_id": "gpt-5.1"},
                )

        cache.clear()
        invalid_response = Mock(status_code=200)
        invalid_response.raise_for_status.return_value = None
        invalid_response.json.side_effect = ValueError("invalid JSON")
        cache.clear()
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response({
                    "id": "openai/gpt-4o",
                    "name": "OpenAI: GPT-4o",
                }),
                self.search_response({
                    "id": "openai/gpt-5.1",
                    "name": "OpenAI: GPT-5.1",
                }),
                self.metadata_response("openai/gpt-4o"),
                invalid_response,
            ],
        ):
            with self.assertRaises(OpenRouterResponseError):
                compare_models(
                    {"provider": "OpenAI", "model_id": "gpt-4o"},
                    {"provider": "OpenAI", "model_id": "gpt-5.1"},
                )

    def test_model_metadata_is_cached_independently(self):
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response({"id": "openai/gpt-4o", "name": "OpenAI: GPT-4o"}),
                self.search_response({"id": "openai/gpt-5.1", "name": "OpenAI: GPT-5.1"}),
                self.metadata_response("openai/gpt-4o"),
                self.metadata_response("openai/gpt-5.1"),
                self.search_response({"id": "openai/gpt-6", "name": "OpenAI: GPT-6"}),
                self.metadata_response("openai/gpt-6"),
            ],
        ) as get:
            compare_models(
                {"provider": "OpenAI", "model_id": "gpt-4o"},
                {"provider": "OpenAI", "model_id": "gpt-5.1"},
            )
            compare_models(
                {"provider": "OpenAI", "model_id": "gpt-4o"},
                {"provider": "OpenAI", "model_id": "gpt-6"},
            )

        self.assertEqual(get.call_count, 6)

    def test_comparison_endpoint_validates_payload(self):
        client = APIClient()
        invalid_response = client.post(
            "/api/v1/models/compare/",
            {"original": {"provider": "OpenAI", "model_id": "gpt-4o"}},
            format="json",
        )
        self.assertEqual(invalid_response.status_code, 400)

    def test_comparison_endpoint_falls_back_cleanly_when_catalogs_unavailable(self):
        client = APIClient()
        with patch(
            "monitor.openrouter.requests.get",
            return_value=Mock(status_code=404),
        ):
            result = client.post(
                "/api/v1/models/compare/",
                {
                    "original": {"provider": "OpenAI", "model_id": "gpt-4o"},
                    "replacement": {"provider": "OpenAI", "model_id": "gpt-5.1"},
                },
                format="json",
            )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["source"], "Inventory")
        self.assertEqual(result.data["original"]["match_type"], "inventory_fallback")
        self.assertEqual(result.data["replacement"]["match_type"], "inventory_fallback")

    def test_comparison_endpoint_uses_models_dev_and_litellm_and_lifecycle_includes_provider(self):
        DeploymentInventory.objects.create(
            project_name="Project Alpha",
            deployment_id="dep-1",
            model_name="gpt-4o",
            azure_service="azure",
            lifecycle_status="Retiring",
            successor_model="gpt-5.1",
        )
        client = APIClient()
        lifecycle_resp = client.get("/api/v1/lifecycle/")
        self.assertEqual(lifecycle_resp.status_code, 200)
        self.assertEqual(lifecycle_resp.data["models"][0]["provider"], "azure")

        azure_shard = {
            "id": "azure",
            "models": {
                "gpt-4o": {
                    "id": "gpt-4o",
                    "name": "GPT-4o",
                    "limit": {"context": 128000, "output": 16384},
                    "cost": {"text": {"input": {"price": 2.5}, "output": {"price": 10}}},
                    "modalities": {"input": ["text", "image/png"], "output": ["text"]},
                    "capabilities": {"temperature": True, "tools": {"supported": True}},
                },
            },
        }
        litellm_catalog = {
            "azure/gpt-5.1": {
                "litellm_provider": "azure",
                "max_input_tokens": 400000,
                "max_output_tokens": 128000,
                "input_cost_per_token": 0.00000125,
                "output_cost_per_token": 0.00001,
                "mode": "chat",
                "supports_reasoning": True,
            }
        }

        def fake_get(url, **kwargs):
            resp = Mock(status_code=200)
            resp.raise_for_status.return_value = None
            if "models.dev/experimental/v2.0/providers/azure.json" in url:
                resp.json.return_value = azure_shard
            elif "model_prices_and_context_window.json" in url:
                resp.json.return_value = litellm_catalog
            else:
                resp.json.return_value = {}
            return resp

        with patch("monitor.openrouter.requests.get", side_effect=fake_get):
            response = client.post(
                "/api/v1/models/compare/",
                {
                    "original": {"provider": "azure", "model_id": "gpt-4o"},
                    "replacement": {"provider": "azure", "model_id": "gpt-5.1"},
                },
                format="json",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["source"], "models.dev + LiteLLM")
        self.assertEqual(response.data["original"]["openrouter_id"], "azure/gpt-4o")
        self.assertEqual(response.data["replacement"]["openrouter_id"], "azure/gpt-5.1")
        self.assertEqual(response.data["comparison"]["limits"]["context_length"]["change"], "improvement")

    def test_alias_metadata_resolves_target_and_keeps_alias_trace(self):
        alias_candidate = {
            "id": "~google/gemini-neon-latest",
            "alias_target": "google/gemini-2.5-pro",
            "name": "Google: Gemini Neon Latest",
        }
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response(alias_candidate),
                self.search_response({
                    "id": "openai/gpt-5.1",
                    "name": "OpenAI: GPT-5.1",
                }),
                self.metadata_response("google/gemini-2.5-pro"),
                self.metadata_response("openai/gpt-5.1"),
            ],
        ) as get:
            result = compare_models(
                {"provider": "Google", "model_id": "gemini-2.5-pro"},
                {"provider": "OpenAI", "model_id": "gpt-5.1"},
            )

        self.assertEqual(
            get.call_args_list[2].args[0],
            "https://openrouter.ai/api/v1/model/google/gemini-2.5-pro",
        )
        self.assertEqual(
            result["original"]["alias_id"],
            "~google/gemini-neon-latest",
        )
        self.assertEqual(
            result["original"]["alias_target"],
            "google/gemini-2.5-pro",
        )

    def test_fuzzy_matches_automatically_use_highest_ranked_candidate(self):
        candidate = {
            "id": "openai/gpt-5",
            "name": "OpenAI: GPT-5",
            "canonical_slug": "openai/gpt-5",
        }
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response(candidate),
                self.metadata_response("openai/gpt-5"),
            ],
        ):
            result = compare_models(
                {"provider": "Azure", "model_id": "gpt-5"},
                {"provider": "Azure", "model_id": "gpt-5"},
            )

        self.assertEqual(result["status"], "compared")
        self.assertEqual(
            result["original"]["match_type"],
            "fuzzy_auto",
        )
        self.assertEqual(
            result["original"]["matched_openrouter_id"],
            "openai/gpt-5",
        )

    def test_invalid_fuzzy_confirmation_is_rejected(self):
        candidate = {
            "id": "openai/gpt-5",
            "name": "OpenAI: GPT-5",
        }
        with patch(
            "monitor.openrouter.requests.get",
            side_effect=[
                self.search_response(candidate),
                self.search_response(candidate),
            ],
        ):
            with self.assertRaises(ModelConfirmationError):
                compare_models(
                    {"provider": "Azure", "model_id": "gpt-5"},
                    {"provider": "Azure", "model_id": "gpt-5"},
                    {"original": "openai/not-a-suggestion"},
                )


class ModelNormalizationTests(TestCase):
    def test_known_provider_normalization_and_unknown_provider_rejection(self):
        self.assertEqual(normalize_provider("OpenAI"), "openai")
        self.assertEqual(normalize_provider("Anthropic"), "anthropic")
        self.assertEqual(normalize_provider("Google"), "google")
        self.assertEqual(normalize_provider("xAI"), "x-ai")
        self.assertIsNone(normalize_provider("Unlisted Provider"))

    def test_model_normalization_preserves_meaningful_versions_and_separators(self):
        self.assertEqual(
            normalize_model_name("OpenAI: GPT-6.2-Sol", "OpenAI"),
            "gpt-6.2-sol",
        )
        self.assertEqual(
            normalize_model_name("openai/gpt-5.1", "OpenAI"),
            "gpt-5.1",
        )
        self.assertEqual(
            normalize_model_name("claude-3.5-sonnet", "Anthropic"),
            "claude-3.5-sonnet",
        )
        self.assertEqual(
            normalize_model_name("gemini-2.5-pro", "Google"),
            "gemini-2.5-pro",
        )

    def test_only_valid_terminal_date_suffixes_are_stripped(self):
        self.assertEqual(
            strip_recognized_date_suffix("gpt-5-2025-08-07"),
            "gpt-5",
        )
        self.assertEqual(
            strip_recognized_date_suffix("claude-3.5-sonnet-20250807"),
            "claude-3.5-sonnet",
        )
        self.assertEqual(
            strip_recognized_date_suffix("gpt-5.1"),
            "gpt-5.1",
        )
        self.assertEqual(
            strip_recognized_date_suffix("gpt-5-2025-13-40"),
            "gpt-5-2025-13-40",
        )

    def test_search_terms_include_original_and_date_stripped_name(self):
        self.assertEqual(
            model_search_terms("gpt-5-2025-08-07", provider="OpenAI"),
            ["gpt-5-2025-08-07", "gpt-5"],
        )


class ModelMatcherTests(TestCase):
    def test_exact_provider_and_model_match(self):
        result = match_model(
            "OpenAI",
            "gpt-6.2-sol",
            [{
                "id": "openai/gpt-6.2-sol",
                "canonical_slug": "openai/gpt-6.2-sol-20261117",
                "name": "OpenAI: GPT-6.2 Sol",
            }],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["match_type"], "exact")
        self.assertEqual(result["openrouter_id"], "openai/gpt-6.2-sol")

    def test_date_stripped_match_preserves_dotted_and_dashed_versions(self):
        result = match_model(
            "OpenAI",
            "gpt-5-2025-08-07",
            [{
                "id": "openai/gpt-5",
                "canonical_slug": "openai/gpt-5-20261117",
                "name": "OpenAI: GPT-5",
            }],
        )
        self.assertEqual(result["match_type"], "date_stripped")

    def test_provider_aliases_and_wrong_provider_do_not_exact_match(self):
        candidate = {
            "id": "x-ai/grok-4",
            "name": "xAI: Grok 4",
        }
        result = match_model("xAI", "grok-4", [candidate])
        self.assertEqual(result["match_type"], "exact")

        wrong_provider = match_model("OpenAI", "grok-4", [candidate])
        self.assertEqual(wrong_provider["status"], "fuzzy_suggestions")
        self.assertFalse(wrong_provider["suggestions"][0]["provider_matches"])

    def test_variants_match_base_and_base_model_is_preferred(self):
        result = match_model(
            "OpenAI",
            "gpt-5.1",
            [
                {"id": "openai/gpt-5.1:free", "name": "OpenAI: GPT-5.1"},
                {"id": "openai/gpt-5.1:batch", "name": "OpenAI: GPT-5.1"},
                {"id": "openai/gpt-5.1", "name": "OpenAI: GPT-5.1"},
            ],
        )
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["openrouter_id"], "openai/gpt-5.1")

    def test_alias_matches_using_explicit_target_and_preserves_trace(self):
        result = match_model(
            "Google",
            "gemini-2.5-pro",
            [{
                "id": "~google/gemini-latest",
                "alias_target": "google/gemini-2.5-pro",
                "name": "Google: Gemini Latest",
            }],
        )
        self.assertEqual(result["match_type"], "exact")
        self.assertEqual(result["openrouter_id"], "~google/gemini-latest")
        self.assertEqual(result["alias_target"], "google/gemini-2.5-pro")

    def test_fuzzy_suggestions_include_similarity_score(self):
        result = match_model(
            "Anthropic",
            "claude-sonnet-4-5",
            [{
                "id": "anthropic/claude-sonnet-4.5",
                "name": "Anthropic: Claude Sonnet 4.5",
            }],
        )
        self.assertEqual(result["status"], "fuzzy_suggestions")
        self.assertEqual(result["match_type"], "fuzzy")
        self.assertIn("similarity_score", result["suggestions"][0])
        self.assertTrue(result["suggestions"][0]["provider_matches"])

    def test_fuzzy_suggestions_rank_similarity_before_provider_agreement(self):
        result = match_model(
            "OpenAI",
            "gpt-5.1",
            [
                {
                    "id": "openai/gpt-5",
                    "name": "OpenAI: GPT-5",
                },
                {
                    "id": "google/gpt-5.1",
                    "name": "Google: GPT-5.1",
                },
            ],
        )

        self.assertEqual(result["status"], "fuzzy_suggestions")
        self.assertEqual(
            result["suggestions"][0]["openrouter_id"],
            "google/gpt-5.1",
        )
        self.assertGreater(
            result["suggestions"][0]["similarity_score"],
            result["suggestions"][1]["similarity_score"],
        )

    def test_missing_openrouter_identity_metadata_is_ignored(self):
        result = match_model(
            "OpenAI",
            "gpt-4o",
            [{"name": "OpenAI: GPT-4o"}],
        )
        self.assertEqual(result["status"], "not_found")


class UploadWorkflowTests(TestCase):
    def test_feed_provider_is_preserved_in_azure_records(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "items": [{
                "title": "Azure: retired-model",
                "url": "https://example.test/deprecation",
                "_deprecation": {
                    "provider": "Azure",
                    "model_id": "retired-model",
                    "replacement_models": [
                        "replacement-one",
                        "replacement-two",
                    ],
                },
            }]
        }

        with patch("monitor.services.requests.get", return_value=response):
            records = fetch_azure_deprecations()

        self.assertEqual(records[0]["provider"], "Azure")
        self.assertEqual(
            records[0]["replacement_models"],
            ["replacement-one", "replacement-two"],
        )

    def test_excel_upload_still_returns_matches_and_multiple_replacements(self):
        workbook = BytesIO()
        inventory = pd.DataFrame({
            "model id": ["legacy-model"],
            "version-name": ["v1"],
            "project-name": ["Project Alpha"],
        })
        with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
            inventory.to_excel(
                writer,
                sheet_name="Azure Services",
                index=False,
            )

        client = APIClient()
        with patch(
            "monitor.services.fetch_azure_deprecations",
            return_value=[{
                "provider": "Azure",
                "model_id": "legacy-model",
                "replacement_models": ["replacement-one", "replacement-two"],
                "risk": "Low",
            }],
        ):
            response = client.post(
                "/api/v1/models/upload-excel/",
                {
                    "file": SimpleUploadedFile(
                        "inventory.xlsx",
                        workbook.getvalue(),
                        content_type=(
                            "application/vnd.openxmlformats-officedocument."
                            "spreadsheetml.sheet"
                        ),
                    )
                },
                format="multipart",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["matched_count"], 1)
        self.assertEqual(
            response.data["matched_models"][0]["replacement_models"],
            ["replacement-one", "replacement-two"],
        )


class ProjectNameMatchingTests(TestCase):
    def test_read_excel_models_preserves_projects_for_duplicate_model_ids(self):
        workbook = BytesIO()
        inventory = pd.DataFrame({
            "model id": ["azure-model", " azure-model "],
            "version-name": ["v1", "v2"],
            "project-name": ["Project Alpha", "Project Beta"],
        })

        with pd.ExcelWriter(workbook, engine="openpyxl") as writer:
            inventory.to_excel(
                writer,
                sheet_name="Azure Services",
                index=False,
            )

        workbook.seek(0)
        models = read_excel_models(workbook)

        self.assertEqual(len(models), 2)
        self.assertEqual(set(models["model id"]), {"azure-model"})
        self.assertEqual(
            set(models["project-name"]),
            {"Project Alpha", "Project Beta"},
        )


class AuthEndpointTests(TestCase):
    def test_register_and_login_with_email_and_password(self):
        client = APIClient()

        register_res = client.post(
            "/api/v1/auth/register/",
            {"email": "User@Example.com", "password": "secret123"},
            format="json",
        )
        self.assertEqual(register_res.status_code, 201)
        self.assertEqual(register_res.data["user"]["email"], "user@example.com")
        self.assertTrue(register_res.data["token"])

        login_res = client.post(
            "/api/v1/auth/login/",
            {"email": "user@example.com", "password": "secret123"},
            format="json",
        )
        self.assertEqual(login_res.status_code, 200)
        self.assertEqual(login_res.data["user"]["email"], "user@example.com")
        self.assertTrue(login_res.data["token"])

    def test_login_rejects_invalid_credentials(self):
        client = APIClient()
        client.post(
            "/api/v1/auth/register/",
            {"email": "alice@example.com", "password": "secret123"},
            format="json",
        )

        bad_res = client.post(
            "/api/v1/auth/login/",
            {"email": "alice@example.com", "password": "wrongpassword"},
            format="json",
        )
        self.assertEqual(bad_res.status_code, 401)
        self.assertIn("error", bad_res.data)

    def test_register_rejects_invalid_email_and_short_password(self):
        client = APIClient()
        bad_email = client.post(
            "/api/v1/auth/register/",
            {"email": "not-an-email", "password": "secret123"},
            format="json",
        )
        self.assertEqual(bad_email.status_code, 400)

        short_pw = client.post(
            "/api/v1/auth/register/",
            {"email": "bob@example.com", "password": "123"},
            format="json",
        )
        self.assertEqual(short_pw.status_code, 400)

    def test_matched_records_include_all_associated_project_names(self):
        excel_models = pd.DataFrame({
            "model id": ["azure-model", "azure-model"],
            "version-name": ["v1", "v2"],
            "project-name": ["Project Alpha", "Project Beta"],
        })
        azure_records = [{
            "model_id": "Azure-Model",
            "risk": "Low",
        }]

        results = match_deprecated_models(excel_models, azure_records)

        self.assertEqual(results["matched_count"], 1)
        self.assertEqual(
            results["matched_models"][0]["project_name"],
            "Project Alpha, Project Beta",
        )


class InventoryUploadAndMatchingTests(TestCase):
    SAMPLE_RECORDS = [
        {
            "provider": "OpenAI",
            "model_id": "gpt-5-mini-2025-08-07",
            "deprecation_date": "2026-06-11",
            "shutdown_date": "2026-12-11",
            "replacement_models": ["gpt-6.1-terra"],
            "days_remaining": -1,
        },
        {
            "provider": "Azure",
            "model_id": "gpt-5-mini",
            "deprecation_date": "2027-07-13",
            "shutdown_date": "2027-07-13",
            "replacement_models": None,
            "days_remaining": 213,
        },
        {
            "provider": "OpenAI",
            "model_id": "gpt-4o-2024-05-13",
            "deprecation_date": "2026-04-22",
            "shutdown_date": "2026-10-23",
            "replacement_models": ["gpt-5.6-sol"],
            "days_remaining": -50,
        },
        {
            "provider": "OpenAI",
            "model_id": "gpt-4o-2024-11-20",
            "deprecation_date": "2026-10-14",
            "shutdown_date": "2027-01-14",
            "replacement_models": ["gpt-6-luna"],
            "days_remaining": 33,
        },
        {
            "provider": "Azure",
            "model_id": "gpt-4o",
            "deprecation_date": "2027-01-14",
            "shutdown_date": "2027-01-14",
            "replacement_models": ["gpt-5.1"],
            "days_remaining": 33,
        },
        {
            "provider": "Anthropic",
            "model_id": "claude-opus-4-5-20251101",
            "deprecation_date": "2026-11-23",
            "shutdown_date": "2027-01-22",
            "replacement_models": ["claude-opus-5-5"],
            "days_remaining": 41,
        },
        {
            "provider": "Google",
            "model_id": "gemini-4-argon",
            "deprecation_date": "2026-12-15",
            "shutdown_date": "2026-12-15",
            "replacement_models": ["gemini-4-carbon"],
            "days_remaining": 3,
        },
        {
            "provider": "OpenAI",
            "model_id": "gpt-4.1-2025-04-14",
            "deprecation_date": "2026-10-14",
            "shutdown_date": "2027-01-14",
            "replacement_models": ["gpt-6-luna"],
            "days_remaining": 33,
        },
    ]

    def _make_workbook_bytes(self, headers, rows):
        wb = Workbook()
        ws = wb.active
        ws.title = "Azure Services"
        ws.append(headers)
        for row in rows:
            ws.append(row)
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_upload_appends_new_inventory_items_and_preserves_existing_items(self):
        DeploymentInventory.objects.create(
            project_name="OldProject",
            deployment_id="old-dep-1",
            model_name="gpt-4o",
            azure_service="Azure OpenAI",
        )

        xlsx_bytes = self._make_workbook_bytes(
            ["Project", "Model", "Version", "Provider", "Rep Name", "Rep Email"],
            [
                ["Project1", "claude-opus-4-5", datetime(2025, 11, 1), "Anthropic", "Alice", "alice@example.com"],
                ["Project2", "gemini-4-argon", None, "", "Bob", "bob@example.com"],
                ["Project3", "gpt-5-mini", datetime(2025, 8, 7), "Azure", "Carol", "carol@example.com"],
            ],
        )

        client = APIClient()
        with patch("monitor.services.fetch_all_deprecations", return_value=self.SAMPLE_RECORDS):
            upload_resp = client.post(
                "/api/v1/inventory/upload/",
                {
                    "file": SimpleUploadedFile(
                        "current.xlsx",
                        xlsx_bytes,
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                format="multipart",
            )

        self.assertEqual(upload_resp.status_code, 200)
        self.assertEqual(upload_resp.data["saved_count"], 3)
        self.assertEqual(upload_resp.data["skipped_count"], 0)

        list_resp = client.get("/api/v1/inventory/")
        self.assertEqual(list_resp.status_code, 200)
        deployments = list_resp.data["deployments"]
        self.assertEqual(len(deployments), 4)
        self.assertIn("old-dep-1", [d["deployment_id"] for d in deployments])
        self.assertNotIn("status", deployments[0])

        by_proj = {d["project"]: d for d in deployments}
        self.assertEqual(by_proj["OldProject"]["model"], "gpt-4o")
        self.assertEqual(by_proj["Project1"]["provider"], "Anthropic")
        self.assertEqual(by_proj["Project1"]["version"], "2025-11-01")
        self.assertEqual(by_proj["Project2"]["provider"], "Google")
        self.assertEqual(by_proj["Project3"]["provider"], "Azure")

        db_p1 = DeploymentInventory.objects.get(project_name="Project1")
        self.assertEqual(db_p1.retirement_date, date(2027, 1, 22))
        db_p3 = DeploymentInventory.objects.get(project_name="Project3")
        self.assertEqual(db_p3.retirement_date, date(2027, 7, 13))

    def test_upload_skips_existing_and_repeated_deployment_ids(self):
        DeploymentInventory.objects.create(
            project_name="Original Project",
            deployment_id="shared-deployment",
            model_name="original-model",
        )
        workbook = self._make_workbook_bytes(
            ["Project", "Model", "Deployment ID"],
            [
                ["Updated Project", "updated-model", "shared-deployment"],
                ["New Project", "new-model", "new-deployment"],
                ["Duplicate New Project", "duplicate-model", "new-deployment"],
            ],
        )

        with patch("monitor.services.fetch_all_deprecations", return_value=[]):
            response = APIClient().post(
                "/api/v1/inventory/upload/",
                {
                    "file": SimpleUploadedFile(
                        "append.xlsx",
                        workbook,
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                format="multipart",
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["saved_count"], 1)
        self.assertEqual(response.data["skipped_count"], 2)
        self.assertEqual(DeploymentInventory.objects.count(), 2)
        existing = DeploymentInventory.objects.get(deployment_id="shared-deployment")
        self.assertEqual(existing.project_name, "Original Project")
        self.assertEqual(existing.model_name, "original-model")
        self.assertTrue(
            DeploymentInventory.objects.filter(deployment_id="new-deployment").exists()
        )

    def test_empty_upload_keeps_existing_inventory_intact(self):
        DeploymentInventory.objects.create(
            project_name="ExistingProject",
            deployment_id="existing-dep-1",
            model_name="gpt-4o",
            azure_service="Azure",
        )
        empty_bytes = self._make_workbook_bytes(["Project", "Model"], [])

        client = APIClient()
        with patch("monitor.services.fetch_all_deprecations", return_value=self.SAMPLE_RECORDS):
            resp = client.post(
                "/api/v1/inventory/upload/",
                {
                    "file": SimpleUploadedFile(
                        "empty.xlsx",
                        empty_bytes,
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                format="multipart",
            )

        self.assertEqual(resp.status_code, 400)
        self.assertEqual(DeploymentInventory.objects.count(), 1)

    def test_provider_aware_and_strict_version_matching(self):
        with patch("monitor.services.fetch_all_deprecations", return_value=self.SAMPLE_RECORDS):
            match = build_deprecation_matcher()

        # Exact versioned match for OpenAI vs unversioned fallback for Azure
        self.assertEqual(match("gpt-5-mini", "2025-08-07 00:00:00", "OpenAI")["retirement_date"], date(2026, 12, 11))
        self.assertEqual(match("gpt-5-mini", "2025-08-07 00:00:00", "Azure OpenAI")["retirement_date"], date(2027, 7, 13))

        # Non-deprecated OpenAI version should not inherit another version's or Azure's retirement
        self.assertEqual(match("gpt-4o", "2025-99-99", "OpenAI")["status"], "Active")
        self.assertEqual(match("gpt-4o", "2024-11-20", "OpenAI")["retirement_date"], date(2027, 1, 14))
        self.assertEqual(match("gpt-4o", "2024-05-13", "OpenAI")["retirement_date"], date(2026, 10, 23))

        # Blank version on a versioned-only provider still resolves provider record
        self.assertEqual(match("gpt-4.1", "", "OpenAI")["retirement_date"], date(2027, 1, 14))

        # Compact YYYYMMDD Anthropic match from YYYY-MM-DD
        self.assertEqual(match("claude-opus-4-5", "2025-11-01", "Anthropic")["retirement_date"], date(2027, 1, 22))

    def test_inventory_delete_removes_single_deployment(self):
        target = DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="ait-del-target",
            model_name="gpt-4o",
        )
        keeper = DeploymentInventory.objects.create(
            project_name="CFC",
            deployment_id="cfc-keep",
            model_name="gpt-4o-mini",
        )

        client = APIClient()
        del_res = client.delete(f"/api/v1/inventory/{target.id}/")
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.data["deleted_count"], 1)
        self.assertFalse(DeploymentInventory.objects.filter(id=target.id).exists())
        self.assertTrue(DeploymentInventory.objects.filter(id=keeper.id).exists())

        missing_res = client.delete(f"/api/v1/inventory/{target.id}/")
        self.assertEqual(missing_res.status_code, 404)


class ApiParameterChangesInventoryMatchTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def _make_workbook_bytes(self, headers, rows):
        wb = Workbook()
        ws = wb.active
        ws.title = "Azure Services"
        ws.append(headers)
        for row in rows:
            ws.append(row)
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()

    def test_param_changes_and_dashboard_only_return_matched_excel_models(self):
        DeploymentInventory.objects.create(
            project_name="Project Alpha",
            deployment_id="dep-1",
            model_name="GPT-4o",
            azure_service="Azure",
        )
        DeploymentInventory.objects.create(
            project_name="Project Beta",
            deployment_id="dep-2",
            model_name="gpt-4o",
            azure_service="Azure",
        )
        DeploymentInventory.objects.create(
            project_name="Project Gamma",
            deployment_id="dep-3",
            model_name="whisper",
            azure_service="Azure",
        )
        ApiParameterChange.objects.create(
            parameter_name="max_tokens",
            change_type="deprecated",
            severity="Warning",
            summary="max_tokens marked deprecated",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-4o", "codestral-2508", "gemma-2-27b-it"],
        )
        ApiParameterChange.objects.create(
            parameter_name="reasoning_effort",
            change_type="added",
            severity="Info",
            summary="Optional parameter reasoning_effort added",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-5", "mistral-large-4-0"],
        )

        client = APIClient()
        param_resp = client.get("/api/v1/param-changes/")
        self.assertEqual(param_resp.status_code, 200)
        by_param = {item["parameter"]: item for item in param_resp.data["changes"]}

        self.assertEqual(by_param["max_tokens"]["affected_models"], ["GPT-4o"])
        self.assertEqual(by_param["max_tokens"]["affected_projects"], ["Project Alpha", "Project Beta"])
        self.assertEqual(by_param["max_tokens"]["affected_deployments"], 2)

        self.assertEqual(by_param["reasoning_effort"]["affected_models"], [])
        self.assertEqual(by_param["reasoning_effort"]["affected_projects"], [])
        self.assertEqual(by_param["reasoning_effort"]["affected_deployments"], 0)

        dash_resp = client.get("/api/v1/dashboard/summary/")
        self.assertEqual(dash_resp.status_code, 200)
        dash_by_param = {item["parameter"]: item for item in dash_resp.data["api_parameter_changes"]}
        self.assertEqual(dash_by_param["max_tokens"]["affected_models"], ["GPT-4o"])
        self.assertEqual(dash_by_param["reasoning_effort"]["affected_models"], [])

    def test_refresh_includes_all_openrouter_models_past_provider_cap_and_syncs_on_upload(self):
        DeploymentInventory.objects.create(
            project_name="Project Alpha",
            deployment_id="dep-1",
            model_name="gpt-4o-mini",
            azure_service="Azure",
        )
        DeploymentInventory.objects.create(
            project_name="Project Old",
            deployment_id="dep-old",
            model_name="stale-model",
            azure_service="Azure",
        )

        openrouter_models = [
            {"id": f"openai/gpt-4.{i}", "supported_parameters": ["max_tokens"]}
            for i in range(6)
        ] + [
            {"id": "openai/gpt-4o-mini", "supported_parameters": ["max_tokens"]},
            {"id": "anthropic/claude-fable-5", "supported_parameters": ["max_tokens"]},
        ]

        def fake_get(url, timeout=15):
            resp = Mock()
            resp.raise_for_status.return_value = None
            if "openrouter.ai" in url:
                resp.json.return_value = {"data": openrouter_models}
            else:
                resp.side_effect = requests.RequestException("use fallback specs")
                raise requests.RequestException("use fallback specs")
            return resp

        with patch("monitor.services.requests.get", side_effect=fake_get):
            refresh_api_parameter_changes()

        client = APIClient()
        param_resp = client.get("/api/v1/param-changes/")
        by_param = {item["parameter"]: item for item in param_resp.data["changes"]}
        # gpt-4o-mini is the 7th openai model and must still match max_tokens
        self.assertEqual(by_param["max_tokens"]["affected_models"], ["gpt-4o-mini"])
        self.assertEqual(
            by_param["data_sources"]["affected_models"],
            ["gpt-4o-mini", "stale-model"],
        )

        # Uploading a new Excel sheet removes stale-model and picks up new-excel-model
        xlsx_bytes = self._make_workbook_bytes(
            ["Project", "Model", "Provider"],
            [
                ["Project Beta", "gpt-4o-mini", "Azure"],
                ["Project Beta", "new-excel-model", "Azure"],
            ],
        )
        with (
            patch("monitor.services.fetch_all_deprecations", return_value=[]),
            patch("monitor.services.requests.get", side_effect=fake_get),
        ):
            upload_resp = client.post(
                "/api/v1/inventory/upload/",
                {
                    "file": SimpleUploadedFile(
                        "updated.xlsx",
                        xlsx_bytes,
                        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
                format="multipart",
            )
        self.assertEqual(upload_resp.status_code, 200)

        updated_resp = client.get("/api/v1/param-changes/")
        updated_by_param = {item["parameter"]: item for item in updated_resp.data["changes"]}
        self.assertEqual(updated_by_param["max_tokens"]["affected_models"], ["gpt-4o-mini"])
        self.assertEqual(
            updated_by_param["data_sources"]["affected_models"],
            ["gpt-4o-mini", "new-excel-model"],
        )

    def test_non_chat_models_are_excluded_from_parameter_changes_and_notifications(self):
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="ait-gpt-4o-default",
            model_name="gpt-4o",
            azure_service="azure",
            rep_email="owner@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="ait-embed-v-4-0-1",
            model_name="embed-v-4-0",
            model_version="1",
            azure_service="azure",
            rep_email="owner@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="ait-whisper-1",
            model_name="whisper",
            model_version="1",
            azure_service="azure",
            rep_email="owner@example.com",
        )

        openrouter_models = [
            {"id": "openai/gpt-4o", "supported_parameters": ["max_tokens"]},
        ]

        def fake_get(url, timeout=15):
            if "openrouter.ai" in url:
                resp = Mock()
                resp.raise_for_status.return_value = None
                resp.json.return_value = {"data": openrouter_models}
                return resp
            raise requests.RequestException("use fallback specs")

        with patch("monitor.services.requests.get", side_effect=fake_get):
            refresh_api_parameter_changes()

        client = APIClient()
        param_resp = client.get("/api/v1/param-changes/")
        by_param = {item["parameter"]: item for item in param_resp.data["changes"]}
        self.assertEqual(by_param["data_sources"]["affected_models"], ["gpt-4o"])

        # Even if a stale DB entry mentions embed-v-4-0, deployment matching excludes non-chat models.
        ds_change = ApiParameterChange.objects.get(parameter_name="data_sources")
        ds_change.affected_models = ["gpt-4o", "embed-v-4-0", "whisper"]
        ds_change.save(update_fields=["affected_models"])

        stale_param_resp = client.get("/api/v1/param-changes/")
        stale_by_param = {item["parameter"]: item for item in stale_param_resp.data["changes"]}
        self.assertEqual(stale_by_param["data_sources"]["affected_models"], ["gpt-4o"])
        self.assertNotIn("embed-v-4-0", stale_by_param["data_sources"]["affected_models"])
        self.assertNotIn("whisper", stale_by_param["data_sources"]["affected_models"])


class AzureOpenApiSpecComparisonTests(TestCase):
    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def test_default_spec_urls_point_to_official_2024_10_21_and_v1_specs(self):
        self.assertIn("specification/cognitiveservices/data-plane/OpenAIInference/stable/2024-10-21/inference.json", DEFAULT_PREVIOUS_SPEC_URL)
        self.assertIn("specification/ai/data-plane/OpenAI.v1/azure-v1-v1-generated.json", DEFAULT_LATEST_SPEC_URL)

    def test_refresh_compares_allof_2024_10_21_and_openapi32_v1_specs_without_false_type_changes(self):
        prev_spec = {
            "info": {"version": "2024-10-21"},
            "components": {
                "schemas": {
                    "chatCompletionsRequestCommon": {
                        "properties": {
                            "temperature": {"type": "number"},
                            "max_tokens": {"type": "integer"},
                            "user": {"type": "string"},
                        }
                    },
                    "createChatCompletionRequest": {
                        "allOf": [
                            {"$ref": "#/components/schemas/chatCompletionsRequestCommon"},
                            {
                                "required": ["messages"],
                                "properties": {
                                    "messages": {"type": "array"},
                                    "data_sources": {"type": "array"},
                                    "seed": {"type": "integer"},
                                    "function_call": {
                                        "oneOf": [
                                            {"type": "string", "enum": ["none", "auto"]},
                                            {"type": "object"},
                                        ],
                                        "deprecated": True,
                                    },
                                },
                            },
                        ]
                    },
                }
            },
        }
        latest_spec = {
            "openapi": "3.2.0",
            "info": {"version": "v1"},
            "components": {
                "schemas": {
                    "OpenAI.ReasoningEffort": {
                        "anyOf": [
                            {"type": "string", "enum": ["none", "low", "medium", "high"]},
                            {"type": "null"},
                        ]
                    },
                    "OpenAI.ChatCompletionFunctionCallOption": {
                        "type": "object",
                        "properties": {"name": {"type": "string"}},
                    },
                }
            },
            "paths": {
                "/chat/completions": {
                    "post": {
                        "requestBody": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "type": "object",
                                        "required": ["messages", "model"],
                                        "properties": {
                                            "messages": {"type": "array"},
                                            "model": {"type": "string"},
                                            "temperature": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                                            "max_tokens": {
                                                "anyOf": [{"type": "integer"}, {"type": "null"}],
                                                "deprecated": True,
                                            },
                                            "max_completion_tokens": {
                                                "anyOf": [{"type": "integer"}, {"type": "null"}],
                                            },
                                            "seed": {
                                                "anyOf": [{"type": "integer", "format": "int64"}, {"type": "null"}],
                                                "deprecated": True,
                                            },
                                            "user": {"type": "string", "deprecated": True},
                                            "safety_identifier": {"type": "string"},
                                            "reasoning_effort": {"$ref": "#/components/schemas/OpenAI.ReasoningEffort"},
                                            "function_call": {
                                                "oneOf": [
                                                    {"type": "string", "enum": ["none", "auto"]},
                                                    {"$ref": "#/components/schemas/OpenAI.ChatCompletionFunctionCallOption"},
                                                ],
                                                "deprecated": True,
                                            },
                                        },
                                    }
                                }
                            }
                        }
                    }
                }
            },
        }

        prev_props, _ = _extract_chat_request_properties(prev_spec)
        latest_props, _ = _extract_chat_request_properties(latest_spec)
        self.assertEqual(prev_props["max_tokens"]["type"], "integer")
        self.assertEqual(latest_props["max_tokens"]["type"], "integer")
        self.assertEqual(latest_props["reasoning_effort"]["type"], "string")
        self.assertEqual(latest_props["reasoning_effort"]["enum"], ["none", "low", "medium", "high"])

        def fake_get(url, timeout=15):
            resp = Mock()
            resp.raise_for_status.return_value = None
            if url == DEFAULT_PREVIOUS_SPEC_URL:
                resp.json.return_value = prev_spec
            elif url == DEFAULT_LATEST_SPEC_URL:
                resp.json.return_value = latest_spec
            elif "openrouter.ai" in url:
                resp.json.return_value = {"data": []}
            else:
                raise AssertionError(f"Unexpected URL: {url}")
            return resp

        with patch("monitor.services.requests.get", side_effect=fake_get):
            count = refresh_api_parameter_changes()

        self.assertGreater(count, 0)
        by_param = {c.parameter_name: c for c in ApiParameterChange.objects.all()}
        self.assertEqual(by_param["data_sources"].change_type, "removed")
        self.assertEqual(by_param["max_tokens"].change_type, "deprecated")
        self.assertEqual(by_param["max_tokens"].severity, "Warning")
        self.assertEqual(by_param["seed"].change_type, "deprecated")
        self.assertEqual(by_param["user"].change_type, "deprecated")
        self.assertEqual(by_param["reasoning_effort"].change_type, "added")
        self.assertNotIn("temperature", by_param)
        self.assertNotIn("function_call", by_param)
        self.assertEqual(by_param["max_tokens"].previous_version, "2024-10-21")
        self.assertEqual(by_param["max_tokens"].latest_version, "v1")
        self.assertEqual(
            by_param["max_tokens"].previous_snippet,
            {"model": "", "messages": ["..."], "max_tokens": "..."},
        )
        self.assertEqual(
            by_param["max_tokens"].latest_snippet,
            {"model": "", "messages": ["..."], "max_completion_tokens": "..."},
        )
        self.assertEqual(
            by_param["user"].latest_snippet,
            {"model": "", "messages": ["..."], "safety_identifier": "..."},
        )
        self.assertEqual(
            by_param["seed"].latest_snippet,
            {"model": "", "messages": ["..."]},
        )

    def test_fallback_specs_preserve_2024_10_21_to_v1_comparison_and_deprecation_detection(self):
        def fake_get(url, timeout=15):
            if "openrouter.ai" in url:
                resp = Mock()
                resp.raise_for_status.return_value = None
                resp.json.return_value = {"data": []}
                return resp
            raise requests.RequestException("network unavailable")

        with patch("monitor.services.requests.get", side_effect=fake_get):
            refresh_api_parameter_changes()

        by_param = {c.parameter_name: c for c in ApiParameterChange.objects.all()}
        self.assertEqual(by_param["data_sources"].change_type, "removed")
        self.assertEqual(by_param["max_tokens"].change_type, "deprecated")
        self.assertEqual(by_param["seed"].change_type, "deprecated")
        self.assertEqual(by_param["user"].change_type, "deprecated")
        self.assertEqual(by_param["max_tokens"].previous_version, "2024-10-21")
        self.assertEqual(by_param["max_tokens"].latest_version, "v1")
        self.assertEqual(
            by_param["max_tokens"].previous_snippet,
            {"model": "", "messages": ["..."], "max_tokens": "..."},
        )
        self.assertEqual(
            by_param["max_tokens"].latest_snippet,
            {"model": "", "messages": ["..."], "max_completion_tokens": "..."},
        )
        self.assertEqual(
            by_param["user"].latest_snippet,
            {"model": "", "messages": ["..."], "safety_identifier": "..."},
        )
        self.assertEqual(
            by_param["seed"].latest_snippet,
            {"model": "", "messages": ["..."]},
        )


class DashboardSummaryTests(TestCase):
    def test_upcoming_retirements_returns_all_models(self):
        today = date.today()
        for index in range(6):
            DeploymentInventory.objects.create(
                project_name=f"Project {index + 1}",
                deployment_id=f"dep-{index + 1}",
                model_name=f"model-{index + 1}",
                retirement_date=today + timedelta(days=index + 10),
            )

        response = APIClient().get("/api/v1/dashboard/summary/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["upcoming_retirements"]), 6)

    def test_dashboard_summary_supports_custom_kpi_and_upcoming_days(self):
        today = date.today()
        for idx, offset in enumerate([-5, 10, 35, 65, 100]):
            DeploymentInventory.objects.create(
                project_name=f"Project {idx}",
                deployment_id=f"dep-window-{idx}",
                model_name=f"model-{offset}",
                retirement_date=today + timedelta(days=offset),
            )

        client = APIClient()

        res_30 = client.get("/api/v1/dashboard/summary/?kpi_days=30&upcoming_days=30")
        self.assertEqual(res_30.status_code, 200)
        self.assertEqual(res_30.data["kpis"]["retiring_window_days"], 30)
        self.assertEqual(res_30.data["kpis"]["retiring_within_days"], 1)
        self.assertEqual(res_30.data["kpis"]["retiring_within_90_days"], 3)
        self.assertEqual(res_30.data["upcoming_window_days"], 30)
        self.assertEqual([r["model"] for r in res_30.data["upcoming_retirements"]], ["model-10"])

        res_65 = client.get("/api/v1/dashboard/summary/?kpi_days=65&upcoming_days=65")
        self.assertEqual(res_65.status_code, 200)
        self.assertEqual(res_65.data["kpis"]["retiring_within_days"], 3)
        self.assertEqual(
            [r["model"] for r in res_65.data["upcoming_retirements"]],
            ["model-10", "model-35", "model-65"],
        )

        res_invalid = client.get("/api/v1/dashboard/summary/?kpi_days=abc&upcoming_days=-3")
        self.assertEqual(res_invalid.status_code, 200)
        self.assertEqual(res_invalid.data["kpis"]["retiring_window_days"], 90)
        self.assertEqual(res_invalid.data["kpis"]["retiring_within_days"], 3)
        self.assertIsNone(res_invalid.data["upcoming_window_days"])
        self.assertEqual(len(res_invalid.data["upcoming_retirements"]), 5)

    def test_dashboard_summary_returns_all_api_parameter_changes(self):
        for idx in range(7):
            ApiParameterChange.objects.create(
                parameter_name=f"param_{idx}",
                change_type="added",
                severity="Info",
                summary=f"Optional parameter param_{idx} added",
                previous_version="2024-10-21",
                latest_version="v1",
            )

        response = APIClient().get("/api/v1/dashboard/summary/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data["api_parameter_changes"]), 7)

    def test_dashboard_deprecated_in_use_computes_status_from_today(self):
        today = date.today()
        # Stored as Retiring, but retirement date already passed -> Unsupported (excluded)
        DeploymentInventory.objects.create(
            project_name="Project Past",
            deployment_id="dep-past-stale",
            model_name="gemini-4-argon",
            lifecycle_status="Retiring",
            retirement_date=today - timedelta(days=1),
            rep_email="owner@example.com",
        )
        # Future retirement date -> Retiring (included)
        DeploymentInventory.objects.create(
            project_name="Project Future",
            deployment_id="dep-future",
            model_name="gpt-4o",
            lifecycle_status="Active",
            retirement_date=today + timedelta(days=20),
            rep_email="owner@example.com",
        )
        # No dates -> Active (excluded)
        DeploymentInventory.objects.create(
            project_name="Project Active",
            deployment_id="dep-active",
            model_name="gpt-4.1",
            lifecycle_status="Active",
            rep_email="owner@example.com",
        )

        response = APIClient().get("/api/v1/dashboard/summary/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["kpis"]["deprecated_in_use"], 1)
        self.assertEqual(response.data["kpis"]["emails_queued"], 1)

    def test_dashboard_total_unsupported_and_unique_model_version_kpis(self):
        today = date.today()
        # Same model+version across 2 projects -> 2 deployments, 1 unique model+version
        DeploymentInventory.objects.create(
            project_name="Project A",
            deployment_id="dep-a-4o",
            model_name="gpt-4o",
            model_version="2024-08-06",
            retirement_date=today + timedelta(days=30),
        )
        DeploymentInventory.objects.create(
            project_name="Project B",
            deployment_id="dep-b-4o",
            model_name="GPT-4o",
            model_version="2024-08-06",
            retirement_date=today + timedelta(days=30),
        )
        # Different version of same model -> counts as another unique model+version
        DeploymentInventory.objects.create(
            project_name="Project C",
            deployment_id="dep-c-4o-v2",
            model_name="gpt-4o",
            model_version="2024-11-20",
            retirement_date=today - timedelta(days=2),
        )
        # Stale stored status with past retirement date -> Unsupported
        DeploymentInventory.objects.create(
            project_name="Project D",
            deployment_id="dep-d-gemini",
            model_name="gemini-4-argon",
            lifecycle_status="Retiring",
            retirement_date=today - timedelta(days=1),
        )

        response = APIClient().get("/api/v1/dashboard/summary/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["kpis"]["total_deployments"], 4)
        self.assertEqual(response.data["kpis"]["unsupported_deployments"], 2)
        self.assertEqual(response.data["kpis"]["unique_model_versions"], 3)
        self.assertEqual(response.data["kpis"]["deprecated_in_use"], 2)
        self.assertEqual(response.data["kpis"]["projects_affected"], 4)

    def test_dashboard_global_filters_and_projects_affected_kpi(self):
        today = date.today()
        # Same model in two projects (AIT + CFC) -> 2 deployments, 2 affected projects
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="ait-gpt-4o",
            model_name="gpt-4o",
            azure_service="Azure",
            retirement_date=today + timedelta(days=20),
            rep_email="ait@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="ait-gpt-4o-mini",
            model_name="gpt-4o-mini",
            azure_service="Azure",
            retirement_date=today + timedelta(days=75),
            rep_email="ait@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="CFC",
            deployment_id="cfc-gpt-4o",
            model_name="gpt-4o",
            azure_service="Azure",
            retirement_date=today + timedelta(days=120),
            rep_email="cfc@example.com",
        )
        # Other provider, past retirement (Unsupported)
        DeploymentInventory.objects.create(
            project_name="Lab",
            deployment_id="lab-claude",
            model_name="claude-opus-4-5",
            azure_service="anthropic",
            retirement_date=today - timedelta(days=2),
            rep_email="lab@example.com",
        )
        # Retired today -> counts in already_retired (<= today) and Unsupported (< today? No: today == today -> Retiring)
        DeploymentInventory.objects.create(
            project_name="Ops",
            deployment_id="ops-gemini",
            model_name="gemini-4-argon",
            azure_service="google",
            retirement_date=today,
        )
        # Active project (no dates) -> excluded from projects_affected, included in total_deployments
        DeploymentInventory.objects.create(
            project_name="Sandbox",
            deployment_id="sb-active",
            model_name="gpt-4.1",
            azure_service="openai",
        )

        client = APIClient()

        # 1. Default organization-wide view
        default_res = client.get("/api/v1/dashboard/summary/")
        self.assertEqual(default_res.status_code, 200)
        self.assertEqual(default_res.data["kpis"]["total_deployments"], 6)
        self.assertEqual(default_res.data["kpis"]["projects_affected"], 4)
        self.assertEqual(
            default_res.data["filter_options"]["projects"],
            ["AIT", "CFC", "Lab", "Ops", "Sandbox"],
        )
        self.assertEqual(
            default_res.data["filter_options"]["providers"],
            ["anthropic", "Azure", "google", "openai"],
        )

        # 2. Project filter
        ait_res = client.get("/api/v1/dashboard/summary/?project=AIT")
        self.assertEqual(ait_res.status_code, 200)
        self.assertEqual(ait_res.data["kpis"]["total_deployments"], 2)
        self.assertEqual(ait_res.data["kpis"]["projects_affected"], 1)
        self.assertEqual(len(ait_res.data["upcoming_retirements"]), 2)

        # 3. Provider filter
        anth_res = client.get("/api/v1/dashboard/summary/?provider=anthropic")
        self.assertEqual(anth_res.status_code, 200)
        self.assertEqual(anth_res.data["kpis"]["total_deployments"], 1)
        self.assertEqual(anth_res.data["kpis"]["unsupported_deployments"], 1)
        self.assertEqual(anth_res.data["kpis"]["projects_affected"], 1)

        self.assertEqual(
            default_res.data["filter_options"]["lifecycle_statuses"],
            ["Retiring", "Unsupported"],
        )

        # 4. Lifecycle status filter
        unsup_res = client.get("/api/v1/dashboard/summary/?lifecycle_status=Unsupported")
        self.assertEqual(unsup_res.status_code, 200)
        self.assertEqual(unsup_res.data["kpis"]["total_deployments"], 1)
        self.assertEqual([r["model"] for r in unsup_res.data["upcoming_retirements"]], ["claude-opus-4-5"])

        dep_res = client.get("/api/v1/dashboard/summary/?lifecycle_status=Deprecated")
        self.assertEqual(dep_res.status_code, 400)

        # 5. Retirement windows (already_retired, next_30, next_60, next_90, more_than_90)
        self.assertEqual(
            [r["model"] for r in client.get("/api/v1/dashboard/summary/?retirement_window=already_retired").data["upcoming_retirements"]],
            ["claude-opus-4-5", "gemini-4-argon"],
        )
        self.assertEqual(
            [r["model"] for r in client.get("/api/v1/dashboard/summary/?retirement_window=next_30").data["upcoming_retirements"]],
            ["gemini-4-argon", "gpt-4o"],
        )
        self.assertEqual(
            [r["model"] for r in client.get("/api/v1/dashboard/summary/?retirement_window=next_60").data["upcoming_retirements"]],
            ["gemini-4-argon", "gpt-4o"],
        )
        self.assertEqual(
            [r["model"] for r in client.get("/api/v1/dashboard/summary/?retirement_window=next_90").data["upcoming_retirements"]],
            ["gemini-4-argon", "gpt-4o", "gpt-4o-mini"],
        )
        self.assertEqual(
            [r["model"] for r in client.get("/api/v1/dashboard/summary/?retirement_window=more_than_90").data["upcoming_retirements"]],
            ["gpt-4o"],
        )

        # 6. Combined AND logic (Project=AIT & Provider=Azure & Lifecycle=Retiring & Window=next_90)
        combo_res = client.get(
            "/api/v1/dashboard/summary/?project=AIT&provider=Azure&lifecycle_status=Retiring&retirement_window=next_90"
        )
        self.assertEqual(combo_res.status_code, 200)
        self.assertEqual(combo_res.data["kpis"]["total_deployments"], 2)
        self.assertEqual(combo_res.data["kpis"]["projects_affected"], 1)

        # Active project filtered by next_30 excludes missing retirement_date -> empty state, filter_options preserved
        empty_res = client.get("/api/v1/dashboard/summary/?project=Sandbox&retirement_window=next_30")
        self.assertEqual(empty_res.status_code, 200)
        self.assertEqual(empty_res.data["kpis"]["total_deployments"], 0)
        self.assertEqual(empty_res.data["kpis"]["projects_affected"], 0)
        self.assertEqual(empty_res.data["upcoming_retirements"], [])
        self.assertEqual(empty_res.data["filter_options"]["projects"], ["AIT", "CFC", "Lab", "Ops", "Sandbox"])

        # 7. Validation errors on invalid filter enum values
        self.assertEqual(
            client.get("/api/v1/dashboard/summary/?lifecycle_status=Bogus").status_code,
            400,
        )
        self.assertEqual(
            client.get("/api/v1/dashboard/summary/?retirement_window=next_15").status_code,
            400,
        )

    def test_dashboard_automatic_emails_sent_excludes_manual_emails(self):
        today = date.today()
        dep_auto_sent = DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="dep-auto-sent",
            model_name="gpt-4o",
            retirement_date=today + timedelta(days=15),
            rep_email="ait@example.com",
        )
        dep_manual_only = DeploymentInventory.objects.create(
            project_name="CFC",
            deployment_id="dep-manual-only",
            model_name="gpt-4o-mini",
            retirement_date=today + timedelta(days=30),
            rep_email="cfc@example.com",
        )
        dep_failed_auto = DeploymentInventory.objects.create(
            project_name="Lab",
            deployment_id="dep-failed-auto",
            model_name="gpt-4.1",
            retirement_date=today + timedelta(days=45),
            rep_email="lab@example.com",
        )

        # Automatic reminder sent for AIT only
        RetirementReminder.objects.create(
            deployment=dep_auto_sent,
            retirement_date=dep_auto_sent.retirement_date,
            recipient_email="ait@example.com",
            status=RetirementReminder.Status.SENT,
        )
        # Failed automatic attempt for Lab should not count as sent
        RetirementReminder.objects.create(
            deployment=dep_failed_auto,
            retirement_date=dep_failed_auto.retirement_date,
            recipient_email="lab@example.com",
            status=RetirementReminder.Status.FAILED,
        )
        # Manual email logged in NotificationLog for CFC should NOT count as automatic sent
        NotificationLog.objects.create(
            project_name="CFC",
            recipient_name="CFC Rep",
            recipient_email="cfc@example.com",
            subject="Manual update",
            body="Manual notification",
            delivery_mode="Graph",
            status="Sent",
        )

        client = APIClient()
        res = client.get("/api/v1/dashboard/summary/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["kpis"]["automatic_emails_sent"], 1)
        by_dep = {row["deployment_id"]: row for row in res.data["upcoming_retirements"]}
        self.assertTrue(by_dep["dep-auto-sent"]["email_sent"])
        self.assertFalse(by_dep["dep-manual-only"]["email_sent"])
        self.assertFalse(by_dep["dep-failed-auto"]["email_sent"])

        # Filtered to CFC -> automatic_emails_sent is 0
        cfc_res = client.get("/api/v1/dashboard/summary/?project=CFC")
        self.assertEqual(cfc_res.status_code, 200)
        self.assertEqual(cfc_res.data["kpis"]["automatic_emails_sent"], 0)

    def test_project_names_start_with_capital_letter_across_endpoints(self):
        today = date.today()
        DeploymentInventory.objects.create(
            project_name="project1",
            deployment_id="dep-p1",
            model_name="gpt-4o",
            retirement_date=today + timedelta(days=20),
            rep_email="owner@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="dep-ait",
            model_name="gpt-4o",
            retirement_date=today + timedelta(days=20),
        )

        client = APIClient()
        dash = client.get("/api/v1/dashboard/summary/").data
        self.assertEqual(dash["filter_options"]["projects"], ["AIT", "Project1"])
        self.assertEqual(
            {row["project"] for row in dash["upcoming_retirements"]},
            {"AIT", "Project1"},
        )

        inv = client.get("/api/v1/inventory/").data
        self.assertEqual({row["project"] for row in inv["deployments"]}, {"AIT", "Project1"})

        life = client.get("/api/v1/lifecycle/").data
        self.assertEqual(life["models"][0]["projects"], ["AIT", "Project1"])

        notif = client.get("/api/v1/notifications/log/").data
        self.assertEqual({row["project"] for row in notif["next_digest"]}, {"AIT", "Project1"})

    def test_dashboard_deduplicates_provider_case_variants(self):
        DeploymentInventory.objects.create(
            project_name="AIT",
            deployment_id="dep-azure-upper",
            model_name="gpt-4o",
            azure_service="Azure",
        )
        DeploymentInventory.objects.create(
            project_name="CFC",
            deployment_id="dep-azure-lower",
            model_name="gpt-4o-mini",
            azure_service="azure",
        )

        client = APIClient()
        dash = client.get("/api/v1/dashboard/summary/").data
        self.assertEqual(dash["filter_options"]["providers"], ["Azure"])

        filtered = client.get("/api/v1/dashboard/summary/?provider=Azure").data
        self.assertEqual(filtered["kpis"]["total_deployments"], 2)


class LifecycleStatusTests(TestCase):
    def test_lifecycle_includes_unique_projects_for_each_model_group(self):
        for project, deployment_id in [
            ("Project Beta", "dep-beta-1"),
            ("Project Alpha", "dep-alpha-1"),
            ("Project Alpha", "dep-alpha-2"),
        ]:
            DeploymentInventory.objects.create(
                project_name=project,
                deployment_id=deployment_id,
                model_name="model-shared",
            )

        response = APIClient().get("/api/v1/lifecycle/")

        self.assertEqual(response.status_code, 200)
        model = response.data["models"][0]
        self.assertEqual(model["deployments"], 3)
        self.assertEqual(model["projects"], ["Project Alpha", "Project Beta"])

    def test_lifecycle_only_uses_retiring_and_unsupported_filters(self):
        today = date.today()
        DeploymentInventory.objects.create(
            project_name="Far retirement",
            deployment_id="dep-far",
            model_name="model-far",
            deprecated_date=today - timedelta(days=120),
            retirement_date=today + timedelta(days=180),
        )
        DeploymentInventory.objects.create(
            project_name="Past retirement",
            deployment_id="dep-past",
            model_name="model-past",
            deprecated_date=today - timedelta(days=180),
            retirement_date=today - timedelta(days=30),
        )

        client = APIClient()
        retiring = client.get("/api/v1/lifecycle/?status=Retiring")
        unsupported = client.get("/api/v1/lifecycle/?status=Unsupported")
        deprecated = client.get("/api/v1/lifecycle/?status=Deprecated")

        self.assertEqual([row["model"] for row in retiring.data["models"]], ["model-far"])
        self.assertEqual([row["model"] for row in unsupported.data["models"]], ["model-past"])
        self.assertEqual(deprecated.data["models"], [])

    def test_lifecycle_delete_removes_grouped_deployments(self):
        d1 = DeploymentInventory.objects.create(
            project_name="Project Alpha",
            deployment_id="dep-del-1",
            model_name="model-remove",
        )
        d2 = DeploymentInventory.objects.create(
            project_name="Project Beta",
            deployment_id="dep-del-2",
            model_name="model-remove",
        )
        keep = DeploymentInventory.objects.create(
            project_name="Project Gamma",
            deployment_id="dep-keep-1",
            model_name="model-keep",
        )

        client = APIClient()
        list_res = client.get("/api/v1/lifecycle/")
        self.assertEqual(list_res.status_code, 200)
        by_model = {row["model"]: row for row in list_res.data["models"]}
        self.assertEqual(sorted(by_model["model-remove"]["deployment_ids"]), sorted([d1.id, d2.id]))

        bad_res = client.post("/api/v1/lifecycle/delete/", {"deployment_ids": []}, format="json")
        self.assertEqual(bad_res.status_code, 400)

        del_res = client.post(
            "/api/v1/lifecycle/delete/",
            {"deployment_ids": by_model["model-remove"]["deployment_ids"]},
            format="json",
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.data["deleted_count"], 2)
        self.assertFalse(DeploymentInventory.objects.filter(id__in=[d1.id, d2.id]).exists())
        self.assertTrue(DeploymentInventory.objects.filter(id=keep.id).exists())


class ParameterGuidanceTests(TestCase):
    @patch("monitor.views.get_dynamic_parameter_guide")
    def test_compatible_models_are_limited_to_inventory(self, get_guide):
        DeploymentInventory.objects.create(
            project_name="Project A",
            deployment_id="dep-1",
            model_name="GPT-4o",
        )
        DeploymentInventory.objects.create(
            project_name="Project B",
            deployment_id="dep-2",
            model_name="gpt-4.1",
        )
        get_guide.return_value = [{
            "name": "temperature",
            "compatible_models": ["gpt-4o", "gpt-4.1", "claude-sonnet"],
        }]

        response = APIClient().get("/api/v1/guidance/parameters/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["parameters"][0]["compatible_models"],
            ["gpt-4o", "gpt-4.1"],
        )


class NotificationTests(TestCase):
    def test_notifications_log_and_send_due_60_day_window(self):
        today = date.today()
        DeploymentInventory.objects.create(
            project_name="Alpha",
            deployment_id="dep-alpha-1",
            model_name="gpt-4o",
            lifecycle_status="Retiring",
            retirement_date=today + timedelta(days=45),
            successor_model="gpt-4.1",
            rep_name="Alice",
            rep_email="alice@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Beta",
            deployment_id="dep-beta-1",
            model_name="gpt-4o-mini",
            lifecycle_status="Deprecated",
            retirement_date=today + timedelta(days=75),
            successor_model="gpt-4.1-mini",
            rep_name="Bob",
            rep_email="bob@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Gamma",
            deployment_id="dep-gamma-1",
            model_name="gpt-4o",
            lifecycle_status="Retiring",
            retirement_date=today + timedelta(days=30),
            rep_name="Carol",
            rep_email="",
        )

        client = APIClient()
        log_resp = client.get("/api/v1/notifications/log/")
        self.assertEqual(log_resp.status_code, 200)
        by_proj = {row["project"]: row for row in log_resp.data["next_digest"]}
        self.assertEqual(set(by_proj), {"Alpha", "Gamma"})
        self.assertEqual(by_proj["Alpha"]["items"], 1)
        self.assertEqual(by_proj["Gamma"]["status"], "Email missing")

        preview_resp = client.post("/api/v1/notifications/preview/", {"project": "Alpha"}, format="json")
        self.assertEqual(preview_resp.status_code, 200)
        self.assertEqual(preview_resp.data["to_email"], "alice@example.com")
        self.assertEqual(preview_resp.data["items_count"], 1)

        with patch("monitor.views.send_email_notification", return_value=("Graph", "Sent")) as mock_send:
            due_resp = client.post("/api/v1/notifications/send-due/", {}, format="json")

        self.assertEqual(due_resp.status_code, 200)
        self.assertEqual(due_resp.data["sent_count"], 1)
        self.assertEqual(due_resp.data["skipped_count"], 2)
        self.assertEqual(due_resp.data["failed_count"], 0)
        mock_send.assert_called_once()
        self.assertEqual(mock_send.call_args[0][0], "alice@example.com")

    def test_manual_notification_mail_has_models_heading_without_parameter_changes(self):
        today = date.today()
        retirement_date = today + timedelta(days=20)
        DeploymentInventory.objects.create(
            project_name="Delta",
            deployment_id="dep-delta-1",
            model_name="gpt-4o",
            model_version="2024-08-06",
            lifecycle_status="Retiring",
            retirement_date=retirement_date,
            successor_model="gpt-5.1",
            rep_name="Dana",
            rep_email="dana@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Delta",
            deployment_id="dep-delta-2",
            model_name="gpt-4o-mini",
            lifecycle_status="Active",
            rep_name="Dana",
            rep_email="dana@example.com",
        )
        ApiParameterChange.objects.create(
            parameter_name="data_sources",
            change_type="removed",
            severity="Breaking",
            summary="data_sources removed from Chat Completions",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-4o"],
        )
        ApiParameterChange.objects.create(
            parameter_name="max_tokens",
            change_type="deprecated",
            severity="Warning",
            summary="max_tokens marked deprecated",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-4o", "gpt-4o-mini"],
        )

        client = APIClient()
        preview_resp = client.post("/api/v1/notifications/preview/", {"project": "Delta"}, format="json")
        self.assertEqual(preview_resp.status_code, 200)
        self.assertEqual(preview_resp.data["items_count"], 1)

        body = preview_resp.data["body"]
        html_body = preview_resp.data["html_body"]
        self.assertIn("Models Going to Deprecate", body)
        self.assertIn("<strong>Models Going to Deprecate</strong>", html_body)
        self.assertNotIn("Changes in Parameters", body)
        self.assertNotIn("Changes in Parameters", html_body)
        self.assertNotIn("max_tokens", body)
        self.assertNotIn("data_sources", body)

        self.assertIn(
            f"gpt-4o (v2024-08-06) [Deployment: dep-delta-1] — Countdown: 20 days remaining (retires {retirement_date.isoformat()}) | Successor: gpt-5.1",
            body,
        )

        with patch("monitor.views.send_email_notification", return_value=("Graph", "Sent")) as mock_send:
            due_resp = client.post("/api/v1/notifications/send-due/", {}, format="json")
        self.assertEqual(due_resp.status_code, 200)
        self.assertEqual(due_resp.data["sent_count"], 1)
        self.assertEqual(mock_send.call_args[0][2], body)
        self.assertEqual(mock_send.call_args[1]["html_body"], html_body)

        with patch("monitor.views.send_email_notification", return_value=("Graph", "Sent")) as mock_manual_send:
            manual_resp = client.post(
                "/api/v1/notifications/send/",
                {
                    "project": "Delta",
                    "to_name": "Dana",
                    "to_email": "dana@example.com",
                    "subject": preview_resp.data["subject"],
                    "body": body,
                    "html_body": html_body,
                },
                format="json",
            )
        self.assertEqual(manual_resp.status_code, 200)
        self.assertEqual(mock_manual_send.call_args[1]["html_body"], html_body)


class AutomaticRetirementReminderTests(TestCase):
    @patch(
        "monitor.management.commands.send_retirement_reminders.send_email_notification",
        return_value=("Graph", "Sent"),
    )
    def test_sends_once_for_each_unnotified_deployment_within_60_days(self, mock_send):
        today = date.today()
        due_60 = DeploymentInventory.objects.create(
            project_name="Due Project",
            deployment_id="due-60-deployment",
            model_name="gpt-5-mini",
            retirement_date=today + timedelta(days=60),
            rep_name="Alex",
            rep_email="alex@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Due Project",
            deployment_id="due-57-deployment",
            model_name="gpt-4o",
            retirement_date=today + timedelta(days=57),
            rep_email="owner@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Not Due Project",
            deployment_id="not-due-deployment",
            model_name="gpt-4.1",
            retirement_date=today + timedelta(days=61),
            rep_email="owner@example.com",
        )
        already_notified = DeploymentInventory.objects.create(
            project_name="Already Notified Project",
            deployment_id="already-notified-deployment",
            model_name="gpt-4o-mini",
            retirement_date=today + timedelta(days=58),
            rep_email="already@example.com",
        )
        RetirementReminder.objects.create(
            deployment=already_notified,
            retirement_date=already_notified.retirement_date,
            recipient_email=already_notified.rep_email,
            status=RetirementReminder.Status.SENT,
        )

        call_command("send_retirement_reminders")
        call_command("send_retirement_reminders")

        self.assertEqual(mock_send.call_count, 2)
        self.assertEqual(
            {call.args[0] for call in mock_send.call_args_list},
            {"alex@example.com", "owner@example.com"},
        )
        self.assertTrue(any("57 days remaining" in call.args[2] for call in mock_send.call_args_list))
        reminder = RetirementReminder.objects.get(deployment=due_60)
        self.assertEqual(reminder.status, RetirementReminder.Status.SENT)
        self.assertEqual(RetirementReminder.objects.count(), 3)

    @patch(
        "monitor.management.commands.send_retirement_reminders.send_email_notification",
        return_value=("Graph", "Sent"),
    )
    def test_automatic_email_uses_manual_models_heading_format_without_parameter_changes(self, mock_send):
        today = date.today()
        retirement_date = today + timedelta(days=31)
        DeploymentInventory.objects.create(
            project_name="Project Alpha",
            deployment_id="ait-gpt-4o-default",
            model_name="gpt-4o",
            retirement_date=retirement_date,
            successor_model="gpt-5.1",
            rep_email="owner@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Project Alpha",
            deployment_id="ait-gpt-4o-mini-default",
            model_name="gpt-4o-mini",
            rep_email="owner@example.com",
        )
        DeploymentInventory.objects.create(
            project_name="Project Beta",
            deployment_id="other-project-deployment",
            model_name="gpt-4.1",
            rep_email="other@example.com",
        )
        ApiParameterChange.objects.create(
            parameter_name="max_tokens",
            change_type="deprecated",
            severity="Warning",
            summary="max_tokens marked deprecated",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-4o"],
        )
        ApiParameterChange.objects.create(
            parameter_name="data_sources",
            change_type="removed",
            severity="Breaking",
            summary="data_sources removed from Chat Completions",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-4o-mini"],
        )
        ApiParameterChange.objects.create(
            parameter_name="reasoning_effort",
            change_type="added",
            severity="Warning",
            summary="Other project change should not appear",
            previous_version="2024-06-01",
            latest_version="2024-10-21",
            affected_models=["gpt-4.1"],
        )

        call_command("send_retirement_reminders")

        subject = mock_send.call_args.args[1]
        body = mock_send.call_args.args[2]
        html_body = mock_send.call_args.kwargs["html_body"]
        self.assertEqual(subject, "Action needed: 1 item(s) in Project Alpha affected")
        self.assertIn("Models Going to Deprecate", body)
        self.assertIn("<strong>Models Going to Deprecate</strong>", html_body)
        self.assertIn(
            f"• gpt-4o [Deployment: ait-gpt-4o-default] — Countdown: 31 days remaining (retires {retirement_date.isoformat()}) | Successor: gpt-5.1",
            body,
        )
        self.assertNotIn("Project lifecycle details", body)
        self.assertNotIn("max_tokens", body)
        self.assertNotIn("data_sources", body)
        self.assertNotIn("Other project change", body)
