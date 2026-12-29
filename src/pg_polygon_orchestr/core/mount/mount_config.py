from dataclasses import dataclass

from ..serializable import Serializable

from . import mount, docker_mount_options


@dataclass(frozen=True)
class BindMountConfig(Serializable):
    host_mnt: mount.BindMount
    dst: str
    dock_mnt_opts: docker_mount_options.DockerBindMountOpts = (
        docker_mount_options.DockerBindMountOpts()
    )
