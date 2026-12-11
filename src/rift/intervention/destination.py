"""Destination resolution and validation for tc probes.

The destination IP of a probe is never hard-coded.  It comes from an explicit
``ServiceResolver`` (service name -> container/pod IP) and is then checked by
``DestinationPolicy``, which rejects:

* empty / unparsable values
* the unspecified address (0.0.0.0)
* loopback addresses
* multicast / link-local / reserved / broadcast addresses
* the source's own address(es)
* anything that is not IPv4 (IPv6 is unsupported until explicitly added)
* addresses outside the allow-listed testbed subnet(s); with NO allow-listed
  subnet configured every address is rejected (fail closed)
"""
from __future__ import annotations

import ipaddress
from typing import Dict, Iterable, List, Optional, Protocol, Sequence

from src.rift.intervention.command_runner import CommandRunner


class DestinationError(ValueError):
    """Destination IP failed validation or could not be resolved."""


class ServiceResolver(Protocol):
    def resolve(self, service: str) -> str: ...


class StaticMapResolver:
    """Explicit mapping service -> IP supplied by the testbed configuration."""

    def __init__(self, mapping: Dict[str, str]):
        self._m = dict(mapping)

    def resolve(self, service: str) -> str:
        try:
            return self._m[service]
        except KeyError:
            raise DestinationError(f"no address configured for service {service!r}") from None


class ContainerRuntimeResolver:
    """Resolve a container name to its IP via ``podman|docker inspect``."""

    _FMT = "{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}"

    def __init__(self, runner: CommandRunner, tool: str = "podman", name_prefix: str = "rift-"):
        if tool not in ("podman", "docker"):
            raise ValueError("tool must be 'podman' or 'docker'")
        self._run, self._tool, self._prefix = runner, tool, name_prefix

    def resolve(self, service: str) -> str:
        res = self._run([self._tool, "inspect", "-f", self._FMT, f"{self._prefix}{service}"], 10.0)
        if res.returncode != 0:
            raise DestinationError(
                f"{self._tool} inspect failed for {service!r}: {res.stderr.strip()}"
            )
        ips = [p for p in res.stdout.split() if p]
        if len(ips) != 1:
            raise DestinationError(
                f"expected exactly one IP for {service!r}, got {ips!r}"
            )
        return ips[0]


class DestinationPolicy:
    def __init__(self, allowed_subnets: Sequence[str]):
        nets: List[ipaddress.IPv4Network] = []
        for s in allowed_subnets:
            net = ipaddress.ip_network(s, strict=False)
            if net.version != 4:
                raise ValueError(f"allowed subnet {s!r} is not IPv4")
            nets.append(net)
        self.allowed_subnets = tuple(nets)

    def validate(
        self,
        destination_ip: Optional[str],
        source_addresses: Iterable[str] = (),
    ) -> str:
        """Return the normalised destination or raise DestinationError."""
        if destination_ip is None or not str(destination_ip).strip():
            raise DestinationError("destination IP is empty")
        raw = str(destination_ip).strip()
        try:
            addr = ipaddress.ip_address(raw)
        except ValueError:
            raise DestinationError(f"destination {raw!r} is not an IP address") from None
        if addr.version != 4:
            raise DestinationError(f"destination {raw} is not IPv4 (IPv6 unsupported)")
        if addr.is_unspecified:
            raise DestinationError("destination is the unspecified address 0.0.0.0")
        if addr.is_loopback:
            raise DestinationError(f"destination {raw} is loopback")
        if addr.is_multicast or addr.is_link_local or addr.is_reserved or raw == "255.255.255.255":
            raise DestinationError(f"destination {raw} is multicast/link-local/reserved/broadcast")
        for s in source_addresses:
            try:
                own = ipaddress.ip_address(str(s).split("/")[0])
            except ValueError:
                continue
            if own == addr:
                raise DestinationError(f"destination {raw} is the source's own address")
        if not self.allowed_subnets:
            raise DestinationError("no allow-listed subnet configured (fail closed)")
        if not any(addr in n for n in self.allowed_subnets):
            raise DestinationError(
                f"destination {raw} outside allow-listed subnet(s) "
                f"{[str(n) for n in self.allowed_subnets]}"
            )
        return str(addr)
