# Ledgerly Companion

Ledgerly desktop remains the accounting authority. The installed Tauri client displays
twelve EUR forecast months and optionally queues category changes. Imports, payments,
budgets, classification and forecast computation still run on the PC. This is a companion,
with a smaller feature set than desktop. The browser preview uses only sample data.

## Connect on trusted Wi-Fi

1. On a fresh checkout, install the locked dependencies as described in the README.
   Existing installations should run `uv sync --locked --extra dev` in backend.
2. Run **Start Companion Sync.cmd** on Windows. The launcher starts Ledgerly and
   the separate publisher. Choose the PC's private Wi-Fi IPv4 address. Leave the main
   finance API on loopback. Only the publisher listens on TCP 47831. If prompted by
   Windows Firewall allow access only on your trusted private network.
3. Press Enter for forecast only. Optionally type **EDIT** to allow reviewing up to
   40 purchases. This creates a verified SQLite backup under backend/data/backups
   before sharing merchant labels, dates, amounts and expense categories. Backups
   contain personal data. Protect them like the original database.
4. Open the installed companion and enter the IP and random session code shown on
   the PC. Set a separate strong device passphrase of at least 12 characters.
   Do not send anyone the pairing code. All holders have the selected permissions.
5. The app refreshes on unlock, reconnect and every two minutes while visible.
   Check the snapshot time. If offline, the last saved copy remains available.
   Backgrounding locks the app. **Forget this device** deletes the local encrypted
   copy and unsent changes. It does not revoke the code on the PC.
6. Stop the publisher with Ctrl+C to revoke the session for all devices. A restart
   produces a new code. Unlock and choose **Pair a new session**. Pending changes
   require EDIT on the same ledger. A forgotten passphrase cannot be recovered.

## Data and conflict rules

The publisher fetches forecasts from the fixed local API without proxies or redirects.
The read-only projection includes monthly totals, never payment names. Amounts are
decimal strings. Null means unavailable. Scheduled payments are included in fixed
costs. Surplus is monthly net flow, not an account balance.

EDIT prioritizes uncategorized purchases, then recent purchases. Only finalized EUR
expenses without splits are offered. The device saves pending choices with the snapshot.
On refresh the publisher checks the stored revision under a SQLite write lock, then
uses the desktop manual categorization function. Existing manual choices, confirmed
payment classifications, matched refunds and splits are protected. Changed, removed
or unavailable entries stay pending as conflicts. Discard a conflict to keep the PC
version. Refresh the desktop page to see updates. Category changes do not create
merchant rules. A change can reach the PC before its acknowledgment returns.

## Boundaries

The protocol uses a random session secret, separate HMAC-derived keys, fresh request
challenges, authenticated requests and AES-GCM for edits and replies. The client
encrypts the cache and pairing credentials with a passphrase-derived key using
PBKDF2-SHA256 and a random salt. The cache uses app WebView local storage.
There is no hardware-backed key vault, per-device revocation, remote wipe or
independent security audit. Use on a trusted network only. Do not expose the port
to the internet. This test build is unsuitable for production distribution.

## Build and verification

From frontend run `npm ci`, `npm test`, `npm run build` and `npm run build:companion`.
Use `npm run native:desktop` with the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/).
The companion build uses a separate output directory and generated icons.
For the browser demo open /companion.html on the Vite dev server.

The Ledgerly Companion workflow runs on relevant pushes to feature/cross-platform
or manually. Artifacts expire in seven days. The Android ARM64 APK is debug-signed
on an ephemeral runner. Different signing keys may require uninstalling an older
test version. Sync all edits before uninstalling. Windows outputs a standalone
companion executable for machines with WebView2. No signing keys are stored in Git.

Before a release, verify cold start, rotation, accessibility, lock on background,
poor connectivity, conflicting edits, lost acknowledgments and offline restart on
physical devices. Add durable device identities, per-device revocation and release
signing before wider rollout. iOS and macOS remain untested.
