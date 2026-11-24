#!/bin/bash
# Nightly auto-shutdown: deallocates this VM (compute billing stops). The portal's auto-shutdown
# (Microsoft.DevTestLab/schedules) is blocked by the sandbox policy, so the VM does it itself with its
# managed identity, which holds Virtual Machine Contributor on this VM only.
set -euo pipefail
rid=$(curl -s -H Metadata:true \
  "http://169.254.169.254/metadata/instance/compute/resourceId?api-version=2021-02-01&format=text")
logger -t hve-autoshutdown "deallocating $rid"
az login --identity --allow-no-subscriptions -o none
az vm deallocate --ids "$rid" --no-wait
