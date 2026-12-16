from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from registry_api.schemas import (
    AddAdminAction,
    AssetResponse,
    ContractMetadata,
    ContractMetadataResponse,
    IssuerAction,
    LegacyAssetRequest,
    LegacyContractMetadata,
    MigrateAssetAction,
    RegisterAssetRequest,
    RemoveAdminAction,
)
from registry_api.settings import get_settings

ASSET_ID = "AA909F1B00000000000000000000000000000000000000000000000000000000"
PUBKEY = "0382375B3986FEB6F33D96F86C4BC5E09F53D7B3E4EB5B90EECA6D487B7EB40A65"
OFF_CURVE_PUBKEY = "02" + "0" * 63 + "5"
ACTION_HASH = "a" * 64
ISSUER_ACTION_ADAPTER = TypeAdapter(IssuerAction)


def test_register_asset_request_normalizes_identifiers_and_defaults_domain_verification() -> None:
    request = RegisterAssetRequest.model_validate(
        {
            "asset_id": ASSET_ID,
            "contract": {
                "entity": {"domain": "proof.example.com"},
                "initial_issuer_pubkey": PUBKEY,
                "name": "Example Asset",
                "precision": 8,
                "ticker": "EXAMPLE",
                "version": 2,
            },
        }
    )

    assert request.asset_id == ASSET_ID.lower()
    assert request.contract.initial_issuer_pubkey == PUBKEY.lower()
    assert request.domain_verification_method == "http"


@pytest.mark.parametrize("model", [LegacyContractMetadata, ContractMetadata, ContractMetadataResponse])
@pytest.mark.parametrize("precision", [-1, 0, 8, 9, 18])
def test_contract_precision_uses_legacy_range(model, precision: int) -> None:
    contract = {
        "entity": {"domain": "proof.example.com"},
        "name": "Example Asset",
        "precision": precision,
        "ticker": "EXAMPLE",
        "version": 0 if model is LegacyContractMetadata else 2,
    }
    if model is ContractMetadata:
        contract["initial_issuer_pubkey"] = PUBKEY
    else:
        contract["issuer_pubkey"] = PUBKEY

    if 0 <= precision <= 8:
        assert model.model_validate(contract).precision == precision
    else:
        with pytest.raises(ValidationError) as exc_info:
            model.model_validate(contract)
        assert exc_info.value.errors()[0]["loc"] == ("precision",)


@pytest.mark.parametrize("key_fields", [{}, {"initial_issuer_pubkey": None}])
def test_register_asset_request_requires_non_null_contract_initial_issuer_key(key_fields: dict) -> None:
    with pytest.raises(ValidationError) as exc_info:
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "name": "Example Asset",
                    "precision": 8,
                    "ticker": "EXAMPLE",
                    "version": 2,
                    **key_fields,
                },
            }
        )

    assert exc_info.value.errors()[0]["loc"] == ("contract", "initial_issuer_pubkey")


def test_register_asset_request_rejects_v2_contract_without_ticker() -> None:
    with pytest.raises(ValidationError):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 8,
                    "version": 2,
                },
            }
        )


def test_register_asset_request_accepts_v2_ticker_at_24_character_limit() -> None:
    request = RegisterAssetRequest.model_validate(
        {
            "asset_id": ASSET_ID,
            "contract": {
                "entity": {"domain": "proof.example.com"},
                "initial_issuer_pubkey": PUBKEY,
                "name": "Example Asset",
                "precision": 8,
                "ticker": "A" * 24,
                "version": 2,
            },
        }
    )

    assert request.contract.ticker == "A" * 24


def test_register_asset_request_rejects_v2_ticker_over_24_characters() -> None:
    with pytest.raises(ValidationError):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 8,
                    "ticker": "A" * 25,
                    "version": 2,
                },
            }
        )


