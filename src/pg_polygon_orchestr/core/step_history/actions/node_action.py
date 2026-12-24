from .action import Action


class NodeAction(Action):
    CONFIGURE_DEPLOY = 1
    START = 2
    STOP = 3
    EXEC = 4
    UPDATE = 5
    REMOVE = 6
    UNDEPLOY = 7
    DEPLOY = 8
