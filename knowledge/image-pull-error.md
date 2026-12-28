# Incident: Image pull error (ImagePullBackOff)

## Symptoms
- Pod status is ImagePullBackOff or ErrImagePull
- Events show "Failed to pull image" plus "pull access denied" or "manifest unknown"
- The new version never starts, so traffic stays on old pods or fails

## Cause
Kubernetes cannot download the container image. The tag is wrong, the registry is down, or the pull secret is missing or expired.

## How to check
- Run `kubectl describe pod <pod>` and read the pull error in Events
- Compare the image name and tag in the Deployment with a tag that exists in the registry
- Run `kubectl get secret` and confirm imagePullSecrets is set on the pod

## Fix
- Short term: fix the tag or refresh the registry secret, then delete the pod so it retries
- Long term: deploy by image digest and confirm the image exists before rollout
