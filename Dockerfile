# Multi-stage Dockerfile for remote-claude-code server
# Based on Python 3.11+ with uv for fast, reliable dependency management

# ================================
# Stage 1: Builder
# ================================
FROM python:3.11-slim AS builder

# Set environment variables for Python
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Install system dependencies for building
RUN apt-get update && apt-get install -y \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Install uv
RUN pip install uv

# Set work directory
WORKDIR /app

# Copy dependency files
COPY pyproject.toml uv.lock ./

# Create virtual environment and install dependencies
RUN uv sync --frozen --no-dev

# Set PATH to use the uv-managed virtual environment
ENV PATH="/app/.venv/bin:$PATH"

# Copy source code
COPY src/ ./src/
COPY README.md ./

# Install the package in development mode using uv pip
RUN uv pip install -e .

# ================================
# Stage 2: Runtime
# ================================
FROM python:3.11-slim AS runtime

# Set environment variables
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/app/.venv/bin:$PATH" \
    NODE_VERSION=20

# Install runtime system dependencies and Node.js 20.x LTS
RUN apt-get update && apt-get install -y \
    # Basic utilities for command execution
    curl \
    wget \
    git \
    # Process management
    procps \
    # SSL certificates
    ca-certificates \
    # Node.js prerequisites
    gnupg \
    # Cleanup
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Install Node.js 20.x LTS using NodeSource repository
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
    && apt-get install -y nodejs \
    && rm -rf /var/lib/apt/lists/* \
    && apt-get clean

# Install Claude CLI via npm globally (as root before switching users)
RUN npm install -g @anthropic-ai/claude-code

# Create non-root user for security
RUN groupadd --gid 1001 app \
    && useradd --uid 1001 --gid app --shell /bin/bash --create-home app

# Copy virtual environment from builder stage
COPY --from=builder /app/.venv /app/.venv

# Copy application code
COPY --from=builder /app/src /app/src
COPY --from=builder /app/README.md /app/

# Create application directories with proper permissions
RUN mkdir -p /app/config /app/data /app/logs \
    && chown -R app:app /app

# Switch to non-root user
USER app

# Set work directory
WORKDIR /app

# Create default configuration
RUN mkdir -p ~/.config/remote-claude-code

# Verify Claude CLI installation (use --version as it's non-interactive)
RUN claude --version

# Expose ports
# 8080 for HTTP only - use reverse proxy for HTTPS
EXPOSE 8080

# Add health check
HEALTHCHECK --interval=30s --timeout=5s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8080/health || exit 1

# Default command - run the server
CMD ["remote-claude-code", "server", "start", "--host", "0.0.0.0", "--port", "8080"]