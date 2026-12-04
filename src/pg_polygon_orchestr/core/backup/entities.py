from enum import Enum
from ipaddress import IPv4Address, IPv4Network
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from ..serializable import Serializable


class Record(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    @model_validator(mode="before")
    @classmethod
    def from_domain(cls, value):
        if isinstance(value, Serializable):
            return value.serialize()
        return value


def enum_name(value: Enum | str) -> str:
    return value.name if isinstance(value, Enum) else value


Backend = Annotated[str, BeforeValidator(enum_name)]
State = Annotated[Literal["DEPLOYED", "NOT_DEPLOYED"], BeforeValidator(enum_name)]


class Manifest(Record):
    type: Backend
    uuid: UUID
    nodes: list[UUID]
    networks: list[UUID]
    volumes: list[UUID] = Field(default_factory=list)


class EntityRecord(Record):
    uuid: UUID
    name: str
    state: State


class DockerVolumeRecord(EntityRecord):
    type: Literal["DOCKER"] = "DOCKER"


class VolumeMountRecord(Record):
    volume: UUID
    dst: str
    no_copy: bool = False
    ro: bool = False
    subpath: str | None = None


class HostMount(Record):
    src: str


class BindOptions(Record):
    ro: bool = False


class BindMountRecord(Record):
    host_mnt: HostMount
    dst: str
    dock_mnt_opts: BindOptions = Field(default_factory=BindOptions)


class DeviceRate(Record):
    device_path: str
    rate_bytes_per_sec: int = Field(gt=0)


class DockerNodeOptions(Record):
    cap_add: list[str] | None = None
    cap_drop: list[str] | None = None
    environment: dict[str, str] | None = None
    detach_from_default_bridge: bool = False
    sysctls: dict[str, str] | None = None
    device_write_bps: list[DeviceRate] | None = None
    device_read_bps: list[DeviceRate] | None = None
    entrypoint: str | list[str] | None = None
    command: str | list[str] | None = None
    privileged: bool = False
    hostname: str | None = None
    workdir: str | None = None
    keep_image_command: bool = False


class NodeConfigRecord(Record):
    base_image: str
    cpu_limit: int | None = None
    mem_limit: str | None = None
    docker_params: DockerNodeOptions = Field(default_factory=DockerNodeOptions)


class NodeRecord(EntityRecord):
    type: Backend
    config: NodeConfigRecord
    bind_mount_configs: list[BindMountRecord] = Field(default_factory=list)
    volume_mount_configs: list[VolumeMountRecord] = Field(default_factory=list)


class DockerNetworkOptions(Record):
    internal: bool = False
    driver: str = "bridge"


class NetworkConfigRecord(Record):
    docker_net_options: DockerNetworkOptions = Field(
        default_factory=DockerNetworkOptions
    )


class SubnetRecord(Record):
    subnet: IPv4Network
    gateway: IPv4Address


class ConnectionRecord(Record):
    subnet_label: str
    addr: IPv4Address


class NetworkRecord(EntityRecord):
    type: Backend
    config: NetworkConfigRecord
    subnets_data: dict[str, SubnetRecord] | None = None
    conn_node_map: dict[UUID, ConnectionRecord] = Field(default_factory=dict)
