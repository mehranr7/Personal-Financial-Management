# Ledgerly Companion

Ledgerly desktop remains the accounting authority. The installed Tauri client offers
three permission levels. The browser preview uses only sample data.

| PC selection | While connected | Offline |
|---|---|---|
| VIEW | Twelve EUR forecast months | Saved forecast |
| EDIT | Forecast and limited purchase review | Forecast and queued category changes |
| FULL | Financial screens and live edits, excluding device management | Saved screens, searchable transactions and queued edits |

## Full access

Select **FULL** in **Paired devices** on the desktop when adding the phone. The Android app
opens the dashboard from the saved pairing after the first connection.
Use **More** for all pages. The **Devices** button returns to the offline snapshot.

Only select FULL for a device you control. Anyone with the session code can read
private financial details, upload statements, run classification, modify settings,
and delete records permitted by the desktop UI. The desktop server backs up the database
once before starting an EDIT or FULL session. Revoke the device if a code is exposed.

Full mode uses the bundled React screens with an in-memory navigation and query
cache. Its encrypted requests are restricted to a list of desktop API operations on
loopback. Live edits are immediate. A lost reply can mean the edit already succeeded.
Check the desktop before retrying. Refresh other open views to see changes.

### Offline use

Let **Updating offline copy** finish once before disconnecting. FULL sessions save
encrypted responses in IndexedDB per pairing, including up to 10,000 recent transactions,
account and category data, adjacent monthly plans and previously opened reports.
Offline views show saved results. Totals and projections are recalculated on the desktop.
Search, sort and filter saved activity locally. Special reports and filters require
an earlier online visit. Unavailable pages never stand in for zero spending.

Edit one transaction at a time without saving merchant rules, edit existing category
budgets or savings goals, or pause and resume recurring payments. Pending edits
survive locking and restart. Keep the full app unlocked to retry every 30 seconds,
or tap **Sync now**. Desktop changes and deletions win per record. The desktop
checks the original revision inside a write transaction. Refreshing a snapshot
does not rebase pending edits. An invalid edit is rejected. Other operations,
including imports, creating records, bulk edits, splits and deletion, need a live PC.
Removing the pairing or clearing the app deletes unsent edits.

Choose CSV or ZIP files totaling at most 8 MiB per mobile import. The device sends
generic filenames. The preview and confirmation run on the PC. Save JSON opens
the system file picker. Saved reports are ordinary, unencrypted files. Keep them
private. Responses are limited to 16 MiB. Shorten report ranges if necessary.
Backgrounding locks the app except during system file selection, which has a
two-minute grace period.

## Pair Android and Windows on trusted Wi-Fi

1. Install the locked backend dependencies with `uv sync --locked --extra dev` in backend.
   Open **Paired devices** in the desktop sidebar. Check the suggested private IPv4 address.
   Keep the main finance API on loopback. Only the publisher uses TCP 47831.
   If a firewall prompt appears, restrict access to your trusted private network.
2. Enter a unique device name and choose VIEW, EDIT or FULL. Select **Add and pair**.
   A verified financial backup is created before enabling the first write-capable session
   in each run. Keep backups private.
3. On Android 11 or later choose **Unlock Ledgerly**. Use a strong biometric supported
   by the phone or the system PIN, pattern or password. A pre-existing passphrase
   cache requires one migration unlock. Choose **Scan desktop QR**, scan the QR from
   Windows, check the suggested address and connect. Anyone with the QR can use that
   session. Its window closes after 90 seconds but its secret stays valid until revoked.
4. Unlock again after backgrounding. Ledgerly remembers the last device. Switch via
   Devices and Desktops. To change network addresses, pause the publisher, select the
   address on Windows, restart sync, and edit the address on the phone.
5. Sync runs in the desktop backend even after leaving the page. It resumes on the
   saved IP when the server restarts. Use **Pause sync** to stop it or **Revoke**
   to block future requests for a particular QR. In-flight changes may still complete.
   Removing a local copy on Android discards unsent edits and does not revoke the QR.
   Revoking on Windows cannot delete offline copies. Give each phone its own QR.
6. Windows stores device keys protected by current-user DPAPI in data/companion-devices.db.
   Device names and last connection times are local metadata. Android stores a random
   vault secret wrapped by a user-authenticated Android Keystore key. Loss of that key
   or uninstalling the app may require clearing app data and rescanning a QR.
   Other desktop platforms retain the temporary command-line publisher.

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
or unavailable entries leave the queue automatically and the desktop version
wins. Refresh the desktop page to see updates. Category changes do not create
merchant rules. A change can reach the PC before its acknowledgment returns.

## Boundaries

The protocol uses a random session secret, separate HMAC-derived keys, fresh request
challenges, authenticated requests and AES-GCM for edits and replies. The client
encrypts the cache and pairing credentials with a passphrase-derived key using
PBKDF2-SHA256 and a random salt. The cache uses app WebView local storage.
Hardware backing depends on the device. There is no remote wipe or independent security audit. Use on a trusted network only. Do not expose the port
to the internet. This test build is unsuitable for production distribution.

## Build and verification

From frontend run `npm ci`, `npm test`, `npm run build` and `npm run build:companion`.
Use `npm run native:desktop` with the [Tauri prerequisites](https://v2.tauri.app/start/prerequisites/).
The companion build uses a separate output directory and generated icons.
For the browser demo open /companion.html on the Vite dev server.

The Ledgerly Companion workflow runs on relevant pushes to main or feature/cross-platform
or manually. Artifacts expire in seven days. The Android ARM64 APK is debug-signed
on the runner. Download the single APK directly from the workflow run summary.
For consistent test updates, configure the optional GitHub Actions secret
`LEDGERLY_ANDROID_DEBUG_KEYSTORE` as Base64 of a dedicated Android debug keystore
(alias androiddebugkey, standard debug passwords). Never use a production key.
On Windows, run `backend\.venv\Scripts\python.exe scripts\setup_android_signing.py`
with GitHub CLI authenticated. Check the repository before confirming. Back up
the local keystore privately. The helper leaves an existing repository secret intact.
Without this secret, different signing keys may require uninstalling an older version. Sync all edits before uninstalling. Windows outputs a standalone
companion executable for machines with WebView2. No signing keys are stored in Git.

Before a release, verify cold start, rotation, accessibility, lock on background,
poor connectivity, conflicting edits, lost acknowledgments and offline restart on
physical devices. Use production signing and review the pairing protocol before wider rollout. iOS and macOS remain untested.
