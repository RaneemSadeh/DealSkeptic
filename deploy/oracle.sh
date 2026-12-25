#!/usr/bin/env bash
# Creates one small, free server on Oracle Cloud and puts DealSkeptic on it.
# Paste this in Oracle's Cloud Shell (see docs/deploy-oracle-cloud.md):
#
#   curl -fsSL https://raw.githubusercontent.com/RaneemSadeh/DealSkeptic/live/deploy/oracle.sh | bash
#
# It only uses Always Free resources: one small server, one 50 GB disk and one network. Only the
# web ports (80 and 443) are open. Running it again changes nothing that already exists.
# shellcheck disable=SC2016 # the backticks belong to the query language of the "oci" command
set -euo pipefail

NAME="dealskeptic"
SETUP="https://raw.githubusercontent.com/RaneemSadeh/DealSkeptic/live/deploy/setup.sh"

say() { printf '\n%s\n' "$*"; }
# Read one value. Oracle prints "null" or nothing when there is no match.
value() {
  local out
  out="$(oci "$@" --raw-output 2>/dev/null || true)"
  [ "$out" = "null" ] || printf '%s' "$out"
}

main() {
  tenancy="${OCI_TENANCY:-}"
  if [ -z "$tenancy" ]; then
    tenancy="$(grep -m1 -oE 'ocid1\.tenancy\.[a-z0-9.]+' "${OCI_CLI_CONFIG_FILE:-/etc/oci/config}" || true)"
  fi
  [ -n "$tenancy" ] || { echo "Run this in Oracle's Cloud Shell." >&2; exit 1; }

  # Free servers exist only in the home region, whichever region the page shows.
  region="$(oci iam region-subscription list --tenancy-id "$tenancy" \
    --query 'data[?"is-home-region"]."region-name" | [0]' --raw-output)"
  export OCI_CLI_REGION="$region"
  say "1/4  Home region: $region"

  vcn="$(value network vcn list -c "$tenancy" --display-name "$NAME" --lifecycle-state AVAILABLE \
    --query 'data[0].id')"
  if [ -z "$vcn" ]; then
    vcn="$(oci network vcn create -c "$tenancy" --display-name "$NAME" --cidr-block 10.0.0.0/16 \
      --dns-label "$NAME" --wait-for-state AVAILABLE --query 'data.id' --raw-output)"
  fi
  gateway="$(value network internet-gateway list -c "$tenancy" --vcn-id "$vcn" --query 'data[0].id')"
  if [ -z "$gateway" ]; then
    gateway="$(oci network internet-gateway create -c "$tenancy" --vcn-id "$vcn" --is-enabled true \
      --display-name "$NAME" --wait-for-state AVAILABLE --query 'data.id' --raw-output)"
  fi
  routes="$(oci network vcn get --vcn-id "$vcn" --query 'data."default-route-table-id"' --raw-output)"
  rules="$(oci network vcn get --vcn-id "$vcn" --query 'data."default-security-list-id"' --raw-output)"
  oci network route-table update --rt-id "$routes" --force --route-rules "[{
    \"destination\": \"0.0.0.0/0\", \"destinationType\": \"CIDR_BLOCK\",
    \"networkEntityId\": \"$gateway\"}]" >/dev/null
  port() {
    printf '{"protocol": "6", "source": "0.0.0.0/0", "isStateless": false, "description": "%s",
      "tcpOptions": {"destinationPortRange": {"min": %s, "max": %s}}}' "$1" "$2" "$2"
  }
  oci network security-list update --security-list-id "$rules" --force \
    --ingress-security-rules "[$(port "Web, sent on to HTTPS" 80), $(port "Web, HTTPS" 443)]" >/dev/null
  subnet="$(value network subnet list -c "$tenancy" --vcn-id "$vcn" --lifecycle-state AVAILABLE \
    --query 'data[0].id')"
  if [ -z "$subnet" ]; then
    subnet="$(oci network subnet create -c "$tenancy" --vcn-id "$vcn" --display-name "$NAME" \
      --cidr-block 10.0.0.0/24 --dns-label web --wait-for-state AVAILABLE \
      --query 'data.id' --raw-output)"
  fi
  say "2/4  Network ready. Open to the internet: ports 80 and 443 only"

  server="$(value compute instance list -c "$tenancy" --display-name "$NAME" --all \
    --query 'data[?!starts_with("lifecycle-state", `"TERMINAT"`)].id | [0]')"
  if [ -z "$server" ]; then
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    cat >"$work/start.sh" <<START
#!/bin/bash
curl -fsSL --retry 20 --retry-all-errors "$SETUP" -o /root/setup.sh
bash /root/setup.sh >/var/log/dealskeptic-setup.log 2>&1
START
    zones="$(oci iam availability-domain list -c "$tenancy" --query 'join(`" "`, data[].name)' --raw-output)"
    # The Arm server is better. The older, smaller one is the free alternative when Arm is full.
    for shape in VM.Standard.A1.Flex VM.Standard.E2.1.Micro; do
      size=()
      [ "$shape" = VM.Standard.A1.Flex ] && size=(--shape-config '{"ocpus": 1, "memoryInGBs": 3}')
      image="$(value compute image list -c "$tenancy" --operating-system "Canonical Ubuntu" \
        --operating-system-version "24.04" --shape "$shape" --sort-by TIMECREATED \
        --sort-order DESC --query 'data[0].id')"
      [ -n "$image" ] || continue
      for zone in $zones; do
        say "3/4  Asking for a free server: $shape in $zone"
        if server="$(oci compute instance launch -c "$tenancy" --display-name "$NAME" \
          --availability-domain "$zone" --shape "$shape" "${size[@]}" --image-id "$image" \
          --subnet-id "$subnet" --assign-public-ip true --boot-volume-size-in-gbs 50 \
          --user-data-file "$work/start.sh" --wait-for-state RUNNING \
          --query 'data.id' --raw-output 2>"$work/error")"; then
          break 2
        fi
        server=""
        grep -m1 -oE '"message": ".*"' "$work/error" || tail -n 3 "$work/error"
      done
    done
  fi
  if [ -z "$server" ]; then
    say "Oracle has no free server left in $region at the moment. This is common and it passes."
    echo "Nothing is broken and nothing costs money. Paste the same line again in a few hours."
    exit 1
  fi

  ip="$(oci compute instance list-vnics --instance-id "$server" --query 'data[0]."public-ip"' --raw-output)"
  site="https://dealskeptic-${ip//./-}.sslip.io"
  say "4/4  The server is on. It now installs DealSkeptic, which takes 5 to 15 minutes."
  for _ in $(seq 1 90); do
    if curl -fs -m 5 "$site/healthz" >/dev/null 2>&1; then
      say "DONE. DealSkeptic is live at: $site"
      exit 0
    fi
    printf '.'
    sleep 10
  done
  say "Not answering yet. Open this address in a few minutes: $site"
}

# Read the whole script first, and give no command the chance to swallow the rest of it.
main </dev/null
