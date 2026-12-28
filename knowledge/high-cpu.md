# Incident: High CPU usage

## Symptoms
- Requests time out; clients see "context deadline exceeded" or 504 errors
- CPU stays near 100% for several minutes and responses get slow
- Logs may show "thread pool exhausted" or a flood of the same request

## Cause
The service is doing more work than its CPU limit allows. A traffic spike, a tight loop, or an expensive request is the usual reason.

## How to check
- Run `kubectl top pod` and compare CPU use with the pod's CPU limit
- Run `kubectl describe pod <pod>` and look for CPU throttling
- Search logs around the slow window for a traffic jump or a repeated error

## Fix
- Short term: scale out more replicas, or raise the CPU limit
- Long term: profile the hot code path, add caching, and set a rate limit
