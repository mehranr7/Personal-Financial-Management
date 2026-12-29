# Desktop and mobile roadmap

## Decision

Keep React and TypeScript for shared views, with separate layouts for touch and desktop.
Target Tauri 2 for installed clients on Windows and Android first. Validate device quality
before committing to other targets. The current web client stays usable throughout.
FastAPI and SQLite on desktop remain the accounting authority. Keep imports, training
and prediction there while the mobile client displays the last synchronized results.
This keeps a single implementation of refunds, splits, recurring payments and forecasts.
The trade-off is that an offline edit must wait for reconciliation before the forecast
can include it. Show pending changes and the last successful refresh explicitly.

## First slice

The recurring costs page uses a touch card below 640 CSS pixels and the existing table
on larger screens. Both use the same selected month and server values. The standalone
preview uses the same card with synthetic data. It has no persistence or sync.

From frontend, run `npm ci`, `npm test`, `npm run build` and `npm run build:companion`.
Serve the isolated output with `python -m http.server 4180 --bind 127.0.0.1 --directory companion-preview/dist`
and open [the preview](http://127.0.0.1:4180/companion.html). It needs no finance API.
The regular Vite dev server also serves [the sample](http://127.0.0.1:5173/companion.html).

The v1 reader projects one to twelve ordered EUR months into a display-only summary.
Amounts stay decimal strings. Null means unavailable. The field `amount` is the remaining
scheduled amount, already included in fixed costs. Surplus is monthly net flow, not
an account balance. Never include merchant names, payment details or raw imports.
Even aggregated totals are private. The reader validates shape only and supplies no authentication.

## Implementation gates

1. Build a minimal [Tauri shell](https://v2.tauri.app/start/prerequisites/) with bundled
   assets and no remote content. Test cold launch in airplane mode, back navigation,
   screen reader, large text, narrow screens and month switching on physical Android
   and Windows. Keep the web fallback until both pass. No native build ships yet.
2. Add device pairing with explicit approval on both devices, revocation and authenticated
   encrypted transport using maintained libraries. Keep the finance API on loopback.
   Store keys in platform secure storage. Do not copy a live SQLite file between devices.
3. Ship read-only snapshots first. Add source revision, generation time and schema version.
   Reject stale or incompatible snapshots and atomically replace a local encrypted cache.
   Test interruptions, restart, device removal, rollback and lost devices.
4. Add offline category edits through an outbox with stable operation IDs and base revisions.
   Deduplicate retries, retain tombstones and surface concurrent manual changes for review.
   Protect splits and never let automatic labels override manual choices. Test two peers
   reconnecting in either order before adding other writes.
5. Add native CI targets and signing outside the source tree. Evaluate iOS on macOS.
   Move individual financial functions to a shared core only if offline recomputation is
   needed and cross-runtime fixtures match down to the last decimal.
