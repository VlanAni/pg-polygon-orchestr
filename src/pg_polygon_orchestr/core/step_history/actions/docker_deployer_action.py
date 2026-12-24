from .action import Action


class DockerDeployerAction(Action):
    NODE_FROM_CONFIG = 1
    NETWORK_FROM_CONFIG = 2
    ADD_DOCKER_VOLUME = 3
    DESTROY_INFRA = 4
    MAKE_SNAPSHOT = 5
