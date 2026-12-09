# StudySpace API

StudySpace helps students find a campus study room and reserve a time slot. This is an individual submission by **Suleyman Shafizada**, group **M666i1**.

## Run locally

Install Git and Python 3.12, then clone the repository.

```sh
git clone https://github.com/thelifeofsuleyman/studyspace-api.git
cd studyspace-api
python -m venv .venv
```

Activate the virtual environment with `.\.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` in Bash. On Windows, you can also run `.\.venv\Scripts\python.exe` in place of `python` in the following commands.

```sh
python -m pip install -r requirements-dev.txt
python -m src.studyspace.demo
python -m uvicorn src.studyspace.api:create_app --factory --env-file .studyspace.env --no-access-log
```

Open [Swagger UI](http://127.0.0.1:8000/docs). The first start seeds three rooms with capacities of 4, 8, and 12. The demo command creates distinct API keys for the Alice and Bob accounts in `.studyspace.env` and reuses that file on subsequent runs. In Swagger UI, paste the value after `STUDYSPACE_ALICE_KEY=` or `STUDYSPACE_BOB_KEY=` into **Authorize**. Swagger UI loads its browser assets from a CDN.

| Environment variable | Purpose |
| --- | --- |
| `STUDYSPACE_ALICE_KEY`, `STUDYSPACE_BOB_KEY` | Required distinct API keys. Use independently generated random values of at least 32 printable ASCII characters. Send one as the `X-API-Key` header on booking requests. |
| `STUDYSPACE_DB` | SQLite file path. Defaults to `data/studyspace.db` locally and `/data/studyspace.db` in Docker. |
| `UVICORN_HOST`, `UVICORN_PORT` | Optional server address and port. The local defaults are `127.0.0.1` and `8000`. Set these in the shell or container environment for Uvicorn to read them. |

## Booking demo in Swagger UI

For each operation, expand it, choose **Try it out**, supply the fields, and click **Execute**.

1. Open `GET /v1/rooms`. Set `min_capacity` to `4` and `start_at` and `end_at` to the times below. In a fresh database, room `1` (Maple Study Room) appears.
2. **Authorize** as Alice. In `POST /v1/bookings`, submit this body and record the booking `id` from the `201 Created` response.

   ```json
   {
     "room_id": 1,
     "start_at": "2030-09-09T10:00:00Z",
     "end_at": "2030-09-09T11:00:00Z"
   }
   ```

3. **Log out** in the authorization dialog and **Authorize** as Bob. Submit the same body. Expect `409 Conflict`. Run `GET /v1/bookings` and confirm Bob has no bookings. Try deleting Alice’s `id` as Bob and expect `404 Not Found`.
4. Switch back to Alice. Use `GET /v1/bookings` to see her booking, then `DELETE /v1/bookings/{booking_id}` with her `id`. Expect `204 No Content`.
5. Switch to Bob and submit the same booking again. Expect `201 Created` with a new `id`. To repeat the demo later, cancel Bob’s new booking before you finish.

Use timestamps with seconds and either `Z` or an explicit UTC offset. Each range includes its start and excludes its end, so a booking can start at exactly `11:00:00Z` when another ends at that time. Room discovery is public and reflects availability at the time of the search. Booking creation makes the final availability decision.

## Test and audit

```sh
python -m ruff check .
python -m pytest --cov=src.studyspace --cov-report=term-missing
python -m pip_audit --strict -r requirements-dev.txt
```

[GitHub Actions](https://github.com/thelifeofsuleyman/studyspace-api/actions) runs these checks, builds the container, and probes its health endpoint on every push and pull request.

## Run in Docker

After generating `.studyspace.env` with the demo command above, build the image and start it with one command. The named volume preserves bookings across runs.

```sh
docker build -t studyspace-api .
docker run --rm --env-file .studyspace.env -p 127.0.0.1:8000:8000 -v studyspace-data:/data studyspace-api
```

Stop the local Uvicorn process first if it is already using port 8000. The same Swagger URL and keys work with the container.

## Architecture

FastAPI exposes five routes under `/v1`. Request models validate input and normalize timestamps to UTC for SQLite. The booking routes resolve the API key to an owner. SQLite reserves a write lock with `BEGIN IMMEDIATE` before checking for an overlap and holds it until the insert commits. A competing request checks the slot after the first transaction finishes and returns `409` if the first booking took it. Cancellation deletes only a row with the authenticated owner and booking ID.

The service writes structured request logs with route, status, duration, and a request ID. `GET /v1/health` checks the database. SQLite waits at most two seconds for a lock before the booking routes return a retryable `503`. The [OpenAPI contract](docs/openapi.json) is generated with `python -m src.studyspace.openapi` and checked by the tests.

See the [security notes](docs/security.md), [service level objectives](docs/slo.md), and [changelog](docs/changelog.md).
