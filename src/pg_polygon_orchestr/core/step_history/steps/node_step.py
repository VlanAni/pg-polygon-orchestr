from types import MappingProxyType
from typing import Any, Mapping

from ..infra_object_type import InfraObjectType

from .step import Step
from ..actions import node_action as na
from ...mount import mount_config as bmc
from ...infra_configs import node_config as nc
from ..actions import action
from ...docker_utils import volume_mount_config as vmc
from ...common_types import exec_result as er


class NodeStep(Step):

    def __init__(
        self,
        node_name: str,
        action: na.NodeAction,
        bind_mount_configs: list[bmc.BindMountConfig] = [],
        volume_mount_configs: list[vmc.VolumeMountConfig] = [],
        timeout: int | None = None,
        new_config: nc.NodeConfig | None = None,
        command: str = "",
        user: str = "",
        environment: dict[str, str] | None = None,
        workdir: str | None = None,
        exec_result: er.ExecResult | None = None,
    ):
        self.__node_name = node_name
        self.__action = action

        self.__args: dict[str, Any] = {}

        match action:

            case na.NodeAction.CONFIGURE_DEPLOY:

                self.__args["bind_mount_configs"] = bind_mount_configs
                self.__args["volume_mount_configs"] = volume_mount_configs

            case na.NodeAction.UPDATE:

                if not new_config:
                    raise KeyError("new_config must be specified to update")

                self.__args["new_config"] = new_config

            case na.NodeAction.EXEC:

                if not command:
                    raise KeyError("command must be specified to execute")

                if exec_result is None:
                    raise KeyError(
                        "exec step must contain exit code and stdout & stderr log"
                    )

                self.__args["command"] = command
                self.__args["user"] = user
                self.__args["environment"] = environment
                self.__args["workdir"] = workdir

                self.__exec_result: er.ExecResult = exec_result

            case na.NodeAction.STOP:

                self.__args["timeout"] = timeout

            case _:
                pass

    @property
    def action(self) -> action.Action:
        return self.__action

    @property
    def obj_type(self) -> InfraObjectType:
        return InfraObjectType.NODE

    @property
    def args(self) -> MappingProxyType[str, Any]:
        return MappingProxyType(self.__args)

    @property
    def exec_result(self) -> er.ExecResult | None:
        if self.action != na.NodeAction.EXEC:
            return None

        return self.__exec_result

    def serialize(self) -> Mapping[str, Any]:
        return {
            "type": self.obj_type,
            "action": self.action,
            "node_name": self.__node_name,
            "args": self.args,
            "exec_result": self.exec_result,
        }
