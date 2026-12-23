# Liquid Asset Registry Architecture

This repository implements a FastAPI and PostgreSQL service for registering and governing Liquid network asset metadata. It preserves the established v1 HTTP surface while introducing a v2 action-oriented registry model.

## Goals

- Preserve compatibility for existing registry consumers during migration.
- Keep immutable contract metadata separate from issuer-controlled mutable metadata.
- Make every accepted state change auditable as an append-only action.
- Support issuer key rotation without changing an asset's blockchain identity.
- Replace shared admin credentials with signed, permission-checked governance actions.
- Keep the API contract useful for SDK generation and automated conformance testing.

The service is a registry and governance system. It does not change Liquid issuance transactions, provide an independent domain-proof witness, or make registry annotations part of the on-chain asset contract.

## API and Versioning Model

Legacy operations remain at the root paths for v1-compatible registration, listing, lookup, and deregistration. New operations live under `/v2` and use normalized response models, pagination, signed actions, and audit endpoints.

`contract.version` identifies the immutable contract metadata format. `mutable_schema_version` identifies the mutable action format. These versions evolve independently.

New registrations through `POST /v2/assets` must set `contract.version` to the JSON integer `2`. The field is required; version `1` and versions greater than `2` are not supported. Legacy registration through `POST /` requires version `0`. Migrating a legacy asset changes its registry representation without rewriting its immutable contract, so v2 lookup and listing responses may still contain `contract.version: 0`.

FastAPI and Pydantic are the source of truth for the OpenAPI contract. The tracked `openapi.yaml` is generated from the application for SDKs, reviews, and releases; it must not be edited manually.

## Asset Identity and Metadata

The blockchain `asset_id` is the stable external identity. Database rows use UUID primary keys so application identity is independent of blockchain identifiers and historical records.

Contract metadata is immutable after registration. For version `2` contracts, `initial_issuer_pubkey` is required inside the contract and therefore included in its contract hash. `current_issuer_pubkey` is registry state initialized from that key and changed only through an accepted rotation action.

Issuer-controlled mutable metadata is normalized into custom attributes. Issuer category tags and trading venues were retired in revision `0018_retire_issuer_metadata`; see `schema.md`. Admin annotations—such as featured, malicious, delisted, and asset type—are stored separately and cannot rewrite issuer metadata.

## Signed Actions and Canonical JSON

Issuer and admin mutations submit an action object as the HTTP request body. The signature covers the canonical JSON bytes of that object; it does not cover URL or header data.

Canonical JSON uses recursively sorted object keys, no insignificant whitespace, deterministic scalar encoding, UTF-8, and no non-finite numbers. Signed endpoints reject non-canonical bodies so stored payload bytes, verified bytes, and audit representations do not diverge.

Issuer actions use the `Asset-Registry-Signature` header and the asset's current issuer key. Admin actions use `Asset-Registry-Admin-Signature`, declare `actor_pubkey` in the signed body, and require that key to be an active admin with the necessary permission.

Icon uploads use an envelope containing a signed `action` and an unsigned Base64 `icon`. The action commits to the decoded PNG bytes through `icon_hash`; the server canonicalizes and verifies only the nested action, then independently decodes, validates, and hashes the image. For signed uploads, the server authenticates the action before opening the PNG, checks dimensions and alpha before loading pixels, and caps cumulative decompressed PNG text at 1 MiB per image. Issuer uploads create pending proposals. Admins with `manage_icons` can use the same hash-committed transport to publish an icon immediately. Pending-review searches use a separate signed admin-query context and do not create audit events. Issuer proposal searches use their own signed query context and return only proposals submitted by that signing key.

## Replay Protection and Issuer Action Chain

Signed actions carry a timestamp and nonce. Nonces are scoped to the relevant asset or admin identity. Repeating the same nonce with the exact same accepted action is an idempotent retry; reusing it for different content is a conflict. While the asset is active, this also covers an issuer action accepted under earlier validation rules: a byte-for-byte repeat with the original signature is answered as a retry even if the action would no longer pass validation.

Issuer actions also include `prev_action_hash`. It must match the latest accepted issuer-chain action hash for the asset, allowing clients to detect omitted or reordered issuer mutations. Admin actions do not participate in the issuer hash chain.

The chain starts at the `register` action, or at `migrate_contract_metadata` for a migrated legacy asset. These actions carry a `registration_id` that is unique per registration, so action hashes do not repeat when the same asset is registered again with identical data, and a signature bound to `prev_action_hash` cannot be reused in a later registration. Chains started before `registration_id` was introduced keep their original root hash, which is determined by the root action's data alone.

