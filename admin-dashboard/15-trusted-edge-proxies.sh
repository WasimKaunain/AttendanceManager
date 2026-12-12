#!/bin/sh
set -eu

OUT="/etc/nginx/conf.d/trusted-edge-proxies.inc"
: > "$OUT"

if [ -n "${NGINX_TRUSTED_EDGE_PROXY_CIDRS:-}" ]; then
    OLD_IFS="$IFS"
    IFS=','
    for raw in $NGINX_TRUSTED_EDGE_PROXY_CIDRS; do
        cidr="$(printf '%s' "$raw" | tr -d '[:space:]')"
        [ -z "$cidr" ] && continue
        case "$cidr" in
            *[!0-9a-fA-F:./]*)
                echo "Ignoring invalid CIDR in NGINX_TRUSTED_EDGE_PROXY_CIDRS: $cidr" >&2
                continue
                ;;
        esac
        printf '%s 1;\n' "$cidr" >> "$OUT"
    done
    IFS="$OLD_IFS"
fi
