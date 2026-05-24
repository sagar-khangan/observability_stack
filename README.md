# Observability Docker Compose Lab

This version does **not** use Promtail.

Stack:

- FastAPI sample app
- Prometheus for metrics
- Loki for logs
- Tempo for traces
- OpenTelemetry Collector for trace ingestion and Docker log tailing
- Grafana for dashboards and exploration

## Flow

```text
Metrics:
sample-app /metrics -> Prometheus -> Grafana

Traces:
sample-app OTLP -> OpenTelemetry Collector -> Tempo -> Grafana

Logs:
sample-app stdout JSON logs -> Docker json log files -> OpenTelemetry Collector filelog receiver -> Loki -> Grafana
```

## Start

```bash
docker compose up -d --build
```

## URLs

| Service | URL |
|---|---|
| Sample app | http://localhost:8000 |
| Metrics endpoint | http://localhost:8000/metrics |
| Grafana | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| Loki | http://localhost:3100 |
| Tempo | http://localhost:3200 |

Grafana login:

```text
admin / admin
```

## Generate traffic

```bash
for i in {1..100}; do
  curl -s http://localhost:8000/work > /dev/null
  curl -s -X POST http://localhost:8000/orders > /dev/null
  sleep 0.2
done
```

## Grafana usage

Open:

```text
http://localhost:3000
```

Dashboard:

```text
Dashboards -> Observability Lab -> Sample App Observability
```

Metrics query:

```promql
sum by (endpoint, status_code) (rate(sample_http_requests_total[1m]))
```

Logs query:

```logql
{service_name="sample-fastapi-service"}
```

Error logs:

```logql
{service_name="sample-fastapi-service", level="ERROR"}
```

Traces:

```text
Explore -> Tempo -> Search
```

Service name:

```text
sample-fastapi-service
```

## Important Docker Desktop note

This setup mounts:

```text
/var/lib/docker/containers
```

That path works directly on most Linux Docker hosts.

On Docker Desktop for macOS, this path may not be available to containers in the same way. If logs do not appear in Loki on macOS, use the Alloy variant or run this on Linux/WSL2. Metrics and traces will still work.



## Makefile commands

Start the stack:

```bash
make up
```

Generate default traffic:

```bash
make traffic
```

Generate light traffic:

```bash
make traffic-light
```

Generate heavy traffic:

```bash
make traffic-heavy
```

Customize traffic:

```bash
REQUESTS=200 SLEEP=0.05 make traffic
```

Check health:

```bash
make health
```

Show URLs:

```bash
make urls
```

Tail logs:

```bash
make logs
make logs-app
make logs-otel
```

Stop:

```bash
make down
```

Delete volumes:

```bash
make clean-volumes
```

## Stop

```bash
docker compose down
```

Delete all volumes:

```bash
docker compose down -v
```
