from collections.abc import Sequence
from ipaddress import IPv4Address
from uuid import UUID

from ..common_types import ConnectionInfo, SubnetConfig, SubnetDesc


class NetworkManager:
    """Keep the address allocations for one deployer."""

    def __init__(self) -> None:
        self.__subnets: dict[UUID, dict[str, SubnetDesc]] = {}
        self.__connections: dict[UUID, dict[UUID, ConnectionInfo]] = {}

    def register_network(
        self, network_id: UUID, subnets: Sequence[SubnetConfig]
    ) -> None:
        self.__subnets[network_id] = {
            subnet.label: SubnetDesc(config=subnet) for subnet in subnets
        }
        self.__connections[network_id] = {}

    def unregister_network(self, network_id: UUID) -> None:
        del self.__connections[network_id]
        del self.__subnets[network_id]

    def allocate_address(
        self,
        network_id: UUID,
        node_id: UUID,
        subnet_label: str,
        addr: IPv4Address | None,
    ) -> IPv4Address:
        connections = self.__connections[network_id]
        if node_id in connections:
            raise ValueError(f"node {node_id} is already connected")

        subnet = self.__subnets[network_id][subnet_label]
        allocated = subnet.allocate_address(addr)
        connections[node_id] = ConnectionInfo(subnet_label=subnet_label, addr=allocated)
        return allocated

    def connection(self, network_id: UUID, node_id: UUID) -> ConnectionInfo | None:
        return self.__connections[network_id].get(node_id)

    def connections(self, network_id: UUID) -> dict[UUID, ConnectionInfo]:
        return self.__connections.get(network_id, {}).copy()

    def release_address(self, network_id: UUID, node_id: UUID) -> None:
        info = self.__connections[network_id].pop(node_id, None)
        if info is not None:
            self.__subnets[network_id][info.subnet_label].free_address(info.addr)

    def release_node(self, node_id: UUID) -> None:
        for network_id in self.__connections:
            self.release_address(network_id, node_id)
