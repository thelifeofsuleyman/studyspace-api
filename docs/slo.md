# Service level objectives

Measure both objectives over a rolling 30-day window. These are initial operating targets.

| Objective | Target and measurement | Rationale |
| --- | --- | --- |
| Availability | At least 99.5% of one-minute probes to the deployed service return HTTP 200 from GET /v1/health within 3 seconds. | Students need the booking service during study hours. Checking the database detects a failure that a process-only ping would miss. This target allows roughly 3.6 hours of disruption over 30 days for a single-node service. |
| Latency | At least 95% of successful GET /v1/rooms and POST /v1/bookings requests complete in 300 ms or less, measured for each route. | Room searches should feel prompt, and students need quick feedback when reserving. Measuring each route separately keeps frequent room searches from masking slow writes. |

Use an external probe for availability. For latency, aggregate the structured request events by method, route, and status and calculate the fraction with a duration_ms value of 300 or less. Track 5xx responses separately, including SQLite contention that lasts past the two-second lock wait. A local smoke test verifies the probe endpoint. These targets need data from a running deployment before they can be evaluated.
