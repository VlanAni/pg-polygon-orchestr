import io
import json
import tarfile
from uuid import uuid4
from unittest.mock import Mock

import pytest

from pg_polygon_orchestr import DockerDeployer, NodeConfig, SnapshotInfraBuilder
from pg_polygon_orchestr.core.common_types import SnapshotDescription
from pg_polygon_orchestr.core.common_utils import SnapshotArchiveBuilder
from pg_polygon_orchestr.core.exception.common_exceptions import (
    FailedToBuildInfrastructure,
)


pytestmark = pytest.mark.mock


@pytest.fixture
def snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(
        SnapshotArchiveBuilder, "_SnapshotArchiveBuilder__snapshots_dir", str(tmp_path)
    )
    monkeypatch.setattr(
        SnapshotDescription,
        "path",
        property(lambda s: str(tmp_path / f"{s.name}.tar.gz")),
    )
    session = Mock()
    monkeypatch.setattr(
        "pg_polygon_orchestr.core.docker_infra.docker_deployer.DockerClientSession",
        lambda: session,
    )
    return session


def test_snapshot_archive_records(snapshots):
    deployer = DockerDeployer()
    node = deployer.node_from_config("db", NodeConfig(base_image="postgres"))
    volume = deployer.add_docker_volume("data")
    desc = deployer.make_snapshot(online=True)
    with tarfile.open(desc.path) as archive:
        node_path = f"nodes/{node.uuid}.json"
        volume_path = f"volumes/{volume.uuid}.json"
        assert set(archive.getnames()) == {"meta.json", node_path, volume_path}
        meta = json.load(archive.extractfile("meta.json"))
        assert meta["type"] == "DOCKER"
        assert meta["nodes"] == [str(node.uuid)]
        assert meta["volumes"] == [str(volume.uuid)]
        assert json.load(archive.extractfile(node_path))["config"]["base_image"] == "postgres"
        assert json.load(archive.extractfile(volume_path))["name"] == "data"


@pytest.mark.parametrize("broken_ref", [False, True])
def test_restore_legacy_archive(snapshots, broken_ref):
    # Historical JSON, constructed independently of the new writer.
    uid, volume = str(uuid4()), str(uuid4())
    desc = SnapshotDescription("legacy")
    entries = {
        "meta.json": {
            "type": "DOCKER",
            "uuid": str(uuid4()),
            "nodes": [uid],
            "networks": [],
            "volumes": [volume],
        },
        f"volumes/{volume}.json": {
            "uuid": volume,
            "name": "data",
            "state": "NOT_DEPLOYED",
        },
        f"nodes/{uid}.json": {
            "type": "DOCKER",
            "uuid": uid,
            "name": "db",
            "state": "NOT_DEPLOYED",
            "config": {
                "base_image": "alpine",
                "docker_params": {
                    "environment": {"LC_ALL": "C"},
                    "device_write_bps": [
                        {"device_path": "/dev/sda", "rate_bytes_per_sec": 512}
                    ],
                },
            },
            "volume_mount_configs": [
                {
                    "volume": str(uuid4()) if broken_ref else volume,
                    "dst": "/data",
                    "ro": True,
                }
            ],
        },
    }
    with tarfile.open(desc.path, "w:gz") as archive:
        for name, value in entries.items():
            data = json.dumps(value).encode()
            entry = tarfile.TarInfo(name)
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))

    reader = SnapshotInfraBuilder()
    if broken_ref:
        with pytest.raises(FailedToBuildInfrastructure, match=uid):
            reader.build(desc)
        assert not snapshots.mock_calls
        return
    restored = reader.build(desc)
    data = restored.nodes["db"].serialize()
    (mount,) = data["volume_mount_configs"]
    assert mount.volume is restored.docker_volumes["data"]
    assert mount.ro
    options = data["config"].docker_params.to_host_config_kwargs()
    assert options["device_write_bps"] == [{"Path": "/dev/sda", "Rate": 512}]
    assert options["environment"] == {"LC_ALL": "C"}


def test_restore_image_and_static_address(snapshots, monkeypatch):
    node, network = str(uuid4()), str(uuid4())
    desc = SnapshotDescription("running")
    entries = {
        "meta.json": {
            "type": "DOCKER",
            "uuid": str(uuid4()),
            "nodes": [node],
            "networks": [network],
        },
        f"nodes/{node}.json": {
            "uuid": node,
            "type": "DOCKER",
            "name": "db",
            "state": "DEPLOYED",
            "config": {"base_image": "postgres"},
        },
        f"networks/{network}.json": {
            "uuid": network,
            "type": "DOCKER",
            "name": "lan",
            "state": "DEPLOYED",
            "config": {},
            "subnets_data": {
                "clients": {"subnet": "192.0.2.0/24", "gateway": "192.0.2.1"}
            },
            "conn_node_map": {node: {"subnet_label": "clients", "addr": "192.0.2.10"}},
        },
    }
    with tarfile.open(desc.path, "w:gz") as archive:
        files = {path: json.dumps(record).encode() for path, record in entries.items()}
        files[f"nodes/{node}.tar"] = b"image"
        for path, payload in files.items():
            info = tarfile.TarInfo(path)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))

    client, image = Mock(), Mock()

    def load_image(stream):
        assert stream.read() == b"image"
        return [image]

    client.images.load.side_effect = load_image
    monkeypatch.setattr("docker.from_env", lambda: client)
    restored = SnapshotInfraBuilder().build(desc)
    db = restored.nodes["db"]
    assert (
        str(restored.network["lan"].get_node_connection_info(db).addr) == "192.0.2.10"
    )
    image.tag.assert_called_once_with(str(db.uuid), tag="v0")
    client.images.remove.assert_called_once_with(image=f"snapshot_{node}:v0")
    client.close.assert_called_once()
    snapshots.ask_to_build_image.assert_not_called()
