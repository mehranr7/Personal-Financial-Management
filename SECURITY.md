# Security and privacy

This application is designed to keep financial data on the machine where it
runs. It does not include bank connections, telemetry, analytics, or cloud
synchronization.

## Local data

- The SQLite database, uploaded statements, environment files, and raw import
  archives are ignored by Git.
- Raw source preservation is disabled by default. Enable it only when the
  storage location is encrypted and access-controlled.
- The development server binds to loopback by default. Do not expose it to an
  untrusted network without authentication and TLS in front of the API.
- Back up the database while the application is stopped, or use SQLite's
  online backup mechanism. Test restores regularly.

## Sharing code safely

Publish only reviewed source files. Keep the entire runtime data directory,
personal merchant aliases, model checkpoints, logs, reports and screenshots
private. Use synthetic data for new tests. The sample configuration files and
three sample statements in the test fixtures are intentional exceptions.

Ignore rules only affect untracked files. Check the staged changes and the
history you intend to publish, including commit author and committer addresses.
For a private development checkout with sensitive history, publish a reviewed
source snapshot in a separate empty repository with a private commit address.
Do not copy the original Git directory or make the original repository public.

## Reporting a vulnerability

Please open a private security advisory in the project repository. Do not put
real statements, account identifiers, or transaction data in a public issue.