Issuer key rotation needs two signatures. The current key signs the action as usual and is verified first. The new key signs a separate message with its own signing context, bound to the asset, the new key, and `prev_action_hash`, and the action carries that signature in `new_issuer_pubkey_signature`. This rejects mistyped keys and keys nobody holds. The message has no timestamp, so an offline key or another party can sign it ahead of time.

Submitted keys are also checked to be on the curve at registration, rotation, and admin creation. Responses check only the key format, so assets stored earlier with an invalid key stay readable.

Issuer actions, issuer icon proposals, and legacy deletions verify the signature before requesting an asset row lock. Writers recheck the issuer key and registration state after acquiring the lock. V2 writers also check the nonce and chain predecessor under the lock. Revision `0019_issuer_predecessor` adds a unique index so concurrent writes cannot create two successors to the same predecessor. On databases with historical forks, the index excludes specific pre-existing audit rows. Preserve those exclusions when reviewing autogenerated migrations.

Freshness checks limit timestamp drift and prevent a signer from submitting an action older than its latest accepted action. No-op actions are rejected before they consume a nonce or audit sequence.

## Admin Governance

Admin keys and permissions are managed through signed lifecycle actions. Permissions cover admin management, annotations, delisting, icon review, and legacy migration; `root` implies all permissions.

If no admins exist, a configured genesis public key can bootstrap the first root administrator. After bootstrap, all lifecycle and asset-scoped changes follow the normal signed-action and audit paths.

Asset-scoped admin writes hold a PostgreSQL `SHARE` lock on `admin_keys` from authorization through commit, including PNG validation for direct icon uploads. Lifecycle changes take `SHARE ROW EXCLUSIVE` so revocation and removal serialize with in-flight writes. A waiting lifecycle change can queue later admin writes behind it until the transaction completes or the configured lock timeout expires.

Icon proposal review status (`pending`, `rejected`, or `approved`) is independent from registration obsolescence. `assets.active_icon_proposal_uuid` explicitly selects the published icon; replacement moves that pointer while preserving earlier approved bytes. A direct admin upload creates an approved `admin_upload` proposal, approves an identical pending issuer proposal in place, or reuses identical historical approved bytes. Deregistration clears the pointer and timestamps all associated proposals as obsolete without changing their review status. Approval, rejection, and direct assignment are asset-scoped admin audit actions, while issuer proposals participate in the issuer action hash chain.

## Audit Model

Accepted state changes are append-only. Asset and admin lifecycle actions share a global PostgreSQL audit sequence so the global audit endpoint can produce one deterministic order.

Audit entries keep registry-observed metadata—such as `audit_id`, server receive time, actor identity, and verified key—outside the signed action. Public audit entries include the original action and its signature, except that legacy deletion signatures are redacted. Asset audit projects asset-scoped actions; global audit merges asset and admin lifecycle actions.

## Chain and Domain Verification

Registration can verify the issuance commitment through an Esplora-compatible Liquid API. It can also verify issuer domain control through HTTP or DNS proofs. V2 supports a pubkey-bound domain proof whose key must match the resolved initial issuer key.

Successful chain verification returns the original issuance input and its spent outpoint. Both registration flows persist these references as paired transaction-ID/index columns on `assets`; trusted legacy imports persist their saved references without network calls. The legacy registry listing is the trust anchor for imported references: `issuance_txin` is stored as listed without chain verification, and `issuance_prevout` is checked only by deriving the listed asset ID from it and the contract hash when imported contract identity verification is enabled (the default). Public request extras cannot override verified references. The references are top-level `issuance_txin: {txid, vin}` and `issuance_prevout: {txid, vout}` objects in legacy and v2 responses. Unknown references are represented as null in v2 responses. Legacy responses retain raw saved historical fields if typed references are unavailable, and otherwise omit unknown references. Validated stored references take precedence. External reference objects may contain extension fields, which are ignored during validation.

Domain verification is an acceptance-time registry check, not a durable independent witness. Audit entries show that the registry accepted the proof but do not prove what a domain served at that historical moment. Stronger guarantees would require DNSSEC, transparency infrastructure, zkTLS, or a separate notary system.

External verification failures are kept distinct from invalid submitted proofs so operators and clients can distinguish dependency outages from rejected registrations.

## Legacy Compatibility

