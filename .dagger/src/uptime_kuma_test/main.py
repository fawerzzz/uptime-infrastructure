import time
from typing import Annotated

import dagger
from dagger import dag, function, object_type


@object_type
class UptimeKumaTest:
    def _base_container(
        self,
        docker_socket: dagger.Socket,
        source: dagger.Directory,
    ) -> dagger.Container:
        return (
            dag.container()
            .from_("docker:cli")
            .with_unix_socket("/var/run/docker.sock", docker_socket)
            .with_mounted_directory("/project", source)
            .with_workdir("/project")
            .with_env_variable("CACHEBUSTER", str(time.time()))
        )

    @function
    async def deploy_app(
        self,
        docker_socket: dagger.Socket,
        source: Annotated[dagger.Directory, dagger.DefaultPath(".")],
    ) -> str:
        script = """
        set -e
        set -a
        . .env
        set +a

        : "${MARIADB_EXPORTER_USER:?MARIADB_EXPORTER_USER is not set}"
        : "${MARIADB_EXPORTER_PASSWORD:?MARIADB_EXPORTER_PASSWORD is not set}"

        docker network inspect monitoring >/dev/null 2>&1 || docker network create monitoring
        docker compose --env-file .env -f compose-app.yaml up -d

        until [ "$(docker inspect -f '{{.State.Health.Status}}' mariadb 2>/dev/null)" = "healthy" ]; do
            sleep 2
        done

        docker exec -i mariadb sh -c 'mariadb -uroot -p"$MARIADB_ROOT_PASSWORD"' <<SQL
        CREATE USER IF NOT EXISTS '${MARIADB_EXPORTER_USER}'@'%' IDENTIFIED BY '${MARIADB_EXPORTER_PASSWORD}';
        ALTER USER '${MARIADB_EXPORTER_USER}'@'%' IDENTIFIED BY '${MARIADB_EXPORTER_PASSWORD}';
        GRANT PROCESS, REPLICATION CLIENT, SELECT ON *.* TO '${MARIADB_EXPORTER_USER}'@'%';
        FLUSH PRIVILEGES;
SQL

        echo "done"
        """
        return await (
            self._base_container(docker_socket, source)
            .with_exec(["sh", "-c", script])
            .stdout()
        )

    @function
    async def deploy_monitoring(
        self,
        docker_socket: dagger.Socket,
        source: Annotated[dagger.Directory, dagger.DefaultPath(".")],
    ) -> str:
        script = """
        set -e
        set -a
        . .env
        set +a

        docker network inspect monitoring >/dev/null 2>&1 || docker network create monitoring
        docker compose --env-file .env -f compose-monitoring.yaml create

        docker cp /project/configs/prometheus.yaml prometheus:/etc/prometheus/prometheus.yml
        docker cp /project/configs/blackbox.yaml blackbox-exporter:/etc/blackbox_exporter/config.yml

        sed -e "s|\\${MARIADB_EXPORTER_USER}|${MARIADB_EXPORTER_USER}|g" \
            -e "s|\\${MARIADB_EXPORTER_PASSWORD}|${MARIADB_EXPORTER_PASSWORD}|g" \
            /project/configs/mariadb-exporter.cnf > /tmp/mariadb-exporter.cnf

        docker cp /tmp/mariadb-exporter.cnf mariadb-exporter:/etc/.mysqld_exporter.cnf

        docker compose --env-file .env -f compose-monitoring.yaml start

        echo "done"
        """
        return await (
            self._base_container(docker_socket, source)
            .with_exec(["sh", "-c", script])
            .stdout()
        )


    @function
    async def configure_grafana(
        self,
        docker_socket: dagger.Socket,
        source: Annotated[dagger.Directory, dagger.DefaultPath(".")],
    ) -> str:
        script = """
        set -e
        set -a
        . .env
        set +a

        : "${GRAFANA_ADMIN_USER:?GRAFANA_ADMIN_USER is not set}"
        : "${GRAFANA_ADMIN_PASSWORD:?GRAFANA_ADMIN_PASSWORD is not set}"

        until docker exec grafana curl -sf http://localhost:3000/api/health >/dev/null; do
            sleep 2
        done

        DATASOURCE='{
            "uid": "cg1w1uj5vuj9cc",
            "name": "prometheus",
            "type": "prometheus",
            "url": "http://prometheus:9090",
            "access": "proxy",
            "isDefault": true
        }'

        if docker exec grafana curl -sf \
            -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
            http://localhost:3000/api/datasources/uid/cg1w1uj5vuj9cc >/dev/null; then

            docker exec grafana curl -sf --fail-with-body -X PUT \
                -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
                -H "Content-Type: application/json" \
                http://localhost:3000/api/datasources/uid/cg1w1uj5vuj9cc \
                -d "$DATASOURCE" >/dev/null
        else
            docker exec grafana curl -sf --fail-with-body -X POST \
                -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
                -H "Content-Type: application/json" \
                http://localhost:3000/api/datasources \
                -d "$DATASOURCE" >/dev/null
        fi

        DASH_FILE="/project/grafana/dashboard.json"
        if [ ! -f "$DASH_FILE" ]; then
            DASH_FILE=$(find /project/grafana -maxdepth 1 -name '*dashboard*.json' | head -n 1)
        fi

        if [ -z "$DASH_FILE" ] || [ ! -f "$DASH_FILE" ]; then
            echo "Dashboard file not found" >&2
            exit 1
        fi

        if grep -q '"apiVersion": "dashboard.grafana.app' "$DASH_FILE"; then
            if docker exec grafana curl -sf \
                -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
                http://localhost:3000/apis/dashboard.grafana.app/v2/namespaces/default/dashboards/ad6c8s9 \
                >/dev/null; then

                docker exec grafana curl -sf \
                    -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
                    http://localhost:3000/apis/dashboard.grafana.app/v2/namespaces/default/dashboards/ad6c8s9 \
                    > /tmp/current-dashboard.json

                cat "$DASH_FILE" /tmp/current-dashboard.json |
                docker run --rm -i python:3-alpine python -c '
                import json, sys
                decoder = json.JSONDecoder()
                payload = sys.stdin.read()
                dashboard, offset = decoder.raw_decode(payload)
                current, _ = decoder.raw_decode(payload[offset:].lstrip())
                dashboard_metadata = dashboard.setdefault("metadata", {})
                current_metadata = current.get("metadata", {})
                for key in ("uid", "resourceVersion", "generation", "creationTimestamp"):
                    if key in current_metadata:
                        dashboard_metadata[key] = current_metadata[key]
                print(json.dumps(dashboard))
                ' |
                docker exec -i grafana curl -sf --fail-with-body -X PUT \
                    -H "Content-Type: application/json" \
                    -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
                    http://localhost:3000/apis/dashboard.grafana.app/v2/namespaces/default/dashboards/ad6c8s9 \
                    -d @-
            else
             docker run --rm -i python:3-alpine python -c '
            import json, sys
            d = json.load(sys.stdin)
            for k in ("uid", "resourceVersion", "generation", "creationTimestamp", "managedFields"):
                d.get("metadata", {}).pop(k, None)
            print(json.dumps(d))
            ' < "$DASH_FILE" |
            docker exec -i grafana curl -sf --fail-with-body -X POST \
                -H "Content-Type: application/json" \
                -u "${GRAFANA_ADMIN_USER}:${GRAFANA_ADMIN_PASSWORD}" \
                http://localhost:3000/apis/dashboard.grafana.app/v2/namespaces/default/dashboards \
                -d @-
            fi
        fi

        echo "done"
        """
        return await (
            self._base_container(docker_socket, source)
            .with_exec(["sh", "-c", script])
            .stdout()
        )


    @function
    async def deploy_all(
        self,
        docker_socket: dagger.Socket,
        source: Annotated[dagger.Directory, dagger.DefaultPath(".")],
    ) -> str:
        await self.deploy_app(docker_socket, source)
        await self.deploy_monitoring(docker_socket, source)
        await self.configure_grafana(docker_socket, source)

        validation_script = """
        set -e

        for container in mariadb uptime-kuma prometheus grafana cadvisor blackbox-exporter mariadb-exporter; do
            status=$(docker inspect -f '{{.State.Status}}' "$container" 2>/dev/null)
            if [ "$status" != "running" ]; then
                echo "Container $container is not running: $status" >&2
                exit 1
            fi
        done

        health=$(docker inspect -f '{{.State.Health.Status}}' mariadb)
        if [ "$health" != "healthy" ]; then
            echo "MariaDB is not healthy: $health" >&2
            exit 1
        fi

        docker exec grafana curl -sf http://localhost:3000/api/health >/dev/null
        echo "passed"
        """
        return await (
            self._base_container(docker_socket, source)
            .with_exec(["sh", "-c", validation_script])
            .stdout()
        )
