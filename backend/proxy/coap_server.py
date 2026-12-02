"""coap side of the telemetry: POST /samples and /metrics on udp 5683."""

import socket
import sys

import aiocoap
import aiocoap.resource as resource

from backend.common.contract import ContractError
from backend.proxy.service import Proxy


BLOCK_SIZE = 1024  # aiocoap's default block size; payloads above it are split (block-wise transfer)
BLOCK1_OPTION_LEN = 3  # block1 option: 1 byte header + up to 2 bytes value


def coap_wire_size(payload_len: int, token_len: int, options_len: int) -> int:
    """bytes the request takes on the wire, summed over all its blocks (uplink only).
    each message: 4 byte fixed header + token + options + 0xff marker + payload."""
    if payload_len <= BLOCK_SIZE:
        return 4 + token_len + options_len + (1 + payload_len if payload_len else 0)
    blocks = -(-payload_len // BLOCK_SIZE)  # ceiling division
    return blocks * (4 + token_len + options_len + BLOCK1_OPTION_LEN + 1) + payload_len


class TelemetryResource(resource.Resource):
    def __init__(self, kind: str, proxy: Proxy):
        super().__init__()
        self.kind = kind
        self.proxy = proxy

    async def render_post(self, request: aiocoap.Message) -> aiocoap.Message:
        # the server hands us the reassembled request, so the size is computed, not measured
        wire = coap_wire_size(len(request.payload), len(request.token), len(request.opt.encode()))
        try:
            self.proxy.on_telemetry(self.kind, request.payload, protocol="coap", wire_bytes=wire)
        except ContractError as e:
            return aiocoap.Message(code=aiocoap.BAD_REQUEST, payload=str(e).encode())
        return aiocoap.Message(code=aiocoap.CHANGED)


def lan_ip() -> str | None:
    """the address other machines (the esp32) reach this laptop on. connecting a udp socket
    sends nothing; it only makes the os pick the outgoing interface."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # reserved test address, never contacted
            return s.getsockname()[0]
    except OSError:
        return None


def bind_addresses(host: str, windows: bool, lan_ip: str | None) -> list[str]:
    """aiocoap's windows transport can't bind 0.0.0.0, so there we bind localhost and the lan ip."""
    if host not in ("0.0.0.0", "::", "") or not windows:
        return [host]
    return ["127.0.0.1"] + ([lan_ip] if lan_ip and lan_ip != "127.0.0.1" else [])


class CoapServers:
    """one aiocoap context per bound address, shut down together."""

    def __init__(self, contexts: list[aiocoap.Context], addresses: list[str]):
        self.contexts = contexts
        self.addresses = addresses

    async def shutdown(self) -> None:
        for ctx in self.contexts:
            await ctx.shutdown()


async def start_coap(proxy: Proxy, host: str = "0.0.0.0", port: int = 5683) -> CoapServers:
    site = resource.Site()
    site.add_resource(["samples"], TelemetryResource("samples", proxy))
    site.add_resource(["metrics"], TelemetryResource("metrics", proxy))
    addresses = bind_addresses(host, windows=sys.platform == "win32", lan_ip=lan_ip())
    contexts = [await aiocoap.Context.create_server_context(site, bind=(a, port)) for a in addresses]
    return CoapServers(contexts, addresses)