A legacy deletion signature authorizes one local deregistration per blockchain asset ID and issuer key across all registrations. Reusing that authorization returns `409 asset_conflict`, including after re-registration with the same key. An issuer with a re-registered asset that has a ticker can request migration and then submit a signed v2 deregistration. A tickerless registration cannot migrate, so it stays active after the authorization is spent. Admin delisting changes its visibility annotation only.

The legacy delete endpoint returns 403 for an active native or migrated v2 asset. Use a signed v2 deregistration for either. The migration endpoint accepts legacy contracts only and returns 409 for native v2 registrations.

With shadow writes enabled, a successful local legacy delete is forwarded once. Invalid signatures, forbidden deletes, and consumed authorizations stop locally. A known inactive registration returns 409 locally. Forwarding is still possible for a missing local asset, or for an inactive legacy registration when the signature verifies and local history has no matching deletion. A delete handled only by the upstream registry leaves no local consumption record for a future registration.

During shadow operation, the registry operator must reconcile an upstream listing if the first forwarded delete fails or a v2 action deregisters an asset that is also listed upstream. Before deploying audit redaction, the release owner should inventory the asset IDs and issuer keys from prior local `legacy_deregister` actions and coordinate mitigation with the legacy registry operator. Previously published signatures remain valid against the legacy registry.

Legacy contract fields that are not first-class v2 columns are retained in `contract_extra_fields`, allowing migrated records to reconstruct their original contract without allowing arbitrary fields in native v2 contracts.

The issuance-reference schema migration backfills each reference from the top-level response saved in the earliest legacy registration action, falling back to cached legacy JSON. Contract extras are not a source of issuance references. It validates shapes, normalizes transaction IDs, reports missing/malformed/conflicting data counts, and updates cached projections without network access. This backfill leaves original contracts, contract extras, historical actions, and asset timestamps unchanged. References absent from local history remain nullable until the explicit chain maintenance command fills them.

Revision `0017_reconcile_legacy_data` repeats the frozen contract repair for databases that already applied an earlier `0014`, restores recoverable genuine nulls and original issuer keys, and normalizes cached v2 timestamps to the application format. Contract candidates must match issuance identity, or the preserved hash when no prevout exists. Unresolvable rows and hash-chained actions requiring edits are logged and left unchanged. Fields erased from every historical source cannot be reconstructed safely. These data corrections preserve asset timestamps and are not undone on downgrade.

During migration, supported legacy writes can be shadow-forwarded to the original registry after local persistence. Shadow outcomes are logged, and the compatibility layer preserves legacy status behavior where practical. A v1-to-v2 migration changes the registry model only; it does not recreate or alter the chain issuance.

## Persistence and Transactions

SQLAlchemy models use UUID keys, explicit constraints, and normalized child tables. Service-layer writes are transactional and roll back on failure. Serialized fragments are cached for large compatibility listings and refreshed with the underlying asset state.

Asset JSON reads (`GET /`, `/index.json`, `/icons.json`, `/{asset_id}`,
`/v2/assets`, `/v2/assets/all.json`, and `/v2/assets/{asset_id}`) send
`Last-Modified` and `Cache-Control: no-cache`. Clients can send the returned
HTTP date in `If-Modified-Since` to receive a bodyless `304 Not Modified` when
unchanged. All of these reads share one registry-wide modification time stored
in `asset_registry_version`, which conservatively invalidates every lookup,
filter, and page on any asset change, including removals. The icon map uses the
same timestamp, so icon changes invalidate it, as do unrelated asset changes.
Deferred constraint triggers on the asset tables bump it at commit time from the
database clock while holding the row lock, so it follows commit order regardless
of which code path (ORM or raw SQL) wrote the change. Each commit advances the time by at least one second, so
a commit still in flight when a read sees the previous time always gets a later
HTTP date, and reads take no lock on the version row. A burst of writes can push
the time ahead of the database clock, which suspends `304` responses until the
clock catches up.
`Last-Modified` is capped before the current database second, and the server
never returns `304` while the latest change or
the client's date falls in the current or a future second, so a write committing
later in the same second, or a client with a skewed clock, cannot pin stale data.
Missing assets return `404` without `Last-Modified`. Invalid or repeated dates are
ignored, and `If-None-Match` takes precedence over date validation. These headers
apply to JSON reads; content-addressed PNG icons retain their existing ETag behavior.

See [`schema.md`](schema.md) for the database design, [`docs/configuration.md`](docs/configuration.md) for runtime settings, and [`docs/deployment.md`](docs/deployment.md) for operational guidance.
