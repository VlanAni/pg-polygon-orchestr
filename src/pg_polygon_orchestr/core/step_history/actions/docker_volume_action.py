from .action import Action


class DockerVolumeAction(Action):
    DEPLOY = 1
    UNDEPLOY = 2
    REMOVE = 3
