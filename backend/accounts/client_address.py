"""Identify clients only inside the explicitly trusted Render ingress boundary.

The public Render profile is reached through Cloudflare and Render's private
load balancers. Local/direct deployments must ignore all forwarded headers.
Missing or invalid edge metadata falls back to the connection peer; never
choose a user-supplied element of X-Forwarded-For.
"""
from ipaddress import ip_address, ip_network

from django.conf import settings


_RENDER_INGRESS_PEERS = tuple(map(ip_network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7",
    # Render's local ingress also connects over loopback in the live service.
    "127.0.0.1/32", "::1/128",
)))


def _address(value):
    if not isinstance(value, str) or len(value) > 64 or "%" in value:
        return None
    try:
        parsed = ip_address(value.strip())
    except ValueError:
        return None
    return getattr(parsed, "ipv4_mapped", None) or parsed


def get_client_address(request):
    """Shared by Axes and activation; does not rewrite the socket metadata."""
    peer = _address(request.META.get("REMOTE_ADDR"))
    if (
        getattr(settings, "TRUST_RENDER_EDGE_CLIENT_IP", False)
        and peer is not None
        and any(peer in network for network in _RENDER_INGRESS_PEERS)
    ):
        client = _address(request.META.get("HTTP_CF_CONNECTING_IP"))
        if (
            client is not None and client.is_global
            and not client.is_multicast and not client.is_reserved
        ):
            return str(client)
    return str(peer) if peer is not None else None
