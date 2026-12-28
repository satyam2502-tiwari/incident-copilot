# Incident: Pod stuck in CrashLoopBackOff

## Symptoms
- `kubectl get pods` shows CrashLoopBackOff and the restart count keeps rising
- Logs end with a crash, for example "Error: connection refused" or "panic: runtime error"
- The Service has no ready endpoints, so users get 502 or connection errors

## Cause
The container starts, exits with an error, and Kubernetes restarts it in a loop. A bad config, a missing dependency, or a startup bug is the usual reason.

## How to check
- Run `kubectl logs <pod> --previous` to read the logs from the crashed container
- Run `kubectl describe pod <pod>` and check Last State and Exit Code
- Search events for "Back-off restarting failed container"

## Fix
- Short term: fix the bad env var or secret, or roll back the release
- Long term: fail the deploy if the new pod never becomes Ready
