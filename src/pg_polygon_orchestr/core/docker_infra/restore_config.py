from ..backup.entities import BindMountRecord, NetworkConfigRecord, NodeConfigRecord
from ..infra_configs import (
    DeviceRateLimit,
    DockerNetworkConfigOptions,
    DockerNodeConfigOptions,
    NetConfig,
    NodeConfig,
)
from ..mount import BindMount, BindMountConfig, DockerBindMountOpts


def node_config(record: NodeConfigRecord) -> NodeConfig:
    options = record.docker_params
    parameters = options.model_dump(exclude={"device_read_bps", "device_write_bps"})
    for key, limits in (
        ("device_read_bps", options.device_read_bps),
        ("device_write_bps", options.device_write_bps),
    ):
        if limits is not None:
            parameters[key] = [
                DeviceRateLimit(**limit.model_dump()) for limit in limits
            ]
    return NodeConfig(
        base_image=record.base_image,
        cpu_limit=record.cpu_limit,
        mem_limit=record.mem_limit,
        docker_params=DockerNodeConfigOptions(**parameters),
    )


def network_config(record: NetworkConfigRecord) -> NetConfig:
    return NetConfig(
        DockerNetworkConfigOptions(**record.docker_net_options.model_dump())
    )


def bind_mount(record: BindMountRecord) -> BindMountConfig:
    return BindMountConfig(
        host_mnt=BindMount(record.host_mnt.src),
        dst=record.dst,
        dock_mnt_opts=DockerBindMountOpts(ro=record.dock_mnt_opts.ro),
    )
