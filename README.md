# pg-polygon-orchestr

Библиотека для автоматического развёртывания и управления инфраструктурой через Python.

## Требования

- Python 3.14+
- [uv](https://docs.astral.sh/uv/getting-started/installation/) — менеджер зависимостей и виртуальных окружений
- Docker Desktop или Docker Engine — должен быть **запущен** перед выполнением тестов

## Установка

Клонировать репозиторий и установить зависимости:

```bash
git clone <repo_url>
cd pg-polygon-orchestr
uv sync
```

## Развёртывание из Python

`configure_deploy()` хранит параметры развёртывания, пока объект находится в
состоянии `NOT_DEPLOYED`. Переданный список заменяет предыдущий, пустой список
очищает настройки. После `undeploy()` сохранённые параметры можно использовать
повторно или изменить перед следующим вызовом `deploy()`.

```python
from pg_polygon_orchestr import DockerDeployer, NetConfig, NodeConfig, SubnetConfig
from pg_polygon_orchestr import VolumeMountConfig

deployer = DockerDeployer()
node = deployer.node_from_config("node", NodeConfig(base_image="alpine"))
network = deployer.network_from_config("lan", NetConfig())
volume = deployer.add_docker_volume("data")

node.configure_deploy(volume_mount_configs=[VolumeMountConfig(volume, "/data")])
network.configure_deploy(
    subnet_configs=[SubnetConfig("lan", "192.0.2.0/24", "192.0.2.1")]
)

volume.deploy()
network.deploy()
node.deploy()
node.start()
network.connect(node, subnet_label="lan", addr="192.0.2.10")
result = node.exec('echo "$MESSAGE" > /data/status && cat /data/status',
                   environment={"MESSAGE": "ready"})
```

Для bind mounts используйте `bind_mount_configs`. `exec()` выполняет строку
через `sh -c` внутри узла и принимает именованные параметры `user`,
`environment` и `workdir`.

## Запуск тестов

> **Важно:** интеграционные тесты запускают реальные Docker-контейнеры и требуют работающего Docker daemon.

Запуск всех интеграционных тестов:

```bash
uv run pytest -m integration -vv
```

Запуск конкретного теста:

```bash
uv run pytest -m integration -k <имя_теста>
```

Например:

```bash
uv run pytest -m integration -k test_1__two_nodes_deployed_started_named_and_destroyed
```

## Конфигурация

| Файл | Назначение |
|---|---|
| `pytest.ini` | Конфигурация pytest (маркеры, пути к тестам) |
| `pyproject.toml` | Метаинформация проекта и зависимости |

## Настройка линтинга и статического анализа

Разработка ведётся в VSCode со следующими расширениями:
- `Python` (линтинг, дебаг и.т.д)
- `Black Formatter`

`Black Formatter` применяется автоматически при сохранении файла

`Pylance` настроен в режиме строгой проверки типов.
