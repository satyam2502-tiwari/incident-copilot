# Incident: Expired SSL certificate

## Symptoms
- Browsers show "Your connection is not private" or NET::ERR_CERT_DATE_INVALID
- Clients log "x509: certificate has expired or is not yet valid"
- HTTPS from outside the cluster fails, while the app still answers inside the cluster

## Cause
The TLS certificate's end date has passed, so clients reject the connection during the handshake.

## How to check
- Run `kubectl describe ingress <name>` or `kubectl get certificate` and read the expiry
- Search ingress or app logs for "certificate has expired"
- Inspect the TLS secret and confirm the notAfter date is in the past

## Fix
- Short term: renew the certificate, update the TLS secret, and reload the ingress
- Long term: enable automatic renewal (for example cert-manager) and alert 14 days before expiry