@pytest.mark.parametrize("model", [LegacyContractMetadata, ContractMetadata, ContractMetadataResponse])
@pytest.mark.parametrize("length", [0, 1, 2, 3, 24, 25])
def test_contract_ticker_length_matches_legacy(model, length: int) -> None:
    contract = {
        "entity": {"domain": "proof.example.com"},
        "name": "Example Asset",
        "precision": 8,
        "ticker": "A" * length,
        "version": 0 if model is LegacyContractMetadata else 2,
    }
    if model is ContractMetadata:
        contract["initial_issuer_pubkey"] = PUBKEY
    else:
        contract["issuer_pubkey"] = PUBKEY

    if 3 <= length <= 24:
        assert model.model_validate(contract).ticker == "A" * length
    else:
        with pytest.raises(ValidationError) as exc_info:
            model.model_validate(contract)
        assert exc_info.value.errors()[0]["loc"] == ("ticker",)


def test_contract_metadata_response_omits_absent_optional_contract_fields() -> None:
    response = ContractMetadataResponse.model_validate(
        {
            "entity": {"domain": "proof.example.com"},
            "name": "Untickered legacy asset",
            "precision": 0,
            "version": 0,
            "issuer_pubkey": PUBKEY,
        }
    )

    serialized = response.model_dump(mode="json")

    assert "ticker" not in serialized
    assert "initial_issuer_pubkey" not in serialized
    assert serialized["issuer_pubkey"] == PUBKEY.lower()


def test_register_asset_request_rejects_v2_contract_name_with_only_spaces() -> None:
    with pytest.raises(ValidationError, match="name must not be only whitespace"):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "   ",
                    "precision": 8,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
            }
        )


def test_legacy_asset_request_allows_contract_name_with_only_spaces() -> None:
    request = LegacyAssetRequest.model_validate(
        {
            "asset_id": ASSET_ID,
            "contract": {
                "entity": {"domain": "proof.example.com"},
                "issuer_pubkey": PUBKEY,
                "name": "   ",
                "precision": 0,
                "ticker": "LEGACY",
                "version": 0,
            },
        }
    )

    assert request.contract.name == "   "


@pytest.mark.parametrize(
    "null_field",
    [
        {"ticker": None},
        {"collection": None},
        {"custom_null": None},
        {"nested": {"custom_null": None}},
        {"items": ["value", None]},
    ],
)
def test_legacy_asset_request_rejects_null_contract_values(
    null_field: dict,
) -> None:
    contract = {
        "entity": {"domain": "proof.example.com"},
        "issuer_pubkey": PUBKEY,
        "name": "Legacy Asset",
        "version": 0,
        **null_field,
    }

    with pytest.raises(ValidationError):
        LegacyAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": contract,
            }
        )


def test_legacy_asset_request_rejects_oversized_contract() -> None:
    with pytest.raises(ValidationError, match="legacy contract must be no larger than 4096 bytes"):
        LegacyAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "issuer_pubkey": PUBKEY,
                    "name": "Legacy Asset",
                    "precision": 0,
                    "ticker": "LEGACY",
                    "version": 0,
                    "extra_one": "x" * 2046,
                    "extra_two": "y" * 2046,
                },
            }
        )


def test_legacy_asset_request_uses_configured_contract_size(monkeypatch) -> None:
    monkeypatch.setenv("ASSET_REGISTRY_LEGACY_CONTRACT_MAX_BYTES", "128")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValidationError, match="legacy contract must be no larger than 128 bytes"):
            LegacyAssetRequest.model_validate(
                {
                    "asset_id": ASSET_ID,
                    "contract": {
                        "entity": {"domain": "proof.example.com"},
                        "issuer_pubkey": PUBKEY,
                        "name": "Legacy Asset",
                        "precision": 0,
                        "ticker": "LEGACY",
                        "version": 0,
                    },
                }
            )
    finally:
        get_settings.cache_clear()


