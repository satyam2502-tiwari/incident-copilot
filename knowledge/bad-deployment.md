# Incident: Errors started right after a new release

## Symptoms
- Error rate jumps suddenly
- Problem began at the same time as a deployment

## Cause
The new version has a bug or a wrong configuration.

## How to check
- Compare the time the errors started with the deployment time
- Check the logs for new error messages that were not there before

## Fix
- Roll back to the previous version
- Fix the bug and deploy again after testing