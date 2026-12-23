import re

import wallycore as wally

from registry_api.errors import ErrorCode, RegistryError

ASSET_ID_RE = re.compile(r"^[0-9a-f]{64}$")
PUBKEY_RE = re.compile(r"^(02|03)[0-9a-f]{64}$")
TICKER_RE = re.compile(r"^[A-Za-z0-9.\-]{3,24}$")
LEGACY_TICKER_RE = re.compile(r"^[A-Za-z0-9.\-]{3,24}$")
ASCII_NAME_RE = re.compile(r"^[\x00-\x7f]{1,255}$")
DOMAIN_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?$")
DOMAIN_PATTERN = (
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"[a-z](?:[a-z0-9-]{0,61}[a-z0-9])?\.?$"
)
CASE_INSENSITIVE_DOMAIN_PATTERN = (
    r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+"
    r"[A-Za-z](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.?$"
)

ASSET_TYPES = {"AMP_asset", "stablecoin", "security_token", "other"}
DOMAIN_VERIFICATION_METHODS = {"http", "dns"}
INITIAL_ISSUER_PUBKEY_SOURCES = {
    "contract",
    "registry_registration",
    "migrated_legacy_record",
}
ADMIN_PERMISSIONS = {
    "root",
    "annotate_assets",
    "delist_assets",
    "review_icons",
    "manage_icons",
    "manage_admins",
    "migrate_assets",
}


def normalize_asset_id(asset_id: str) -> str:
    normalized = asset_id.lower()
    if not ASSET_ID_RE.fullmatch(normalized):
        raise ValueError("asset_id must be 64 lowercase hex characters")
    return normalized


def normalize_pubkey(pubkey: str) -> str:
    normalized = pubkey.lower()
    if not PUBKEY_RE.fullmatch(normalized):
        raise ValueError("pubkey must be a compressed secp256k1 public key")
    return normalized


def normalize_curve_pubkey(pubkey: str) -> str:
    """Validate a submitted key. Stored keys use normalize_pubkey so old rows stay readable."""
    normalized = normalize_pubkey(pubkey)
    try:
        wally.ec_public_key_verify(bytes.fromhex(normalized))
    except ValueError as exc:
        raise ValueError("pubkey is not a point on the secp256k1 curve") from exc
    return normalized


def validate_ticker(ticker: str, *, legacy: bool = False) -> str:
    regex = LEGACY_TICKER_RE if legacy else TICKER_RE
    if not regex.fullmatch(ticker):
        raise ValueError("ticker contains unsupported characters or length")
    return ticker


def validate_name(name: str) -> str:
    reject_nul_characters(name, "name")
    if not ASCII_NAME_RE.fullmatch(name):
        raise ValueError("name must be 1-255 ASCII characters")
    return name


def reject_nul_characters(value: object, field: str) -> None:
    if isinstance(value, str):
        if "\x00" in value:
            raise ValueError(f"{field} must not contain NUL characters")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            reject_nul_characters(key, field)
            reject_nul_characters(item, field)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            reject_nul_characters(item, field)


def validate_precision(precision: int, *, maximum: int = 8) -> int:
    if precision < 0 or precision > maximum:
        raise ValueError(f"precision must be between 0 and {maximum}")
    return precision


def normalize_domain(domain: str) -> str:
    if domain != domain.lower():
        raise ValueError("domain must be lower-case ASCII/Punycode")
    if domain.startswith("."):
        raise ValueError("domain cannot start with a dot")
    if len(domain) > 255:
        raise ValueError("domain must be no longer than 255 characters")

    labels = domain[:-1].split(".") if domain.endswith(".") else domain.split(".")
    if len(labels) <= 1:
        raise ValueError("domain must have at least two labels")
    if len(labels) > 127:
        raise ValueError("domain must not have more than 127 labels")
    if not labels[-1].startswith(tuple("abcdefghijklmnopqrstuvwxyz")):
        raise ValueError("domain tld must start with a letter")

    try:
        domain.encode("ascii")
    except UnicodeEncodeError as exc:
        raise ValueError("domain must be ASCII/Punycode, not Unicode IDNA") from exc

    for label in labels:
        if not DOMAIN_LABEL_RE.fullmatch(label):
            raise ValueError(
                "domain labels must contain only letters, numbers, and interior hyphens"
            )

    return domain


def require_controlled_value(value: str, allowed: set[str], field: str) -> str:
    if value not in allowed:
        raise ValueError(f"unsupported {field}")
    return value


def require_case_insensitive_controlled_value(
    value: str, allowed: set[str], field: str
) -> str:
    normalized = next(
        (
            candidate
            for candidate in allowed
            if candidate.casefold() == value.casefold()
        ),
        None,
    )
    if normalized is None:
        raise ValueError(f"unsupported {field}")
    return normalized


def registry_validation_error(message: str, **details: object) -> RegistryError:
    return RegistryError(ErrorCode.VALIDATION_ERROR, message, details or None)
