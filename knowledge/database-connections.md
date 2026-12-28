# Incident: Database connection errors

## Symptoms
- Logs show "too many connections" or "connection timeout"
- Requests fail only during busy hours

## Cause
The app opens more database connections than the database allows.

## How to check
- Search logs for "too many connections"
- Check the number of active database connections

## Fix
- Short term: restart the app to free connections
- Long term: use a connection pool with a fixed limit