# At-rest config encryption — handoff for review (from the Opus thread, 2026-11-22)

Handing this to the encryption (Fable) thread to **review and evaluate against possibly better approaches**. Nothing
here is committed or deployed; it's in the working tree. The live `C:\FixerDesktop\keys.json` is **still plaintext** —
no migration has run (that only happens on server restart, which I did not do).

## Goal / threat model
Persistent server config must not sit in plaintext at rest. Three files, in `C:\FixerDesktop`:
- `keys.json` — the per-phone **AES-256 pairing keys** (the crown jewel: these + captured traffic = decrypt everything).
- `macros.json` — the owner's macros (prompt text can be revealing / 18+).
- `.fixer-private/library.json` — LoRA catalog (names, trigger words).

Context that shapes the choice:
- Server + `pair.py` run **headless/unattended** as Windows user `prosn` (tray launches them at login). So any key must be
  readable with **no human present at boot** — which rules out a passphrase typed at start unless you accept manual unlock.
- **BitLocker is OFF** on C: (verified: Fully Decrypted, no protectors). So there is currently **no** OS at-rest layer.
- The PC is a trusted endpoint: to run the models it must hold plaintext pixels/prompts in RAM. At-rest is the goal, not
  hiding content from the PC itself.

## My solution (what's in the tree)
`fixer_secure.py` — seal/unseal via **Windows DPAPI, user scope** (`CryptProtectData`, ctypes, no dependency). Chosen
because it needs **no app-managed key file** (that would just recreate the plaintext-key-next-to-data problem) — the
decrypt capability is held by the OS, bound to the `prosn` account.
- Sealed files start with `MAGIC = b"FXDP1\n"`; a legacy plaintext file is detected and read transparently.
- `write_text` round-trips (seal→unseal→compare) **before** replacing the file, atomically. `migrate()` upgrades a
  plaintext file in place only if it's valid JSON and round-trips.
- Import-guarded so a non-Windows import can't crash; sealing then raises if actually used off-Windows.

Wiring:
- `fixer_desktop.py` — reads/writes of all three files routed through `sec.*`; `_seal_configs_at_rest()` runs once at
  `main()` startup (best-effort, never crashes startup).
- `pair.py` — `load()`/`save()` seal `keys.json`, so a new pairing writes ciphertext too.
- `fixerctl.py` — `fixer_secure.py` added to `DEPLOY_FILES` (REQUIRED, or the module won't reach the install). NOTE:
  this thread may have since re-edited `fixerctl.py`; confirm `fixer_secure.py` is still in `DEPLOY_FILES`.

## Validated (on COPIES only; nothing live touched)
- All 3 real files: migrate → `is_sealed` → `read_text` returns identical JSON → cross-process decrypt OK → blob head has
  no plaintext. (`keys` 174→430B, `macros` 410→686B, `library` 18708→18958B.)
- DPAPI user-scope proven **cross-process** (seal in one run, decrypt in a later run) in the server's venv Python.
- `pair.py` load→save(seal)→load round-trips on a scratch `FIXER_HOME`.

## Residuals / tradeoffs to weigh
1. **DPAPI user-scope vs machine-scope.** User = other local users can't read it, and offline needs the account's
   password; but it requires the server to always run as `prosn` (it does). Machine-scope survives any-account/service
   launch but lets any local code decrypt. I chose user. Reconsider if the server might ever run as a service/SYSTEM.
2. **Offline-disk strength depends on the Windows password** (DPAPI master key is wrapped by it). Without BitLocker, a
   determined offline attacker who cracks the password gets in. **BitLocker is the real offline-disk layer and is OFF** —
   enabling it is the highest-value complementary step (needs admin + recovery-key handling).
3. **Recovery:** a full Windows password *reset* (not change) or profile loss makes DPAPI blobs unreadable → `keys.json`
   unreadable → **recovery is re-pairing from the QR** (30s, no data loss). Worth stating to the owner.
4. **Not addressed here:** transport still uses a static shared key (no forward secrecy); Cloudflare still sees op
   name + sizes/timing (metadata); transient plaintext job intermediates on PC disk during a job (wiped dir).

## Alternatives worth evaluating (the "maybe better" the review should consider)
- **BitLocker + DPAPI together** (recommended): OS layer for offline-disk, DPAPI for online/other-user + defense in depth.
- **TPM-bound key via CNG/NCrypt** (`NCryptCreatePersistedKey` in the TPM KSP): key never leaves hardware; stronger than
  DPAPI against disk theft without needing the password, still unattended. More code, Windows-version dependent.
- **Passphrase-derived key (Argon2id) unlocked at start**: strongest vs offline, but breaks headless auto-start unless
  the owner unlocks after each boot (or caches the derived key in DPAPI — back to DPAPI).
- **Machine-scope DPAPI + tight NTFS ACLs** on `C:\FixerDesktop`: simpler ops, weaker isolation than user-scope.
- **age/libsodium sealed-box with the identity key in DPAPI/TPM**: portable crypto, but the key-at-rest problem just
  moves to DPAPI/TPM anyway.

## Deploy mechanics (if adopted)
- `fixer_secure.py` MUST be in `DEPLOY_FILES`. Deploy from the repo `desktop/` with `python fixerctl.py deploy`
  (refuses while a job runs; do NOT `--force` into a live job). Restart triggers `_seal_configs_at_rest()`, which seals
  the live files in place.
- After deploy, verify: server answers, `keys.json` `is_sealed` is true, and it decrypts to the current 1 pairing
  (`iPhone 2026-11-22`). The phone handshake can't be tested from the PC side — confirm on-device.
