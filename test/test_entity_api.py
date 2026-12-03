from ipaddress import IPv4Address
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import docker.errors
import pytest

from pg_polygon_orchestr import (
    BindMount,
    BindMountConfig,
    DockerDeployer,
    NetConfig,
    NodeConfig,
    SnapshotInfraBuilder,
    SubnetConfig,
    VolumeMountConfig,
    common_exceptions,
    docker_exceptions,
)
from pg_polygon_orchestr.core.common_types import EntityState, SnapshotDescription
from pg_polygon_orchestr.core.common_utils import SnapshotArchiveBuilder
from pg_polygon_orchestr.core.docker_utils import DockerClientSession

pytestmark = pytest.mark.mock


@pytest.fixture
def docker_session(monkeypatch):
    session = Mock(spec=DockerClientSession)
    session.ask_to_create_a_container.return_value.status = "running"
    monkeypatch.setattr(
        "pg_polygon_orchestr.core.docker_infra.docker_deployer.DockerClientSession",
        lambda: session,
    )
    return session


def test_configure_node_options_survive_undeploy(docker_session, tmp_path):
    deployer = DockerDeployer()
    node = deployer.node_from_config("node", NodeConfig(base_image="alpine"))
    volume = deployer.add_docker_volume("data")
    mount = BindMountConfig(host_mnt=BindMount(src=str(tmp_path)), dst="/app/input")
    mount_configs = [mount]
    node.configure_deploy(bind_mount_configs=mount_configs)
    node.configure_deploy(volume_mount_configs=[VolumeMountConfig(volume, "/app/data")])
    mount_configs.clear()
    docker_session.ask_to_create_a_container.assert_not_called()

    volume.deploy()
    node.deploy()
    with pytest.raises(common_exceptions.EntityIsAlreadyDeployed):
        node.configure_deploy(bind_mount_configs=[])

    node.undeploy()
    node.deploy()
    mounts = docker_session.ask_to_create_a_container.call_args.kwargs["mounts"]
    assert [(m["Type"], m["Target"]) for m in mounts] == [
        ("bind", "/app/input"),
        ("volume", "/app/data"),
    ]
    node.remove()
    with pytest.raises(common_exceptions.EntityIsRemovedException):
        node.configure_deploy()


def test_configure_network_requires_not_deployed(docker_session):
    network = DockerDeployer().network_from_config("lan", NetConfig())
    with pytest.raises(docker_exceptions.DockerDeployError):
        network.deploy()

    subnet = SubnetConfig("lan", "192.0.2.0/24", "192.0.2.1")
    network.configure_deploy(subnet_configs=[subnet])
    docker_session.ask_to_create_network.assert_not_called()
    network.deploy()
    with pytest.raises(common_exceptions.EntityIsAlreadyDeployed):
        network.configure_deploy(subnet_configs=[])

    network.undeploy()
    network.deploy()
    assert network.subnets()[0].label == "lan"


def test_exec_passes_shell_script_and_options(docker_session):
    node = DockerDeployer().node_from_config("node", NodeConfig(base_image="alpine"))
    node.deploy()
    container = docker_session.ask_to_create_a_container.return_value
    container.exec_run.return_value = SimpleNamespace(
        exit_code=7, output=(b"output\n", b"error\n")
    )

    command = """printf '%s\\n' "$MESSAGE" | cat; printf 'error\\n' >&2; exit 7"""
    result = node.exec(
        command, user="1234", environment={"MESSAGE": "output"}, workdir="/tmp"
    )

    container.exec_run.assert_called_once_with(
        ["sh", "-c", command],
        demux=True,
        user="1234",
        environment={"MESSAGE": "output"},
        workdir="/tmp",
    )
    assert (result.exit_code, result.stdout, result.stderr) == (
        7,
        "output\n",
        "error\n",
    )


def test_lease_is_rolled_back_on_connect_failure_and_kept_on_disconnect_failure(
    docker_session,
):
    deployer = DockerDeployer()
    network = deployer.network_from_config("lan", NetConfig())
    network.configure_deploy(
        subnet_configs=[SubnetConfig("lan", "192.0.2.0/24", "192.0.2.1")]
    )
    network.deploy()
    first = deployer.node_from_config("first", NodeConfig(base_image="alpine"))
    second = deployer.node_from_config("second", NodeConfig(base_image="alpine"))
    first.deploy()
    second.deploy()
    address = IPv4Address("192.0.2.5")
    handle = docker_session.ask_to_create_network.return_value
    handle.connect.side_effect = docker.errors.APIError("connect failed")

    with pytest.raises(docker_exceptions.ConnectToDockerNetError):
        network.connect(first, "lan", address)

    handle.connect.side_effect = None
    network.connect("second", "lan", address)
    handle.disconnect.side_effect = docker.errors.APIError("disconnect failed")
    with pytest.raises(docker_exceptions.DisconnectFromDockerNetError):
        network.disconnect("second")
    assert network.get_node_connection_info(second).addr == address
    with pytest.raises(docker_exceptions.ConnectToDockerNetError):
        network.connect(first, "lan", address)

    handle.disconnect.side_effect = None
    network.disconnect("second")
    network.connect(first, "lan", address)
    assert network.get_node_connection_info(first).addr == address


