import ipaddress
from types import MappingProxyType
from typing import Any, Mapping

from ..infra_object_type import InfraObjectType

from . import step
from ..actions import net_action as na
from ..actions import action

from ...common_types import SubnetConfig


class NetStep(step.Step):

    def __init__(
        self,
        target_name: str,
        action: na.NetAction,
        node: str = "",
        subnet_configs: list[SubnetConfig] | None = None,
        subnet_label: str = "",
        addr: str | ipaddress.IPv4Address | None = None,
    ):
        self.__network_name = target_name
        self.__action: na.NetAction = action
        self.__args: dict[str, Any] = {}

        match action:

            case na.NetAction.CONFIGURE_DEPLOY:

                self.__args["subnet_configs"] = subnet_configs
                return

            case na.NetAction.CONNECT:

                if not node:
                    raise KeyError(
                        "node identifier must be non-null for CONNECT operation"
                    )

                if not subnet_label:
                    raise KeyError(
                        "subnet label must be non-null for CONNECT operation"
                    )

                self.__args["node"] = node
                self.__args["subnet_label"] = subnet_label
                self.__args["addr"] = addr

                return

            case na.NetAction.DISCONNECT:

                if not node:
                    raise KeyError(
                        "node identifier must be non-null for DISCONNECT operation"
                    )

                self.__args["node"] = node
                return

            case _:

                pass

    @property
    def action(self) -> action.Action:
        return self.__action

    @property
    def obj_type(self) -> InfraObjectType:
        return InfraObjectType.NETWORK

    @property
    def args(self) -> MappingProxyType[str, Any]:
        return MappingProxyType(self.__args)

    def serialize(self) -> Mapping[str, Any]:
        return {
            "type": self.obj_type,
            "action": self.action,
            "target_name": self.__network_name,
            "args": self.args,
        }
