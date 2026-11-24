#!/bin/bash
# Reads the stack's secrets from Key Vault with the VM's managed identity and writes them to a
# RAM-only file (/run is tmpfs) readable by root only. Nothing secret is stored on disk.
set -euo pipefail
source /opt/hve/hve.env

az login --identity --allow-no-subscriptions -o none
install -d -m 700 /run/hve
umask 077
tmp=$(mktemp /run/hve/secrets.XXXXXX)
for pair in PG_PASSWORD:pg-password NEO4J_PASSWORD:neo4j-password \
            OAUTH2_CLIENT_SECRET:oauth2-client-secret OAUTH2_COOKIE_SECRET:oauth2-cookie-secret \
            AZURE_OPENAI_API_KEY:azure-openai-api-key GROQ_API_KEY:groq-api-key; do
  var=${pair%%:*}; name=${pair#*:}
  val=$(az keyvault secret show --vault-name "$KV_NAME" -n "$name" --query value -o tsv 2>/dev/null || true)
  printf '%s=%s\n' "$var" "$val" >> "$tmp"
done
mv -f "$tmp" /run/hve/secrets.env

# registry token for docker pull (short-lived)
az acr login -n "$ACR_NAME" -o none
