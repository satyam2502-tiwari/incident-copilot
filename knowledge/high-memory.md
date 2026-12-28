# Incident: Service keeps restarting (out of memory)

## Symptoms
- Pod status shows OOMKilled
- Service restarts every few minutes
- Users see slow responses or errors

## Cause
The app uses more memory than its limit, so Kubernetes kills it.

## How to check
- Look at pod status for "OOMKilled"
- Check memory usage in the last 30 minutes

## Fix
- Short term: increase the memory limit
- Long term: find the memory leak in the code