from abc import abstractmethod

from .infra_object import InfraObject

from ..common_types import InfraType, EntityState
from ..serializable import Serializable
from ..exception import common_exceptions


class Entity(Serializable, InfraObject):

    def configure_deploy(self) -> None:
        """Set backend-specific deployment options before deploy()."""
        self._require_not_deployed()

    @abstractmethod
    def deploy(self) -> None:
        pass

    @abstractmethod
    def undeploy(self):
        pass

    @abstractmethod
    def remove(self):
        pass

    @property
    @abstractmethod
    def type(self) -> InfraType:
        pass

    @property
    @abstractmethod
    def inf_name(self) -> str:
        pass

    @property
    @abstractmethod
    def real_name(self) -> str:
        pass

    @property
    @abstractmethod
    def state(self) -> EntityState:
        pass

    def _require_not_deployed(self) -> None:
        if self.state is EntityState.REMOVED:
            raise common_exceptions.EntityIsRemovedException(
                f"the entity {self.inf_name} is removed"
            )
        if self.state is EntityState.DEPLOYED:
            raise common_exceptions.EntityIsAlreadyDeployed(
                f"the entity {self.inf_name} is already deployed"
            )
