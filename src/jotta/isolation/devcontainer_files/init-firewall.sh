#!/bin/sh
# Apply the restricted network of the Jotta devcontainer, then keep the container alive.
#
# With JOTTA_NETWORK=restricted, outbound traffic is allowed only to DNS and to the hosts in
# /etc/jotta/allowed-domains.txt, copied from .devcontainer/allowed-domains.txt when the image is built.
# Any other value leaves the network open. The rules need the NET_ADMIN and NET_RAW capabilities, which
# `jotta devcontainer init --network restricted` adds; the agent's user never has them.
set -eu

restrict() {
    domains=/etc/jotta/allowed-domains.txt
    ipset create jotta-allowed hash:net -exist
    ipset flush jotta-allowed
    for domain in $(sed 's/#.*//' "$domains" | tr -s ' \t' '\n' | sort -u); do
        for address in $(dig +short A "$domain" | grep -E '^[0-9.]+$' || true); do
            ipset add jotta-allowed "$address" -exist
        done
    done
    iptables -F OUTPUT
    iptables -A OUTPUT -o lo -j ACCEPT
    iptables -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
    iptables -A OUTPUT -p udp --dport 53 -j ACCEPT
    iptables -A OUTPUT -p tcp --dport 53 -j ACCEPT
    iptables -A OUTPUT -m set --match-set jotta-allowed dst -j ACCEPT
    iptables -P OUTPUT DROP
    ip6tables -P OUTPUT DROP 2>/dev/null || true
    echo "jotta devcontainer: network restricted to $(ipset list jotta-allowed | grep -c '^[0-9]') addresses"
}

if [ "${JOTTA_NETWORK:-open}" = "restricted" ]; then
    restrict
else
    echo "jotta devcontainer: network open"
fi

if [ "${1:-}" = "--then-sleep" ]; then
    exec sleep infinity
fi