@pytest.mark.parametrize("operation", ["undeploy", "remove"])
def test_teardown_releases_addresses_in_all_networks(docker_session, operation):
    deployer = DockerDeployer()
    first = deployer.node_from_config("first", NodeConfig(base_image="alpine"))
    second = deployer.node_from_config("second", NodeConfig(base_image="alpine"))
    first.deploy()
    second.deploy()

    networks = []
    for prefix in ("192.0.2", "198.51.100"):
        network = deployer.network_from_config(prefix, NetConfig())
        network.configure_deploy(
            subnet_configs=[SubnetConfig("lan", f"{prefix}.0/24", f"{prefix}.1")]
        )
        network.deploy()
        address = IPv4Address(f"{prefix}.5")
        network.connect(first, "lan", address)
        networks.append((network, address))

    container = docker_session.ask_to_create_a_container.return_value
    container.remove.side_effect = docker.errors.APIError("remove failed")

    with pytest.raises(docker_exceptions.DockerClearError):
        getattr(first, operation)()
    for network, address in networks:
        assert network.get_node_connection_info(first).addr == address

    container.remove.side_effect = None
    getattr(first, operation)()

    for network, address in networks:
        with pytest.raises(docker_exceptions.GetContainerIpError):
            network.get_node_connection_info(first)
        network.connect(second, "lan", address)
        assert network.get_node_connection_info(second).addr == address


def test_undeploy_can_retry_image_cleanup_after_freeing_address(docker_session):
    deployer = DockerDeployer()
    node = deployer.node_from_config("node", NodeConfig(base_image="alpine"))
    network = deployer.network_from_config("lan", NetConfig())
    network.configure_deploy(
        subnet_configs=[SubnetConfig("lan", "192.0.2.0/24", "192.0.2.1")]
    )
    network.deploy()
    node.deploy()
    network.connect(node, "lan", "192.0.2.5")
    docker_session.ask_to_delete_image.side_effect = (
        docker_exceptions.FailedToDeleteAnImage("image still exists")
    )

    with pytest.raises(docker_exceptions.DockerClearError):
        node.undeploy()
    assert node.state is EntityState.NOT_DEPLOYED
    with pytest.raises(docker_exceptions.GetContainerIpError):
        network.get_node_connection_info(node)

    docker_session.ask_to_delete_image.side_effect = None
    node.undeploy()
    docker_session.ask_to_create_a_container.return_value.remove.assert_called_once()
    assert docker_session.ask_to_delete_image.call_count == 2


def test_snapshot_restores_options_before_deploy(
    docker_session, monkeypatch, tmp_path: Path
):
    monkeypatch.setattr(
        SnapshotArchiveBuilder, "_SnapshotArchiveBuilder__snapshots_dir", str(tmp_path)
    )
    monkeypatch.setattr(
        SnapshotDescription,
        "path",
        property(lambda desc: str(tmp_path / f"{desc.name}.tar.gz")),
    )
    deployer = DockerDeployer()
    node = deployer.node_from_config("node", NodeConfig(base_image="alpine"))
    volume = deployer.add_docker_volume("data")
    network = deployer.network_from_config("lan", NetConfig())
    mount = BindMountConfig(host_mnt=BindMount(src=str(tmp_path)), dst="/app/input")
    node.configure_deploy(
        bind_mount_configs=[mount],
        volume_mount_configs=[VolumeMountConfig(volume, "/app/data")],
    )
    network.configure_deploy(
        subnet_configs=[SubnetConfig("lan", "192.0.2.0/24", "192.0.2.1")]
    )

    desc = deployer.make_snapshot(snapshot_name="configured", online=True)
    restored = SnapshotInfraBuilder().build(desc)
    assert isinstance(restored, DockerDeployer)
    restored_node = restored.nodes["node"]
    restored_network = restored.network["lan"]
    assert restored_node.state is EntityState.NOT_DEPLOYED
    assert restored_network.state is EntityState.NOT_DEPLOYED

    restored.docker_volumes["data"].deploy()
    restored_node.deploy()
    restored_network.deploy()
    assert restored_network.subnets()[0].subnet.with_prefixlen == "192.0.2.0/24"
    mounts = docker_session.ask_to_create_a_container.call_args.kwargs["mounts"]
    assert [m["Target"] for m in mounts] == ["/app/input", "/app/data"]
