# Uptime Kuma Monitoring

Локальный контур мониторинга для продакшн-сервиса Uptime Kuma. 
Вся инфраструктура разворачивается локально, а жизненным циклом и конфигурацией управляет Dagger.

## Требования

Нужно установить:

- Docker Desktop или Docker Engine с Docker Compose: https://docs.docker.com/desktop/
- Dagger CLI: https://docs.dagger.io/getting-started/install/

## Настройка

Перейти в корень проекта и создать локальный файл с секретами:

```bash
cp .env.example .env
```

Открыть `.env` и заменить значения `change-me-*` на свои пароли.

## Запуск

Команды выполняются из корня проекта.

Для запуска всего контура одной командой:

```bash
dagger call deploy-all --docker-socket=unix:///var/run/docker.sock
```

Также каждый этап можно запустить отдельно:

```bash
dagger call deploy-app --docker-socket=unix:///var/run/docker.sock
dagger call deploy-monitoring --docker-socket=unix:///var/run/docker.sock
dagger call configure-grafana --docker-socket=unix:///var/run/docker.sock
```


## Доступ к сервисам

После успешного запуска:

- Uptime Kuma: <http://localhost:3001>
- Grafana: <http://localhost:3000>
- Prometheus: <http://localhost:9090>
- cAdvisor: <http://localhost:8080>
- Blackbox Exporter: <http://localhost:9115>
- MariaDB Exporter: <http://localhost:9104>

## Остановка

Остановить и удалить контейнеры, сохранив данные в volumes:

```bash
docker stop prometheus grafana cadvisor blackbox-exporter mariadb-exporter
docker stop uptime-kuma mariadb
```

## Структура

- `compose-app.yaml` — Uptime Kuma и MariaDB
- `compose-monitoring.yaml` — Prometheus, Grafana и exporters
- `configs/prometheus.yaml` — конфиг Prometheus
- `configs/blackbox.yaml` — конфиг blackbox exporter
- `configs/mariadb-exporter.cnf` — конфиг mariadb exporter
- `grafana/dashboard.json` — dashboard Grafana
- `.dagger/src/uptime_kuma_test/main.py` — Dagger-функции запуска и настройки
- `.env.example` — шаблон переменных окружения

## Проверка работоспособности

### 1. Контейнеры

```bash
docker ps
```

Все контейнеры должны быть в состоянии `Up`.

### 2. Prometheus

Открыть http://localhost:9090/targets и убедиться, что целевые endpoints имеют статус `UP`.

### 3. Grafana

Открыть http://localhost:3000, войти с учётными данными из `.env` и убедиться, что дашборд отображает метрики.

### 4. Uptime Kuma

Открыть http://localhost:3001 и убедиться, что веб-интерфейс доступен.

