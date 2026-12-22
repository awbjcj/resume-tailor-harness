"""Write-only secrets + readable model tiers, both backed by .env."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic.alias_generators import to_camel

from resume_tailor_harness.api.deps import (
    get_env_path,
    get_settings_dep,
    refresh_app_settings,
)
from resume_tailor_harness.api.errors import ApiException
from resume_tailor_harness.api.schemas.secrets import (
    SECRET_FIELDS,
    ModelOption,
    ModelsConfigDoc,
    ProviderModelCatalog,
    SecretStatus,
    SecretsUpdate,
)
from resume_tailor_harness.llm_runner import provider_capabilities, supports_native_search
from resume_tailor_harness.model_catalog import (
    MODEL_CATALOG,
    TIERS,
    catalog_entry,
    model_catalog_for,
    model_reasoning_efforts,
    upgrade_model_id,
)
from resume_tailor_harness.provider_registry import PROVIDER_LABELS
from resume_tailor_harness.services.env_config import read_env, write_env_updates
from resume_tailor_harness.services.provider_setup import setup_model_available
from resume_tailor_harness.tenancy.context import current_context
from resume_tailor_harness.tenancy.workspace import effective_settings

router = APIRouter()

_MODEL_ENV = {
    "cheap_model": "CHEAP_MODEL",
    "mid_model": "MID_MODEL",
    "premium_model": "PREMIUM_MODEL",
    "cheap_reasoning_effort": "CHEAP_REASONING_EFFORT",
    "mid_reasoning_effort": "MID_REASONING_EFFORT",
    "premium_reasoning_effort": "PREMIUM_REASONING_EFFORT",
}


def _statuses(env_path) -> list[SecretStatus]:
    env = read_env(env_path)
    out = []
    for field, var in SECRET_FIELDS.items():
        value = env.get(var, "")
        hint = value[-4:] if len(value) >= 8 else None
        out.append(SecretStatus(key=to_camel(field), is_set=bool(value), hint=hint))
    return out


@router.get("/secrets", response_model=list[SecretStatus])
def get_secrets(request: Request):
    return _statuses(get_env_path(request))


@router.put("/secrets", response_model=list[SecretStatus])
def put_secrets(body: SecretsUpdate, request: Request):
    provided = body.model_dump(exclude_unset=True)
    updates = {SECRET_FIELDS[f]: (v or "") for f, v in provided.items()}
    env_path = get_env_path(request)
    fresh = write_env_updates(updates, env_path)
    refresh_app_settings(request.app, fresh)
    return _statuses(env_path)


@router.get("/config/models", response_model=ModelsConfigDoc)
def get_models(request: Request):
    return ModelsConfigDoc.model_validate(get_settings_dep(request), from_attributes=True)


@router.get("/config/models/catalog", response_model=list[ProviderModelCatalog])
def get_model_catalog(request: Request):
    settings = get_settings_dep(request)
    catalogs = []
    for provider in MODEL_CATALOG:
        entries = model_catalog_for(provider, settings)
        models = [
            ModelOption(
                id=entry.id,
                label=entry.label,
                available=setup_model_available(entry.id, settings),
                supports_reasoning=provider_capabilities(entry.id).supports_reasoning,
                supports_native_search=supports_native_search(entry.id),
                reasoning_efforts=list(entry.reasoning_efforts),
                tiers=list(entry.tiers),
            )
            for entry in entries
        ]
        catalogs.append(
            ProviderModelCatalog(
                provider=provider,
                label=PROVIDER_LABELS[provider],
                has_key=any(model.available for model in models),
                models=models,
            )
        )
    return catalogs


@router.put("/config/models", response_model=ModelsConfigDoc)
def put_models(body: ModelsConfigDoc, request: Request):
    # Fields omitted from the request body still arrive with their class
    # default (Pydantic fills them in), so only fields the client actually
    # sent are written — otherwise an omitted field would silently overwrite
    # a previously-configured value with the schema default.
    provided = body.model_dump(exclude_unset=True)
    settings = get_settings_dep(request)
    context = current_context()
    endpoint = context.local_provider_endpoint if context else None
    for tier in TIERS:
        field = f"{tier}_model"
        if field in provided and (endpoint is None or provided[field] != endpoint.model_id):
            provided[field] = upgrade_model_id(provided[field], settings, tier)
    current = get_models(request)
    candidate = current.model_copy(update=provided)
    for tier in TIERS:
        model_id = getattr(candidate, f"{tier}_model")
        entry = catalog_entry(model_id)
        effort = getattr(candidate, f"{tier}_reasoning_effort")
        if entry is not None:
            allowed_efforts = entry.reasoning_efforts
        elif endpoint is not None and model_id == endpoint.model_id:
            # A saved custom endpoint can use a model no longer in the picker.
            allowed_efforts = model_reasoning_efforts(model_id)
        else:
            allowed_efforts = ()
        if effort is not None and effort not in allowed_efforts:
            raise ApiException(
                422,
                "UNSUPPORTED_MODEL_SETTING",
                f"{model_id} does not support reasoning effort {effort!r}",
            )
    updates = {_MODEL_ENV[f]: (v or "") for f, v in provided.items()}
    fresh = write_env_updates(updates, get_env_path(request))
    refresh_app_settings(request.app, fresh)
    if context is None:
        return get_models(request)
    if request.app.state.app_mode == "local":
        settings = request.app.state.default_context.settings
    else:
        settings = effective_settings(request.app.state.settings, context.paths).settings
    return ModelsConfigDoc.model_validate(settings, from_attributes=True)