def test_register_asset_request_rejects_extra_v2_contract_fields() -> None:
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "image_data_uri": "data:image/png;base64,AAAA",
                    "name": "Example Asset",
                    "precision": 8,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
            }
        )


@pytest.mark.parametrize("version", [-1, 0, 1, 3])
def test_register_asset_request_rejects_contract_versions_other_than_two(version: int) -> None:
    with pytest.raises(ValidationError) as exc_info:
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": version,
                },
            }
        )

    assert exc_info.value.errors()[0]["loc"] == ("contract", "version")
    if version == 0:
        assert "use the legacy registration endpoint" in exc_info.value.errors()[0]["msg"]
    else:
        assert exc_info.value.errors()[0]["type"] == "literal_error"


def test_register_asset_request_rejects_v2_key_only_in_registration_body() -> None:
    with pytest.raises(ValidationError) as exc_info:
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
                "initial_issuer_pubkey": PUBKEY,
            }
        )

    assert exc_info.value.errors()[0]["loc"] == ("contract", "initial_issuer_pubkey")


def test_register_asset_request_rejects_bad_domain() -> None:
    with pytest.raises(ValidationError):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "Proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
            }
        )


@pytest.mark.parametrize(
    "mutable",
    [
        {"category_tags": []},
        {"category_tags": ["stablecoin"]},
        {"trading_venues": []},
        {"trading_venues": [{"venue": "sideswap", "url": "https://sideswap.io"}]},
    ],
)
def test_register_asset_request_rejects_retired_mutable_fields(mutable) -> None:
    with pytest.raises(ValidationError) as exc_info:
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
                "mutable": {**mutable, "custom": {"category_tags": ["kept"]}},
            }
        )

    error = exc_info.value.errors()[0]
    assert error["type"] == "extra_forbidden"
    assert error["loc"] == ("mutable", next(iter(mutable)))


def test_register_asset_request_keeps_custom_keys_named_like_retired_fields() -> None:
    custom = {"category_tags": ["bond"], "trading_venues": [{"venue": "x"}]}
    request = RegisterAssetRequest.model_validate(
        {
            "asset_id": ASSET_ID,
            "contract": {
                "entity": {"domain": "proof.example.com"},
                "initial_issuer_pubkey": PUBKEY,
                "name": "Example Asset",
                "precision": 0,
                "ticker": "EXAMPLE",
                "version": 2,
            },
            "mutable": {"custom": custom},
        }
    )

    assert request.mutable.model_dump() == {"custom": custom}


@pytest.mark.parametrize(
    "operation,field,value",
    [
        ("replace_category_tags", "category_tags", ["stablecoin"]),
        (
            "replace_trading_venues",
            "trading_venues",
            [{"venue": "sideswap", "url": "https://sideswap.io"}],
        ),
    ],
)
def test_issuer_action_rejects_retired_operations(operation, field, value) -> None:
    with pytest.raises(ValidationError) as exc_info:
        ISSUER_ACTION_ADAPTER.validate_python(
            {
                "signing_context": "liquid-asset-registry-action-v1",
                "asset_id": ASSET_ID,
                "operation": operation,
                "prev_action_hash": ACTION_HASH,
                "mutable_schema_version": 1,
                "timestamp": datetime.now(UTC),
                "nonce": "nonce-retired",
                field: value,
            }
        )

    assert exc_info.value.errors()[0]["type"] == "union_tag_invalid"


def test_register_asset_request_rejects_nested_custom_key() -> None:
    with pytest.raises(ValidationError):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
                "mutable": {"custom": {"nested/key": "value"}},
            }
        )


def test_register_asset_request_rejects_oversized_custom_metadata() -> None:
    with pytest.raises(ValidationError, match="custom metadata value must be no larger"):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
                "mutable": {"custom": {"image_data_uri": "x" * 2049}},
            }
        )


