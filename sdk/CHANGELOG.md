# Changelog

## 0.2.0

### Breaking changes

- `V2Client.rotateIssuerKey` requires a third argument: the new key's signer, or a possession proof signed in advance (`{ signature, prevActionHash }`). The registry rejects a rotation without a signature from the new key.

### Added

- `V2Client.issuerKeyPossessionJson` builds the message the new key signs.
- Exported types `IssuerKeyPossession` and `IssuerKeyPossessionProof`.
