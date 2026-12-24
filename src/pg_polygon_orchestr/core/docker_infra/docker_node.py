from typing import Any, Mapping

import docker
import docker.errors
import docker.models.images as dockerapi_images
import docker.models.containers as dockerapi_containers
import docker.types as dockerapi_types
import time
import uuid

from ..infra_configs import NodeConfig
from ..infra import Node
from ..exception import docker_exceptions, common_exceptions
from ..docker_utils import docker_session
from ..common_types import (
    InfraType,
    EntityState,
    ExecResult,
)

from ..infra.network_manager import NetworkManager
from ..docker_utils import volume_mount_config as vmc
from ..mount import BindMountConfig


class DockerNode(Node):
    def __init__(
        self,
        name: str,
        config: NodeConfig,
        session: docker_session.DockerClientSession,
        network_manager: NetworkManager,
        id: uuid.UUID | None = None,
    ) -> None:

        self.__inf_name = name
        self.__config = config
        self.__uuid: uuid.UUID = uuid.uuid4() if id is None else id
        self.__state: EntityState = EntityState.NOT_DEPLOYED

        self.__clsession: docker_session.DockerClientSession = session
        self.__ditag: str = ""
        self.__dimg: dockerapi_images.Image | None = None
        self.__dcont: dockerapi_containers.Container | None = None

        self.__bind_mount_configs: list[BindMountConfig] = []
        self.__volume_mount_configs: list[vmc.VolumeMountConfig] = []
        self.__network_manager = network_manager

    # ----- Интерфейсные методы

    def configure_deploy(
        self,
        *,
        bind_mount_configs: list[BindMountConfig] | None = None,
        volume_mount_configs: list[vmc.VolumeMountConfig] | None = None,
    ) -> None:
        self._require_not_deployed()
        if bind_mount_configs is not None and (
            not isinstance(bind_mount_configs, list)
            or any(
                not isinstance(config, BindMountConfig) for config in bind_mount_configs
            )
        ):
            raise docker_exceptions.DockerDeployError(
                "bind_mount_configs must be a list of BindMountConfig"
            )
        if volume_mount_configs is not None and (
            not isinstance(volume_mount_configs, list)
            or any(
                not isinstance(config, vmc.VolumeMountConfig)
                for config in volume_mount_configs
            )
        ):
            raise docker_exceptions.DockerDeployError(
                "volume_mount_configs must be a list of VolumeMountConfig"
            )

        if bind_mount_configs is not None:
            self.__bind_mount_configs = bind_mount_configs.copy()
        if volume_mount_configs is not None:
            self.__volume_mount_configs = volume_mount_configs.copy()

    def deploy(self) -> None:
        self._require_not_deployed()
        self.__deploy()

    def undeploy(self) -> None:
        if self.state is EntityState.REMOVED:
            self._require_not_deployed()
        if self.state is EntityState.NOT_DEPLOYED and self.__dimg is None:
            raise common_exceptions.EntityIsNotDeployed(
                f"the node {self.inf_name} is not deployed"
            )
        self.__delete_resources(force=False)

    def start(self) -> None:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.EntityIsRemovedException(
                f"the node {self.__inf_name} is removed"
            )

        if self.__is_state_as_required(required=EntityState.NOT_DEPLOYED):
            raise common_exceptions.EntityIsNotDeployed(
                f"the node {self.__inf_name} is not deployed"
            )

        self.__start()

    def stop(self, timeout: int | None = 0) -> None:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.EntityIsRemovedException(
                f"the node {self.__inf_name} is removed"
            )

        if self.__is_state_as_required(required=EntityState.NOT_DEPLOYED):
            raise common_exceptions.EntityIsNotDeployed(
                f"the node {self.__inf_name} is not deployed"
            )

        self.__stop(timeout=timeout)

    def exec(
        self,
        command: str,
        *,
        user: str = "",
        environment: dict[str, str] | None = None,
        workdir: str | None = None,
    ) -> ExecResult:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.EntityIsRemovedException(
                f"the node {self.__inf_name} is removed"
            )

        if self.__is_state_as_required(required=EntityState.NOT_DEPLOYED):
            raise common_exceptions.EntityIsNotDeployed(
                f"the node {self.__inf_name} is not deployed"
            )

        return self.__exec(
            command=command, user=user, environment=environment, workdir=workdir
        )

    def update(self, new_config: NodeConfig) -> None:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.EntityIsRemovedException(
                f"the node {self.__inf_name} is removed"
            )

        self.__update(new_config=new_config)

    def remove(self) -> None:
        if self.state is EntityState.REMOVED:
            self._require_not_deployed()

        self.__delete_resources(force=True)
        self.__bind_mount_configs.clear()
        self.__volume_mount_configs.clear()
        self.__state = EntityState.REMOVED

    @property
    def type(self) -> InfraType:
        return InfraType.DOCKER

    @property
    def inf_name(self) -> str:
        return self.__inf_name

    @property
    def uuid(self) -> uuid.UUID:
        return self.__uuid

    def serialize(self) -> Mapping[str, Any]:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.TryToSerializeRemovedEntity(
                f"the node {self.__inf_name} is removed"
            )

        return {
            "type": InfraType.DOCKER,
            "uuid": self.__uuid,
            "name": self.__inf_name,
            "state": self.__state,
            "bind_mount_configs": self.__bind_mount_configs.copy(),
            "volume_mount_configs": [
                mount
                for mount in self.__volume_mount_configs
                if mount.volume.state is EntityState.DEPLOYED
                or (
                    self.state is EntityState.NOT_DEPLOYED
                    and mount.volume.state is EntityState.NOT_DEPLOYED
                )
            ],
            "config": self.__config,
        }

    @property
    def real_name(self) -> str:
        return str(self.__uuid)

    @property
    def state(self) -> EntityState:
        return self.__state

    # ------ приватные коллбеки

    def __deploy(self) -> None:
        docker_mounts = [
            dockerapi_types.Mount(
                target=mount.dst,
                source=mount.host_mnt.src,
                type="bind",
                read_only=mount.dock_mnt_opts.ro,
            )
            for mount in self.__bind_mount_configs
        ]
        docker_mounts.extend(
            dockerapi_types.Mount(
                target=mount.dst,
                source=mount.volume.real_name,
                type="volume",
                read_only=mount.ro,
                no_copy=mount.no_copy,
                subpath=mount.subpath,
            )
            for mount in self.__volume_mount_configs
        )

        built_image = self.__dimg is None
        if built_image:
            image_tag = f"{self.uuid}:v0"
            try:
                self.__dimg = self.__clsession.ask_to_build_image(
                    config=self.__config, image_tag=image_tag
                )
            except (
                docker_exceptions.ImageBuildError,
                docker_exceptions.ResourceCreationError,
            ) as err:
                raise docker_exceptions.DockerDeployError(
                    f"failed to build a docker image for {self.inf_name}"
                ) from err
            self.__ditag = image_tag

        assert self.__dimg is not None
        try:
            self.__dcont = self.__clsession.ask_to_create_a_container(
                image=self.__dimg,
                config=self.__config,
                name=self.real_name,
                mounts=docker_mounts,
            )
        except docker_exceptions.ResourceCreationError as err:
            if built_image:
                try:
                    self.__clsession.ask_to_delete_image(image=self.__ditag)
                except docker_exceptions.FailedToDeleteAnImage as cleanup_err:
                    err.add_note(
                        f"failed to clean up image {self.__ditag}: {cleanup_err}"
                    )
                else:
                    self.__ditag = ""
                    self.__dimg = None

            raise docker_exceptions.DockerDeployError(
                f"failed to create a docker container for the node {self.inf_name}"
            ) from err

        self.__state = EntityState.DEPLOYED

    def __delete_resources(self, *, force: bool) -> None:
        if self.__dcont is not None:
            try:
                self.__dcont.remove(force=force)
            except docker.errors.NotFound:
                pass
            except docker.errors.DockerException as err:
                raise docker_exceptions.DockerClearError(
                    f"failed to remove the container for {self.inf_name}"
                ) from err

            self.__network_manager.release_node(self.uuid)
            self.__dcont = None
            self.__state = EntityState.NOT_DEPLOYED

        if self.__ditag:
            try:
                self.__clsession.ask_to_delete_image(image=self.__ditag)
            except docker_exceptions.FailedToDeleteAnImage as err:
                raise docker_exceptions.DockerClearError(
                    f"failed to remove image {self.__ditag} for {self.inf_name}"
                ) from err
            self.__ditag = ""
            self.__dimg = None

    def __start(self) -> None:
        try:
            self.__dcont.reload()  # type: ignore

            if self.__dcont.status == "running":  # type: ignore
                raise docker_exceptions.ContainerAlreadyRunning(
                    f"the node {self.__inf_name} already running with its container"
                )

            self.__dcont.start()  # type: ignore
        except docker.errors.APIError as err:
            raise docker_exceptions.DockerContStartError(
                f"failed to start the container {self.__dcont.name}: {err}"  # type: ignore
            ) from err

    def __stop(self, timeout: int) -> None:
        try:
            self.__dcont.reload()  # type: ignore

            if self.__dcont.status != "running":  # type: ignore
                raise docker_exceptions.ContainerAlreadyStopped(
                    f"the node {self.__inf_name} is already stopped"
                )

            self.__dcont.stop(timeout=timeout)  # type: ignore
        except docker.errors.APIError as err:
            raise docker_exceptions.DockerContStopError(
                f"cannot stop the container {self.__dcont.name}: {err}"  # type: ignore
            ) from err

    def __exec(
        self,
        command: str,
        *,
        user: str,
        environment: dict[str, str] | None,
        workdir: str | None,
    ) -> ExecResult:
        container = self.__dcont
        assert container is not None
        try:
            container.reload()

            if container.status != "running":
                raise docker_exceptions.ExecOnContainerError(
                    f"the node {self.__inf_name} is stopped"
                )

            start = time.perf_counter_ns()
            result = container.exec_run(
                ["sh", "-c", command],
                demux=True,
                user=user,
                environment=environment,
                workdir=workdir,
            )
            end = time.perf_counter_ns()

            exit_code = result.exit_code
            stdout, stderr = result.output
            execution_time = end - start

            return ExecResult(
                exit_code,
                stdout=stdout.decode(encoding="utf-8") if stdout is not None else "",  # type: ignore
                stderr=stderr.decode(encoding="utf-8") if stderr is not None else "",  # type: ignore
                execution_time=execution_time,
            )
        except docker.errors.APIError as err:

            raise docker_exceptions.ExecOnContainerError(
                f"cannot execute the command {command} on the container {container.name}"
            ) from err

    def __update(self, new_config: NodeConfig) -> None:
        if self.__is_state_as_required(required=EntityState.NOT_DEPLOYED):
            self.__config = new_config
        else:
            try:
                self.__dcont.update(  # type: ignore
                    mem_limit=new_config.mem_limit if new_config.mem_limit else None,  # type: ignore
                    cpu_period=100000 if new_config.cpu_limit else None,
                    cpu_quota=new_config.cpu_limit * 100000 if new_config.cpu_limit else None,  # type: ignore
                )

                self.__config = new_config

            except docker.errors.APIError as err:
                raise docker_exceptions.UpdateContainerConfError(
                    f"server returns an error: {err}"
                ) from err

    # ------ докер-специфичные функции (пользователю они не нужны)

    def _docker_commit(self, pause: bool = True) -> tuple[dockerapi_images.Image, str]:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.EntityIsRemovedException(
                f"the node {self.__inf_name} is removed"
            )

        if self.__is_state_as_required(required=EntityState.NOT_DEPLOYED):
            raise common_exceptions.EntityIsNotDeployed(
                f"the node {self.__inf_name} is not deployed"
            )

        try:
            snapshot_repo = f"snapshot_{str(self.real_name)}"
            snapshot_tag = "v0"
            return (
                self.__dcont.commit(  # type: ignore
                    repository=snapshot_repo, tag=snapshot_tag, pause=pause
                ),
                f"{snapshot_repo}:{snapshot_tag}",
            )
        except docker.errors.APIError as err:
            raise docker_exceptions.FailedToCommit(
                f"failed to commit the container {self.__inf_name}"
            ) from err

    def _push_image_to_run(self, image: dockerapi_images.Image, image_tag: str) -> None:
        if self.__is_state_as_required(required=EntityState.REMOVED):
            raise common_exceptions.EntityIsRemovedException(
                f"the node {self.__inf_name} is removed"
            )

        if self.__is_state_as_required(required=EntityState.DEPLOYED):
            raise common_exceptions.EntityIsAlreadyDeployed(
                f"the node {self.__inf_name} is already deployed"
            )

        self.__dimg = image
        self.__ditag = image_tag

    # ------ приватные проверки

    def __is_state_as_required(self, required: EntityState) -> bool:
        return self.__state is required
