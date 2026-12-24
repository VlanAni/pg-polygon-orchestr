from collections.abc import Mapping
import ipaddress
from typing import Any
import uuid

import docker.errors
from docker.models.networks import Network as DockerNetworkHandle

from ..common_interfaces import EntityRegistry

from ..common_types import (
    ConnectionInfo,
    EntityState,
    InfraType,
    SubnetConfig,
    SubnetInfo,
)

from ..common_types.subnet_desc import (
    AddressInUse,
    NetworkDoesNotHaveThisAddress,
    NoFreeAddressesInTheNetwork,
)

from ..docker_utils import docker_session
from ..exception import common_exceptions, docker_exceptions
from ..infra import Node, Network
from ..infra.network_manager import NetworkManager
from ..infra_configs import NetConfig


class DockerNetwork(Network):
    def __init__(
        self,
        name: str,
        config: NetConfig,
        session: docker_session.DockerClientSession,
        shared_node_registry: EntityRegistry,
        network_manager: NetworkManager,
        id: uuid.UUID | None = None,
    ) -> None:
        self.__inf_name = name
        self.__config = config
        self.__clsession = session
        self.__state = EntityState.NOT_DEPLOYED
        self.__dnet: DockerNetworkHandle | None = None
        self.__uuid: uuid.UUID = uuid.uuid4() if id is None else id
        self.__shared_nodes = shared_node_registry
        self.__network_manager = network_manager
        self.__subnet_configs: tuple[SubnetConfig, ...] = ()

    @property
    def inf_name(self) -> str:
        return self.__inf_name

    @property
    def type(self) -> InfraType:
        return InfraType.DOCKER

    @property
    def uuid(self) -> uuid.UUID:
        return self.__uuid

    @property
    def real_name(self) -> str:
        return str(self.__uuid)

    @property
    def state(self) -> EntityState:
        return self.__state

    def configure_deploy(
        self, *, subnet_configs: list[SubnetConfig] | None = None
    ) -> None:
        self._require_not_deployed()
        if subnet_configs is None:
            return
        if not isinstance(subnet_configs, list) or any(
            not isinstance(config, SubnetConfig) for config in subnet_configs
        ):
            raise TypeError("subnet_configs must be a list of SubnetConfig")
        if len({config.label for config in subnet_configs}) != len(subnet_configs):
            raise ValueError("subnet labels must be unique")
        self.__subnet_configs = tuple(subnet_configs)

    def deploy(self) -> None:
        self._require_not_deployed()
        if not self.__subnet_configs:
            raise docker_exceptions.DockerDeployError(
                "there are not any subnets to deploy"
            )

        try:
            network = self.__clsession.ask_to_create_network(
                name=self.real_name,
                config=self.__config,
                subnet_configs=list(self.__subnet_configs),
            )
        except docker_exceptions.ResourceCreationError as err:
            raise docker_exceptions.DockerDeployError(
                f"failed to create a docker network {self.inf_name}"
            ) from err

        self.__network_manager.register_network(self.uuid, self.__subnet_configs)
        self.__dnet = network
        self.__state = EntityState.DEPLOYED

    def undeploy(self) -> None:
        self.__delete_network(self.__require_deployed())
        self.__state = EntityState.NOT_DEPLOYED

    def remove(self) -> None:
        if self.state is EntityState.DEPLOYED:
            self.__delete_network(self.__require_deployed())
        else:
            self._require_not_deployed()
        self.__subnet_configs = ()
        self.__state = EntityState.REMOVED

    def subnets(self) -> list[SubnetInfo]:
        self.__require_deployed()
        return [
            SubnetInfo(label=config.label, subnet=config.subnet, gateway=config.gateway)
            for config in self.__subnet_configs
        ]

    def connect(
        self,
        node: Node | str,
        subnet_label: str,
        addr: str | ipaddress.IPv4Address | None = None,
    ) -> None:
        network = self.__require_deployed()
        obj_node = self.__resolve_node(node, docker_exceptions.ConnectToDockerNetError)
        if obj_node.state is not EntityState.DEPLOYED:
            raise docker_exceptions.ConnectToDockerNetError(
                f"the node {obj_node.inf_name} is not deployed"
            )

        try:
            address = ipaddress.IPv4Address(addr) if isinstance(addr, str) else addr
            allocated = self.__network_manager.allocate_address(
                self.uuid, obj_node.uuid, subnet_label, address
            )
        except (
            KeyError,
            ValueError,
            AddressInUse,
            NetworkDoesNotHaveThisAddress,
            NoFreeAddressesInTheNetwork,
        ) as err:
            raise docker_exceptions.ConnectToDockerNetError(
                f"failed to allocate an address for {obj_node.inf_name} in subnet {subnet_label}: {err}"
            ) from err

        try:
            network.connect(container=obj_node.real_name, ipv4_address=str(allocated))
        except Exception as err:
            self.__network_manager.release_address(self.uuid, obj_node.uuid)
            raise docker_exceptions.ConnectToDockerNetError(
                f"failed to connect the container {obj_node.inf_name} to the network {self.inf_name}"
            ) from err

    def disconnect(self, node: Node | str) -> None:
        network = self.__require_deployed()
        obj_node = self.__resolve_node(
            node, docker_exceptions.DisconnectFromDockerNetError
        )
        if self.__network_manager.connection(self.uuid, obj_node.uuid) is None:
            raise common_exceptions.AlreadyDisconnectedError(
                f"the node {obj_node.inf_name} is already disconnected"
            )

        try:
            network.disconnect(container=obj_node.real_name)
        except docker.errors.DockerException as err:
            raise docker_exceptions.DisconnectFromDockerNetError(
                f"failed to disconnect the container {obj_node.inf_name} from the network {self.inf_name}"
            ) from err

        self.__network_manager.release_address(self.uuid, obj_node.uuid)

    def get_node_connection_info(self, node: Node) -> ConnectionInfo:
        self.__require_deployed()
        obj_node = self.__resolve_node(node, docker_exceptions.GetContainerIpError)
        info = self.__network_manager.connection(self.uuid, obj_node.uuid)
        if info is None:
            raise docker_exceptions.GetContainerIpError(
                f"the node {obj_node.inf_name} is not connected"
            )
        return info

    def serialize(self) -> Mapping[str, Any]:
        if self.state is EntityState.REMOVED:
            raise common_exceptions.TryToSerializeRemovedEntity(
                f"the network {self.inf_name} is removed"
            )

        return {
            "type": self.type,
            "uuid": self.uuid,
            "name": self.inf_name,
            "state": self.state,
            "subnets_data": {
                config.label: {"subnet": config.subnet, "gateway": config.gateway}
                for config in self.__subnet_configs
            }
            or None,
            "conn_node_map": {
                str(node_id): info
                for node_id, info in self.__network_manager.connections(
                    self.uuid
                ).items()
            },
            "config": self.__config,
        }

    def __require_deployed(self) -> DockerNetworkHandle:
        if self.state is EntityState.REMOVED:
            raise common_exceptions.EntityIsRemovedException(
                f"the network {self.inf_name} is removed"
            )
        if self.__dnet is None:
            raise common_exceptions.EntityIsNotDeployed(
                f"the network {self.inf_name} is not deployed"
            )
        return self.__dnet

    def __delete_network(self, network: DockerNetworkHandle) -> None:
        try:
            network.remove()
        except docker.errors.NotFound:
            pass
        except docker.errors.DockerException as err:
            raise docker_exceptions.DockerClearError(
                f"cannot remove the network {self.inf_name}"
            ) from err

        self.__network_manager.unregister_network(self.uuid)
        self.__dnet = None

    def __resolve_node(self, node: Node | str, error: type[Exception]) -> Node:
        if isinstance(node, str):
            name = node
            entity = self.__shared_nodes.get_entity_by_name(node)
        else:
            name = node.inf_name
            entity = self.__shared_nodes.get_entity_by_id(node.uuid)

        if not isinstance(entity, Node) or entity.type is not InfraType.DOCKER:
            raise error(f"the node {name} is not known")
        return entity
