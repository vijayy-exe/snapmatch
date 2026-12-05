#!/bin/sh
# Tells DuckDNS this VM's current IP. Run from cron every 5 minutes; Oracle's
# public IP for an Always Free instance normally does not change, but this
# keeps the record correct if it ever does (e.g. after recreating the instance).
#
# Usage: duckdns-update.sh <subdomain> <token>
# Get the token from https://www.duckdns.org after creating the subdomain.

set -eu
SUBDOMAIN="${1:?usage: duckdns-update.sh <subdomain> <token>}"
TOKEN="${2:?usage: duckdns-update.sh <subdomain> <token>}"

RESPONSE=$(curl -fsS "https://www.duckdns.org/update?domains=${SUBDOMAIN}&token=${TOKEN}&ip=")
echo "$(date -u '+%Y-%m-%d %H:%M:%S') duckdns update for ${SUBDOMAIN}: ${RESPONSE}"
