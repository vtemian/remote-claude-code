# Makefile for remote-claude-code development
.PHONY: help install install-dev format lint test test-cov clean build run-client run-server check \
        docker-build docker-run docker-dev docker-prod docker-stop docker-logs docker-clean docker-push

# Default target
help: ## Show this help message
	@echo "Available targets:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

# Installation targets
install: ## Install the package and dependencies
	uv pip install -e .

install-dev: ## Install package with development dependencies
	uv pip install -e ".[dev]"

# Code quality targets
format: ## Format code with ruff
	ruff format src tests

lint: ## Lint code with ruff and mypy
	ruff check src tests
	mypy src

# Testing targets  
test: ## Run tests with pytest
	pytest

test-cov: ## Run tests with coverage report
	pytest --cov=remote_claude_code --cov-report=html --cov-report=term

# Build targets
build: ## Build the package
	python -m build

clean: ## Clean build artifacts and cache
	rm -rf build/
	rm -rf dist/
	rm -rf *.egg-info/
	rm -rf .pytest_cache/
	rm -rf htmlcov/
	find . -type d -name __pycache__ -exec rm -rf {} +
	find . -type f -name "*.pyc" -delete

# Development server targets
run-client: ## Run the client CLI (example usage)
	@echo "Client CLI usage examples:"
	@echo "  remote-claude-client --help"
	@echo "  remote-claude-client execute claude --help"
	@echo "  remote-claude-client config --show"

run-server: ## Run the server CLI (example usage) 
	@echo "Server CLI usage examples:"
	@echo "  remote-claude-server --help"
	@echo "  remote-claude-server start --host localhost --port 8080"
	@echo "  remote-claude-server config --generate"

# Comprehensive check target
check: format lint test ## Run all quality checks (format, lint, test)

# Development setup
dev-setup: install-dev ## Set up development environment
	@echo "Development environment ready!"
	@echo "Try: make check"

# Package verification
verify: clean build ## Verify package can be built cleanly
	@echo "Package verification complete"

# Quick development cycle
dev: format lint ## Quick development cycle (format + lint)
	@echo "Code formatting and linting complete"

# ================================
# Docker targets
# ================================

# Docker configuration
DOCKER_IMAGE_NAME ?= remote-claude-code
DOCKER_TAG ?= latest
DOCKER_REGISTRY ?= 
DOCKER_USERNAME ?= 
VERSION := $(shell grep '^version = ' pyproject.toml | sed 's/version = "\(.*\)"/\1/')

# Build Docker image
docker-build: ## Build Docker image for the server
	docker build -t $(DOCKER_IMAGE_NAME):$(DOCKER_TAG) .
	@echo "Docker image built: $(DOCKER_IMAGE_NAME):$(DOCKER_TAG)"

# Run container with docker-compose (production mode)
docker-run: ## Run server container with docker-compose
	docker-compose up -d
	@echo "Server started with docker-compose"
	@echo "Check status: make docker-logs"
	@echo "Stop server: make docker-stop"

# Run container in development mode
docker-dev: ## Run server container in development mode
	docker-compose -f docker-compose.yml -f docker-compose.dev.yml up -d
	@echo "Development server started"
	@echo "Logs: make docker-logs"

# Run container in production mode
docker-prod: ## Run server container in production mode (HTTPS, auth required)
	@echo "WARNING: Production mode requires TLS certificates and authentication tokens!"
	@echo "Ensure ./certs/ contains cert.pem and key.pem"
	@echo "Ensure ./config/ contains tokens.txt"
	@read -p "Continue? (y/N): " confirm && [ "$$confirm" = "y" ]
	docker-compose -f docker-compose.yml -f docker-compose.prod.yml up -d
	@echo "Production server started with HTTPS and authentication"

# Stop all containers
docker-stop: ## Stop all running containers
	docker-compose down
	@echo "All containers stopped"

# Show container logs
docker-logs: ## Show logs from running containers
	docker-compose logs -f

