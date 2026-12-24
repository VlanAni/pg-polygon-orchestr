from .action import Action


class NetAction(Action):
    CONFIGURE_DEPLOY = 0
    DEPLOY = 1
    UNDEPLOY = 2
    REMOVE = 3
    CONNECT = 4
    DISCONNECT = 5
