#!/usr/bin/env bash
# One verified https request made by a Linux bundle inside each distribution's
# container (ADR-0040, amendment): a program that starts everywhere may still
# trust no site, looking for certificates where only its build system has them.
#
#   tools/https_in_distros.sh FOLDER PROGRAM [ARGS...] -- PATTERN
#
# FOLDER is mounted at /b, PROGRAM is its path in there. A container passes when
# the output matches PATTERN and names no failed verification. The CA
# certificates are the distribution's own package's; SSL_CERT_FILE is not set.
set -euo pipefail
folder="$(realpath "$1")"; shift
command=(); while [ "$1" != -- ]; do command+=("$1"); shift; done
pattern="$2"
fail=0
# What is worth another try, and nothing else: the network, or apt's mirrors
no_certificates="ca-certificates could not be installed"
network="timed out|Connection (reset|refused|aborted)|closed connection|IncompleteRead"
network+="|Network is unreachable|No route to host|name resolution|$no_certificates"
for image in debian:trixie ubuntu:24.04 fedora:latest archlinux:latest opensuse/tumbleweed:latest; do
  pulled=""
  for candidate in "$image" "public.ecr.aws/docker/library/$image"; do
    if docker pull -q "$candidate" > /dev/null; then pulled="$candidate"; break; fi
  done
  if [ -z "$pulled" ]; then echo "::error::no registry gave $image"; fail=1; continue; fi
  # A network that fails for a moment is tried again, saying why: a release must
  # not stop on it. Any TLS error is the fault looked for: final, as is anything
  # not known to be the network.
  ok=""
  for round in 1 2 3; do
    [ "$round" = 1 ] || sleep "${PAUSE:-20}"
    said="$(docker run --rm -v "$folder:/b:ro" -w /tmp "$pulled" sh -c '
      if command -v apt-get > /dev/null; then
        { apt-get update -q && apt-get install -y -q --no-install-recommends ca-certificates; } \
          > /dev/null 2>&1 || { echo "$0"; exit 1; }
      fi
      "$@" 2>&1' "$no_certificates" "${command[@]}" || true)"
    if grep -qE "SSL|TLS|CERTIFICATE" <<< "$said"; then break; fi
    if grep -qE "$pattern" <<< "$said"; then ok=1; break; fi
    if ! grep -qE "$network" <<< "$said"; then break; fi
    echo "HTTPS $image: attempt $round of 3, the network: $(tail -1 <<< "$said" | cut -c1-200)"
  done
  if [ -n "$ok" ]; then
    echo "HTTPS $image: ok"
  else
    echo "::error::no verified https request on $image: $(tail -3 <<< "$said" | cut -c1-400)"; fail=1
  fi
done
exit "$fail"