def test_register_asset_request_rejects_too_many_custom_fields() -> None:
    with pytest.raises(ValidationError, match="more than 32 fields"):
        RegisterAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "initial_issuer_pubkey": PUBKEY,
                    "name": "Example Asset",
                    "precision": 0,
                    "ticker": "EXAMPLE",
                    "version": 2,
                },
                "mutable": {"custom": {f"field_{index}": index for index in range(33)}},
            }
        )


def test_legacy_asset_request_accepts_small_extra_fields() -> None:
    request = LegacyAssetRequest.model_validate(
        {
            "asset_id": ASSET_ID,
            "contract": {
                "entity": {"domain": "proof.example.com"},
                "issuer_pubkey": PUBKEY,
                "name": "Legacy Asset",
                "precision": 0,
                "ticker": "LEGACY",
                "version": 0,
                "small_extra": "ok",
            },
            "request_extra": {"ok": True},
        }
    )

    assert request.model_extra == {"request_extra": {"ok": True}}
    assert request.contract.model_extra == {"small_extra": "ok"}


def test_legacy_asset_request_rejects_oversized_extra_field() -> None:
    with pytest.raises(ValidationError, match="legacy contract extra field must be no larger"):
        LegacyAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "issuer_pubkey": PUBKEY,
                    "name": "Legacy Asset",
                    "precision": 0,
                    "ticker": "LEGACY",
                    "version": 0,
                    "image_data_uri": "x" * 2049,
                },
            }
        )


def test_legacy_asset_request_rejects_too_many_extra_fields() -> None:
    with pytest.raises(ValidationError, match="legacy contract must not contain more than 32 extra fields"):
        LegacyAssetRequest.model_validate(
            {
                "asset_id": ASSET_ID,
                "contract": {
                    "entity": {"domain": "proof.example.com"},
                    "issuer_pubkey": PUBKEY,
                    "name": "Legacy Asset",
                    "precision": 0,
                    "ticker": "LEGACY",
                    "version": 0,
                    **{f"extra_{index}": index for index in range(33)},
                },
            }
        )


def test_asset_response_validates_controlled_fields() -> None:
    response = AssetResponse.model_validate(
        {
            "asset_id": ASSET_ID,
            "contract": {
                "entity": {"domain": "proof.example.com"},
                "initial_issuer_pubkey": PUBKEY,
                "name": "Example Asset",
                "precision": 0,
                "ticker": "EXAMPLE",
                "version": 2,
            },
            "initial_issuer_pubkey": PUBKEY,
            "initial_issuer_pubkey_source": "contract",
            "current_issuer_pubkey": PUBKEY,
            "mutable": {"custom": {"isin": "US0000000000"}},
            "admin": {"asset_type": "stablecoin"},
            "icon": None,
            "status": "active",
            "created_at": datetime.now(UTC),
            "updated_at": datetime.now(UTC),
        }
    )

    assert response.mutable.model_dump() == {"custom": {"isin": "US0000000000"}}


def test_issuer_action_rejects_old_path_based_payload() -> None:
    with pytest.raises(ValidationError):
        ISSUER_ACTION_ADAPTER.validate_python(
            {
                "signing_context": "liquid-asset-registry-action-v1",
                "asset_id": ASSET_ID,
                "operation": "replace",
                "prev_action_hash": ACTION_HASH,
                "path": "/mutable/category_tags",
                "mutable_schema_version": 1,
                "timestamp": datetime.now(UTC),
                "nonce": "nonce-old-path",
                "value": ["stablecoin"],
            }
        )


def test_issuer_action_accepts_explicit_custom_field_payload() -> None:
    action = ISSUER_ACTION_ADAPTER.validate_python(
        {
            "signing_context": "liquid-asset-registry-action-v1",
            "asset_id": ASSET_ID,
            "operation": "set_custom_field",
            "prev_action_hash": ACTION_HASH,
            "mutable_schema_version": 1,
            "timestamp": datetime.now(UTC),
            "nonce": "nonce-set-custom",
            "custom_key": "isin",
            "value": "US0000000000",
        }
    )

    assert action.operation == "set_custom_field"
    assert action.custom_key == "isin"


