# Incident: Slow database queries

## Symptoms
- API latency climbs while the error rate stays low
- The database slow log shows lines like "duration: 4201 ms statement: SELECT ..."
- App logs show "canceling statement due to statement timeout" or "Lock wait timeout exceeded"

## Cause
A query reads too many rows, is missing an index, or is blocked by a lock. Extra traffic makes that query slow for users.

## How to check
- Search app logs for "statement timeout" or requests slower than a few seconds
- In the database, list running queries by duration (for Postgres, `pg_stat_activity`)
- Compare the start time with a recent deploy or a traffic spike

## Fix
- Short term: cancel the long query, or set a statement timeout so it cannot hold connections
- Long term: add the missing index and review new queries before they reach production