# Clean up Docker resources
docker-clean: ## Clean up Docker images and containers
	docker-compose down -v
	docker system prune -f
	@echo "Docker cleanup complete"

# Build and tag with version
docker-build-versioned: ## Build and tag Docker image with version
	docker build -t $(DOCKER_IMAGE_NAME):$(VERSION) -t $(DOCKER_IMAGE_NAME):latest .
	@echo "Docker images built:"
	@echo "  $(DOCKER_IMAGE_NAME):$(VERSION)"
	@echo "  $(DOCKER_IMAGE_NAME):latest"

# Push Docker image to registry (requires DOCKER_REGISTRY to be set)
docker-push: docker-build ## Push Docker image to registry
	@if [ -z "$(DOCKER_REGISTRY)" ]; then \
		echo "Error: DOCKER_REGISTRY not set. Use: make docker-push DOCKER_REGISTRY=your-registry.com"; \
		exit 1; \
	fi
	docker tag $(DOCKER_IMAGE_NAME):$(DOCKER_TAG) $(DOCKER_REGISTRY)/$(DOCKER_IMAGE_NAME):$(DOCKER_TAG)
	docker push $(DOCKER_REGISTRY)/$(DOCKER_IMAGE_NAME):$(DOCKER_TAG)
	@echo "Image pushed to $(DOCKER_REGISTRY)/$(DOCKER_IMAGE_NAME):$(DOCKER_TAG)"

# Push to Docker Hub (requires DOCKER_USERNAME and docker login)
docker-push-hub: docker-build-versioned ## Push Docker image to Docker Hub
	@if [ -z "$(DOCKER_USERNAME)" ]; then \
		echo "Error: DOCKER_USERNAME not set. Use: make docker-push-hub DOCKER_USERNAME=your-dockerhub-username"; \
		exit 1; \
	fi
	@echo "Tagging images for Docker Hub..."
	docker tag $(DOCKER_IMAGE_NAME):$(VERSION) $(DOCKER_USERNAME)/$(DOCKER_IMAGE_NAME):$(VERSION)
	docker tag $(DOCKER_IMAGE_NAME):latest $(DOCKER_USERNAME)/$(DOCKER_IMAGE_NAME):latest
	@echo "Pushing to Docker Hub..."
	docker push $(DOCKER_USERNAME)/$(DOCKER_IMAGE_NAME):$(VERSION)
	docker push $(DOCKER_USERNAME)/$(DOCKER_IMAGE_NAME):latest
	@echo "Images pushed to Docker Hub:"
	@echo "  docker.io/$(DOCKER_USERNAME)/$(DOCKER_IMAGE_NAME):$(VERSION)"
	@echo "  docker.io/$(DOCKER_USERNAME)/$(DOCKER_IMAGE_NAME):latest"

# Test Docker container
docker-test: ## Test the Docker container functionality
	@echo "Building and testing Docker container..."
	docker build -t $(DOCKER_IMAGE_NAME):test .
	@echo "Starting container for testing..."
	docker run -d --name remote-claude-test -p 8081:8080 $(DOCKER_IMAGE_NAME):test
	@echo "Waiting for container to start..."
	@sleep 10
	@echo "Testing health endpoint..."
	@if curl -f http://localhost:8081/health > /dev/null 2>&1; then \
		echo "✓ Container test passed"; \
	else \
		echo "✗ Container test failed"; \
	fi
	@echo "Cleaning up test container..."
	@docker stop remote-claude-test > /dev/null 2>&1 || true
	@docker rm remote-claude-test > /dev/null 2>&1 || true
	@docker rmi $(DOCKER_IMAGE_NAME):test > /dev/null 2>&1 || true

# Quick Docker setup for development
docker-setup: docker-build ## Setup Docker environment for development
	mkdir -p config data logs certs workspace
	@echo "Docker environment ready!"
	@echo "Start with: make docker-dev"