from types import MappingProxyType
import typing

from ..actions import action
from .. import infra_object_type as iot

from . import step
from ..actions import docker_deployer_action as dda

from ... import common_interfaces as commonint
from ... import infra_configs as iconf


class DockerDeployerStep(step.Step):

    def __init__(
        self,
        action: dda.DockerDeployerAction,
        snapshot_name: str = "",
        online: bool = False,
        timeoout_to_stop: int | None = None,
        name: str = "",
        config: commonint.Config | None = None,
    ):
        self.__action: dda.DockerDeployerAction = action

        self.__args: dict[str, typing.Any] = {}

        match action:

            case dda.DockerDeployerAction.MAKE_SNAPSHOT:

                self.__args["snapshot_name"] = snapshot_name
                self.__args["online"] = online
                self.__args["timeout_to_stop"] = timeoout_to_stop

                return

            case dda.DockerDeployerAction.NETWORK_FROM_CONFIG:

                if not config:
                    raise KeyError(f"config must be non-null")

                if not name:
                    raise KeyError(f"the name of the network must be non-null")

                if not isinstance(config, iconf.NetConfig):
                    raise KeyError(
                        f"config must be of the type {type(iconf.NetConfig)}"
                    )

                self.__args["name"] = name
                self.__args["config"] = config

                return

            case dda.DockerDeployerAction.NODE_FROM_CONFIG:

                if not config:
                    raise KeyError(f"config must be non-null")

                if not name:
                    raise KeyError(f"the name of the network must be non-null")

                if not isinstance(config, iconf.NodeConfig):
                    raise KeyError(
                        f"config must be of the type {type(iconf.NodeConfig)}"
                    )

                self.__args["name"] = name
                self.__args["config"] = config

                return

            case dda.DockerDeployerAction.ADD_DOCKER_VOLUME:

                if not name:
                    raise KeyError(f"the name of the network must be non-null")

                self.__args["name"] = name

                return

            case _:

                pass

    @property
    def action(self) -> action.Action:
        return self.__action

    @property
    def obj_type(self) -> iot.InfraObjectType:
        return iot.InfraObjectType.DEPLOYER

    @property
    def args(self) -> MappingProxyType[str, typing.Any]:
        return MappingProxyType(self.__args)

    def serialize(self) -> typing.Mapping[str, typing.Any]:
        return {
            "type": self.obj_type,
            "action": self.action,
            "args": self.args,
        }
