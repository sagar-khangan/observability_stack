SHELL := /bin/bash

APP_URL ?= http://localhost:8000
GRAFANA_URL ?= http://localhost:3000
PROMETHEUS_URL ?= http://localhost:9090
LOKI_URL ?= http://localhost:3100
TEMPO_URL ?= http://localhost:3200

REQUESTS ?= 100
SLEEP ?= 0.2

.PHONY: help build up down restart clean clean-volumes ps logs logs-app logs-otel logs-grafana \
        health urls traffic traffic-light traffic-heavy traffic-work traffic-orders traffic-errors \
        metrics prometheus-targets grafana-open prometheus-open app-open loki-ready tempo-ready \
        test-prometheus test-loki test-tempo

help:
	@echo ""
	@echo "Observability Docker Compose Lab"
	@echo ""
	@echo "Common commands:"
	@echo "  make build              Build Docker images"
	@echo "  make up                 Start the full stack"
	@echo "  make down               Stop the stack"
	@echo "  make restart            Restart the stack"
	@echo "  make ps                 Show running containers"
	@echo "  make logs               Tail all logs"
	@echo "  make logs-app           Tail sample app logs"
	@echo "  make logs-otel          Tail OpenTelemetry Collector logs"
	@echo "  make clean              Stop containers"
	@echo "  make clean-volumes      Stop and delete volumes"
	@echo ""
	@echo "Traffic:"
	@echo "  make traffic            Generate default traffic, REQUESTS=100 SLEEP=0.2"
	@echo "  make traffic-light      Generate 25 requests"
	@echo "  make traffic-heavy      Generate 500 requests"
	@echo "  make traffic-work       Hit only /work"
	@echo "  make traffic-orders     Hit only /orders"
	@echo "  make traffic-errors     Generate more chances of failures"
	@echo ""
	@echo "Checks:"
	@echo "  make health             Check app health"
	@echo "  make metrics            Print first lines of /metrics"
	@echo "  make prometheus-targets Show Prometheus targets API output"
	@echo "  make test-prometheus    Check Prometheus is reachable"
	@echo "  make test-loki          Check Loki is reachable"
	@echo "  make test-tempo         Check Tempo is reachable"
	@echo ""
	@echo "URLs:"
	@echo "  make urls               Print service URLs"
	@echo "  make app-open           Open sample app"
	@echo "  make grafana-open       Open Grafana"
	@echo "  make prometheus-open    Open Prometheus"
	@echo ""
	@echo "Variables:"
	@echo "  REQUESTS=200 make traffic"
	@echo "  SLEEP=0.05 make traffic"
	@echo ""

build:
	docker compose build

up:
	docker compose up -d --build
	@echo ""
	@echo "Stack started."
	@$(MAKE) urls

down:
	docker compose down

restart:
	docker compose down
	docker compose up -d --build
	@$(MAKE) urls

clean:
	docker compose down

clean-volumes:
	docker compose down -v --remove-orphans

ps:
	docker compose ps

logs:
	docker compose logs -f

logs-app:
	docker compose logs -f sample-app

logs-otel:
	docker compose logs -f otel-collector

logs-grafana:
	docker compose logs -f grafana

urls:
	@echo ""
	@echo "Sample app:  $(APP_URL)"
	@echo "Metrics:     $(APP_URL)/metrics"
	@echo "Grafana:     $(GRAFANA_URL)    login: admin / admin"
	@echo "Prometheus:  $(PROMETHEUS_URL)"
	@echo "Loki:        $(LOKI_URL)"
	@echo "Tempo:       $(TEMPO_URL)"
	@echo ""

health:
	@curl -fsS "$(APP_URL)/health" | python3 -m json.tool

metrics:
	@curl -fsS "$(APP_URL)/metrics" | head -40

traffic:
	@echo "Generating traffic: REQUESTS=$(REQUESTS), SLEEP=$(SLEEP)"
	@for i in $$(seq 1 $(REQUESTS)); do \
		curl -s "$(APP_URL)/work" > /dev/null; \
		curl -s -X POST "$(APP_URL)/orders" > /dev/null; \
		if (( $$i % 25 == 0 )); then echo "sent $$i cycles"; fi; \
		sleep $(SLEEP); \
	done
	@echo "Done."

traffic-light:
	@$(MAKE) traffic REQUESTS=25 SLEEP=0.2

traffic-heavy:
	@$(MAKE) traffic REQUESTS=500 SLEEP=0.05

traffic-work:
	@echo "Generating /work traffic: REQUESTS=$(REQUESTS), SLEEP=$(SLEEP)"
	@for i in $$(seq 1 $(REQUESTS)); do \
		curl -s "$(APP_URL)/work" > /dev/null; \
		if (( $$i % 25 == 0 )); then echo "sent $$i requests"; fi; \
		sleep $(SLEEP); \
	done
	@echo "Done."

traffic-orders:
	@echo "Generating /orders traffic: REQUESTS=$(REQUESTS), SLEEP=$(SLEEP)"
	@for i in $$(seq 1 $(REQUESTS)); do \
		curl -s -X POST "$(APP_URL)/orders" > /dev/null; \
		if (( $$i % 25 == 0 )); then echo "sent $$i requests"; fi; \
		sleep $(SLEEP); \
	done
	@echo "Done."

traffic-errors:
	@echo "Generating traffic with higher chance of seeing simulated failures."
	@$(MAKE) traffic REQUESTS=300 SLEEP=0.03

prometheus-targets:
	@curl -fsS "$(PROMETHEUS_URL)/api/v1/targets" | python3 -m json.tool

test-prometheus:
	@curl -fsS "$(PROMETHEUS_URL)/-/ready"
	@echo ""

test-loki:
	@curl -fsS "$(LOKI_URL)/ready"
	@echo ""

test-tempo:
	@curl -fsS "$(TEMPO_URL)/ready"
	@echo ""

loki-ready:
	@$(MAKE) test-loki

tempo-ready:
	@$(MAKE) test-tempo

grafana-open:
	@open "$(GRAFANA_URL)" 2>/dev/null || xdg-open "$(GRAFANA_URL)" 2>/dev/null || echo "$(GRAFANA_URL)"

prometheus-open:
	@open "$(PROMETHEUS_URL)" 2>/dev/null || xdg-open "$(PROMETHEUS_URL)" 2>/dev/null || echo "$(PROMETHEUS_URL)"

app-open:
	@open "$(APP_URL)" 2>/dev/null || xdg-open "$(APP_URL)" 2>/dev/null || echo "$(APP_URL)"

traffic-async-orders:
	@echo "Generating /async-orders traffic: REQUESTS=$(REQUESTS), SLEEP=$(SLEEP)"
	@for i in $$(seq 1 $(REQUESTS)); do \
		curl -s -X POST "$(APP_URL)/async-orders" > /dev/null; \
		if (( $$i % 25 == 0 )); then echo "sent $$i requests"; fi; \
		sleep $(SLEEP); \
	done
	@echo "Done."