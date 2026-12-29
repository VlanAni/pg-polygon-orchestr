from dataclasses import dataclass

from ..common_interfaces import Config
from .docker_node_spec_options import DockerNodeConfigOptions


@dataclass
class NodeConfig(Config):
    base_image: str
    cpu_limit: int | None = None
    mem_limit: str | None = None
    docker_params: DockerNodeConfigOptions = DockerNodeConfigOptions()
