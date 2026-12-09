# Security notes

## Credentials and ownership

Each booking request needs an `X-API-Key`. The service checks a digest of the supplied key against the configured account digests using a constant-time comparison. The demo command creates two independent 256-bit random keys in a Git-ignored environment file. Set separate keys for each deployment and rotate them by changing the environment values and restarting the service. Keep the environment file private. Use HTTPS if exposing the service beyond loopback, since an intercepted API key can be replayed.

Booking reads and deletions include the authenticated owner in the SQL query. Cancelling another account’s booking returns the same `404` as an unknown booking. Public room responses include room details and availability only. The two preconfigured accounts are intended for the local course demo. Campus-scale usage would require managed identities and per-user credential revocation.

## Input, data, and logging

Request models validate capacity, identifiers, timestamp format, timezone offsets, and time ordering. SQL parameters carry user-supplied values. The database lock and overlap check prevent double-booking across concurrent service processes. A bounded lock wait produces a retryable `503` under contention. The container runs as an unprivileged user. Restrict access to the database volume and environment variables to service operators.

Structured request events record a generated ID, method, route template, response status, and duration. They omit API keys, query strings, and booking payloads. Client errors use a single JSON envelope. Unexpected database errors return a generic message. The health response exposes a simple status.

## Dependency audit

Run `python -m pip_audit --strict -r requirements-dev.txt` to check the resolved runtime and development dependencies against published advisories. The pipeline fails if the scan fails or a known vulnerability is reported. A future finding should be addressed by updating or replacing the affected dependency, rerunning the audit and tests, and recording the advisory and fix here.

The 9 December 2026 scan for version 1.0.0 reported no known vulnerabilities. No dependency changes were needed in response to that scan.
