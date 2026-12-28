# Incident: Pod stuck in Pending

## Symptoms
- `kubectl get pods` shows Pending and the pod never starts
- Describe output says "0/3 nodes are available: 3 Insufficient cpu" or "Insufficient memory"
- Users still hit older pods, or the new replica never takes traffic

## Cause
The scheduler cannot place the pod. No node has free CPU or memory, or a taint, affinity rule, or missing volume blocks it.

## How to check
- Run `kubectl describe pod <pod>` and read the Events for FailedScheduling
- Run `kubectl get nodes` and `kubectl describe node` to see free CPU and memory
- Search events for "Insufficient cpu", "Insufficient memory", or "untolerated taint"

## Fix
- Short term: scale down unused workloads, or lower this pod's CPU and memory requests
- Long term: enable cluster autoscaling and set requests that match real usage
