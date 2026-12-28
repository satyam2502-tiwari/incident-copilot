# Incident: Disk is full

## Symptoms
- Writes fail with "No space left on device"
- Pods are Evicted and events say "The node had condition: [DiskPressure]"
- Logs stop growing, or the node status becomes NotReady

## Cause
The node disk filled up with container logs, old images, or app data, so new writes fail and Kubernetes evicts pods.

## How to check
- Run `kubectl describe node <node>` and look for DiskPressure = True
- Run `kubectl get events` and search for "evict" or "DiskPressure"
- On the node, run `df -h` to see which filesystem is at 100%

## Fix
- Short term: delete old logs and unused images, then let the evicted pod reschedule
- Long term: turn on log rotation and image cleanup, and alert before disk use hits 85%