def test_issuer_action_rejects_nested_custom_key() -> None:
    with pytest.raises(ValidationError):
        ISSUER_ACTION_ADAPTER.validate_python(
            {
                "signing_context": "liquid-asset-registry-action-v1",
                "asset_id": ASSET_ID,
                "operation": "delete_custom_field",
                "prev_action_hash": ACTION_HASH,
                "mutable_schema_version": 1,
                "timestamp": datetime.now(UTC),
                "nonce": "nonce-delete-custom",
                "custom_key": "nested/key",
            }
        )


def test_issuer_action_rejects_oversized_custom_value() -> None:
    with pytest.raises(ValidationError, match="custom metadata value must be no larger"):
        ISSUER_ACTION_ADAPTER.validate_python(
            {
                "signing_context": "liquid-asset-registry-action-v1",
                "asset_id": ASSET_ID,
                "operation": "set_custom_field",
                "prev_action_hash": ACTION_HASH,
                "mutable_schema_version": 1,
                "timestamp": datetime.now(UTC),
                "nonce": "nonce-large-custom",
                "custom_key": "image_data_uri",
                "value": "x" * 2049,
            }
        )


def test_admin_permissions_accept_migrate_assets() -> None:
    action = AddAdminAction.model_validate(
        {
            "signing_context": "liquid-asset-registry-admin-action-v1",
            "actor_pubkey": PUBKEY,
            "operation": "add_admin",
            "timestamp": datetime.now(UTC),
            "nonce": "nonce-admin-permission",
            "admin_pubkey": PUBKEY,
            "friendly_name": "Migration Admin",
            "permissions": ["migrate_assets"],
        }
    )

    assert action.permissions == ["migrate_assets"]


def test_migrate_asset_admin_action_validates_asset_id() -> None:
    action = MigrateAssetAction.model_validate(
        {
            "signing_context": "liquid-asset-registry-admin-action-v1",
            "actor_pubkey": PUBKEY,
            "operation": "migrate_asset",
            "timestamp": datetime.now(UTC),
            "nonce": "nonce-migrate-asset",
            "asset_id": ASSET_ID,
        }
    )

    assert action.asset_id == ASSET_ID.lower()


@pytest.mark.parametrize("model", [LegacyContractMetadata, ContractMetadata, ContractMetadataResponse])
def test_contract_issuer_key_must_be_on_curve_only_in_requests(model) -> None:
    field = "issuer_pubkey" if model is LegacyContractMetadata else "initial_issuer_pubkey"
    contract = {
        "entity": {"domain": "proof.example.com"},
        "name": "Example Asset",
        "precision": 8,
        "ticker": "EXAMPLE",
        "version": 0 if model is LegacyContractMetadata else 2,
        field: OFF_CURVE_PUBKEY,
    }

    if model is ContractMetadataResponse:
        assert model.model_validate(contract).initial_issuer_pubkey == OFF_CURVE_PUBKEY
    else:
        with pytest.raises(ValidationError, match="not a point on the secp256k1 curve"):
            model.model_validate(contract)


def test_invalid_admin_key_cannot_be_added_but_can_be_removed() -> None:
    action = {
        "signing_context": "liquid-asset-registry-admin-action-v1",
        "actor_pubkey": PUBKEY,
        "timestamp": datetime.now(UTC),
        "nonce": "nonce-off-curve-admin",
        "admin_pubkey": OFF_CURVE_PUBKEY,
    }

    with pytest.raises(ValidationError, match="not a point on the secp256k1 curve"):
        AddAdminAction.model_validate({**action, "operation": "add_admin", "friendly_name": "Bad key"})
    removal = RemoveAdminAction.model_validate({**action, "operation": "remove_admin"})
    assert removal.admin_pubkey == OFF_CURVE_PUBKEY
