# Autonomous Agent Makefile
# Common commands for development and deployment

.PHONY: help install dev clean test lint format run demo start stop status

# Default target
help:
	@echo "Autonomous Document Processing Agent"
	@echo ""
	@echo "Usage: make [target]"
	@echo ""
	@echo "Setup:"
	@echo "  install     Install dependencies"
	@echo "  dev         Install with development dependencies"
	@echo ""
	@echo "Running:"
	@echo "  run         Start the agent"
	@echo "  start       Start the agent (alias)"
	@echo "  stop        Stop the agent"
	@echo "  status      Check agent status"
	@echo "  demo        Run the demo"
	@echo ""
	@echo "Development:"
	@echo "  test        Run tests"
	@echo "  lint        Run linter"
	@echo "  format      Format code"
	@echo "  clean       Remove generated files"
	@echo ""

# Installation
install:
	pip install -r requirements.txt

dev:
	pip install -e ".[dev]"

# Running
run start:
	python cli.py start

stop:
	python cli.py stop

status:
	python cli.py status

demo:
	python cli.py demo --show-output --keep

# Development
test:
	pytest tests/ -v

lint:
	ruff check .

format:
	black .

typecheck:
	mypy *.py

# Cleanup
clean:
	rm -rf __pycache__ *.pyc *.pyo
	rm -rf .pytest_cache .mypy_cache .ruff_cache
	rm -rf *.egg-info dist build
	rm -rf agent_vault watched demo_workspace
	rm -f agent.db event_queue.db agent_config.json .agent.pid

clean-all: clean
	rm -rf venv .venv

# Docker (optional)
docker-build:
	docker build -t autonomous-agent .

docker-run:
	docker run -it --rm -v $(PWD)/watched:/app/watched -v $(PWD)/vault:/app/agent_vault autonomous-agent

# Quick commands
process:
	@read -p "File to process: " file; python cli.py process $$file

watch:
	python cli.py watch ./watched

logs:
	python cli.py logs --tail 50

approve:
	python cli.py approve --list

errors:
	python cli.py errors --list
