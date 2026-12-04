from contextlib import closing
from pathlib import Path
from tarfile import TarFile
from collections.abc import Sequence
from typing import TypeVar
from uuid import UUID

import docker

from ..backup.entities import (
    DockerVolumeRecord,
    EntityRecord,
    Manifest,
    NetworkRecord,
    NodeRecord,
    Record,
)
from ..common_types import InfraType, SnapshotDescription, SubnetConfig
from ..docker_infra import DockerDeployer, DockerNode, VolumeMountConfig
from ..exception import common_exceptions, docker_exceptions
from ..infra import Deployer
from ..docker_infra.restore_config import bind_mount, network_config, node_config

T = TypeVar("T", bound=Record)


def read_record(archive: TarFile, path: str, schema: type[T]) -> T:
    try:
        if not archive.getmember(path).isfile():
            raise ValueError("expected a regular file")
        stream = archive.extractfile(path)
        if stream is None:
            raise ValueError("empty archive entry")
        with stream:
            return schema.model_validate_json(stream.read())
    except (KeyError, ValueError, OSError) as exc:
        raise common_exceptions.FailedToBuildInfrastructure(
            f"invalid snapshot entry {path}: {exc}"
        ) from exc


def read_entities[E: EntityRecord](
    archive: TarFile, folder: str, ids: Sequence[UUID], schema: type[E]
) -> dict[UUID, E]:
    records = {}
    names = set()
    for uid in ids:
        path = f"{folder}/{uid}.json"
        item = read_record(archive, path, schema)
        if item.uuid != uid or uid in records or item.name in names:
            raise common_exceptions.FailedToBuildInfrastructure(
                f"inconsistent identity in {path}"
            )
        names.add(item.name)
        records[uid] = item
    return records


class SnapshotInfraBuilder:
    def build(self, snapshot_desc: SnapshotDescription) -> Deployer:
        if not Path(snapshot_desc.path).exists():
            raise common_exceptions.FailedToFindSnapshotTar(snapshot_desc.path)

        with TarFile.open(snapshot_desc.path, "r:gz") as archive:
            meta = read_record(archive, "meta.json", Manifest)
            if meta.type != InfraType.DOCKER.name:
                raise common_exceptions.FailedToBuildInfrastructure(
                    f"unknown backend {meta.type}"
                )
            volumes = read_entities(
                archive, "volumes", meta.volumes, DockerVolumeRecord
            )
            nodes = read_entities(archive, "nodes", meta.nodes, NodeRecord)
            networks = read_entities(archive, "networks", meta.networks, NetworkRecord)
            for node in nodes.values():
                if node.type != meta.type or any(
                    m.volume not in volumes for m in node.volume_mount_configs
                ):
                    raise common_exceptions.FailedToBuildInfrastructure(
                        f"invalid node {node.uuid}"
                    )
            for network in networks.values():
                if (
                    network.type != meta.type
                    or network.conn_node_map.keys() - nodes.keys()
                ):
                    raise common_exceptions.FailedToBuildInfrastructure(
                        f"invalid network {network.uuid}"
                    )

            deployer = DockerDeployer()
            try:
                restored_volumes = {}
                for uid, record in volumes.items():
                    volume = deployer.add_docker_volume(record.name)
                    if record.state == "DEPLOYED":
                        volume.deploy()
                    restored_volumes[uid] = volume

                restored_nodes = {}
                for uid, record in nodes.items():
                    node = deployer.node_from_config(
                        record.name, node_config(record.config)
                    )
                    node.configure_deploy(
                        bind_mount_configs=[
                            bind_mount(m) for m in record.bind_mount_configs
                        ],
                        volume_mount_configs=[
                            VolumeMountConfig(
                                volume=restored_volumes[m.volume],
                                dst=m.dst,
                                ro=m.ro,
                                no_copy=m.no_copy,
                                subpath=m.subpath,
                            )
                            for m in record.volume_mount_configs
                        ],
                    )
                    if record.state == "DEPLOYED":
                        self._restore_image(archive, uid, node)
                        node.deploy()
                    restored_nodes[uid] = node

                for record in networks.values():
                    network = deployer.network_from_config(
                        record.name, network_config(record.config)
                    )
                    network.configure_deploy(
                        subnet_configs=[
                            SubnetConfig(label, subnet.subnet, subnet.gateway)
                            for label, subnet in (record.subnets_data or {}).items()
                        ]
                    )
                    if record.state == "DEPLOYED":
                        network.deploy()
                        for uid, connection in record.conn_node_map.items():
                            network.connect(
                                restored_nodes[uid],
                                connection.subnet_label,
                                connection.addr,
                            )
            except Exception as exc:
                try:
                    deployer.destroy_infra()
                except Exception as cleanup:
                    raise docker_exceptions.FailedToRemoveInfrastructureAfterFailedBuild from cleanup
                raise common_exceptions.FailedToBuildInfrastructure(
                    f"failed to restore {snapshot_desc.name}: {exc}"
                ) from exc
            return deployer

    @staticmethod
    def _restore_image(archive: TarFile, uid: UUID, node: DockerNode) -> None:
        path = f"nodes/{uid}.tar"
        try:
            member = archive.getmember(path)
        except KeyError:
            return  # Older snapshots can deploy the configured base image.
        if not member.isfile():
            raise ValueError(f"invalid image entry {path}")
        stream = archive.extractfile(member)
        if stream is None:
            raise ValueError(f"missing image data in {path}")
        with stream, closing(docker.from_env()) as client:
            image = client.images.load(stream)[0]
            if not image.tag(str(node.uuid), tag="v0"):
                raise ValueError(f"failed to tag image from {path}")
            node._push_image_to_run(image=image, image_tag=f"{node.uuid}:v0")
            client.images.remove(image=f"snapshot_{uid}:v0")
