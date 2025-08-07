# Remote Claude Code

A wrapper over claude-code that enables remote command execution, allowing users to run claude-code commands on remote servers through a secure client-server architecture.

## Status: MVP Complete (v0.1.1)

✅ **Sprint 1 Completed** - Core functionality implemented and working
✅ **Docker Release** - linux/amd64 optimized image available on Docker Hub

## Features Implemented

### Core Architecture
- **Wire Protocol**: JSON-based message serialization with datetime support
- **HTTP Transport**: Robust client transport layer using httpx with connection pooling and retry logic
- **Server Framework**: FastAPI-based server with request routing and validation
- **Command Execution**: Secure subprocess-based executor with timeout and concurrency controls
- **CLI Tools**: Complete command-line interfaces for both client and server

### Security Features
- Command whitelist enforcement
- Subprocess isolation
- Timeout controls
- Resource limits (concurrent executions)
- Input validation and sanitization

## Quick Start

### 0. Prerequisites

Before starting, ensure you have Claude authentication set up:

1. **Get Claude API Key**: Visit [Anthropic Console](https://console.anthropic.com/) to get your API key
2. **Set Environment Variable**: 
   ```bash
   export ANTHROPIC_API_KEY="your-api-key-here"
   ```
3. **Verify Authentication**:
   ```bash
   claude -p "test" --max-turns 1
   ```

> ⚠️ **Important**: Claude authentication is required for the server to function. Server authentication is **optional** and disabled by default for easy setup. See the [Authentication and Security](#authentication-and-security) section for details.

### 1. Installation

#### Option A: Docker (Recommended - Production Ready)

**Quick Start with Docker Hub (No Build Required):**
```bash
# 1. Run directly from Docker Hub (linux/amd64 platform optimized)
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -e ANTHROPIC_API_KEY="your-api-key-here" \
  vtemian/remote-claude-code:0.1.1

# 2. Test the server
curl http://localhost:8080/health

# 3. Use the client (install separately or use uvx)
uvx remote-claude-code client --help
```

**Build from Source (Development):**
```bash
# 1. Clone the repository
git clone <repo-url> && cd remote-claude-code

# 2. Start with Docker Compose (easiest)
make docker-run

# 3. Test the server
curl http://localhost:8080/health

# 4. Use the client (install separately or use uvx)
uvx remote-claude-code client --help
```

**Docker Development:**
```bash
# Development mode with live code mounting
make docker-dev

# View logs
make docker-logs

# Stop containers
make docker-stop
```

#### Option B: Install with pip/uv (for persistent installation)
```bash
# Install dependencies
uv pip install -e .

# Or for development
make install-dev
```

#### Option C: Use with uvx (no installation required)
```bash
# Run directly with uvx - no installation needed!
uvx remote-claude-code --help

# Or from PyPI when published
uvx remote-claude-code server start
```

### 2. Start the Server

**With uvx (recommended):**
```bash
# Start server on default port (8080)
uvx remote-claude-code server start

# Or specify host/port
uvx remote-claude-code server start --host 0.0.0.0 --port 8080

# Check server status
uvx remote-claude-code server status
```

**With installed package:**
```bash
# Start server on default port (8080)
remote-claude-code server start

# Or specify host/port
remote-claude-code server start --host 0.0.0.0 --port 8080

# Check server status
remote-claude-code server status
```

### 3. Use the Client

**With uvx (recommended):**
```bash
# Configure client
uvx remote-claude-code client config --init

# List projects on server
uvx remote-claude-code client project list

# Switch to a project
uvx remote-claude-code client project switch <project-id>
```

**With installed package:**
```bash
# Configure client
remote-claude-code client config --init

# List projects on server
remote-claude-code client project list

# Switch to a project
remote-claude-code client project switch <project-id>
```

## Architecture

### Components

```
┌─────────────────┐     HTTP     ┌─────────────────┐
│                 │   Messages   │                 │
│     Client      │◄────────────►│     Server      │
│                 │              │                 │
├─────────────────┤              ├─────────────────┤
│ • RemoteClient  │              │ • FastAPI App   │
│ • HTTPTransport │              │ • RequestHandler│
│ • CLI Interface │              │ • CommandExecutor│
└─────────────────┘              └─────────────────┘
```

### Message Flow

1. **Client** creates CommandRequest with command details
2. **Transport** wraps request in Message and sends via HTTP
3. **Server** validates request and routes to executor
4. **Executor** runs command in subprocess with security constraints
5. **Server** wraps result in CommandResponse message
6. **Client** receives response and displays output

### Implemented Endpoints

- `GET /health` - Health check
- `GET /api/v1/info` - Server information
- `POST /api/v1/execute` - Execute command

## Development

### Project Structure

```
src/remote_claude_code/
├── cli/                    # Command-line interfaces
│   ├── client.py          # Client CLI commands
│   └── server.py          # Server CLI commands
├── client/                # Client-side code
│   ├── core.py            # Main client class
│   └── transport.py       # HTTP transport layer
├── common/                # Shared code
│   ├── constants.py       # Configuration constants
│   ├── exceptions.py      # Custom exceptions
│   ├── models.py          # Data models and protocol
│   └── utils.py           # Utility functions
└── server/                # Server-side code
    ├── core.py            # Main server class
    ├── executor.py        # Command execution engine
    └── handlers.py        # FastAPI request handlers
```

### Running Tests

```bash
# Run demo to verify implementation
python demo.py

# Run linting and formatting
make lint
make format

# Run comprehensive checks
make check
```

### Development Commands

```bash
# Format code
make format

# Lint code
make lint  

# Run tests
make test

# Clean build artifacts
make clean

# Install development dependencies
make install-dev

# Test uvx functionality
uvx --from ./dist/remote_claude_code-0.1.0-py3-none-any.whl remote-claude-code --help
```

## Docker Deployment

### Container Features

✅ **Production-Ready Containerization**
- Multi-stage build using Python 3.11+ and uv for fast, reliable builds
- **Platform-optimized**: Built specifically for linux/amd64 to eliminate platform warnings
- Non-root user (app:app) for enhanced security
- Health checks and proper signal handling
- Volume mounts for persistence (config, data, logs)
- HTTP-only server (use reverse proxy for HTTPS)
- Environment variable configuration with sensible defaults
- Resource limits and logging controls

### Quick Docker Setup

```bash
# Setup Docker environment
make docker-setup

# Start in production mode
make docker-run

# Or start in development mode
make docker-dev
```

### Docker Configuration

The container supports extensive configuration via environment variables:

```bash
# Security (set for production)
REMOTE_CLAUDE_SERVER_REQUIRE_AUTHENTICATION=true

# Network
REMOTE_CLAUDE_SERVER_HOST=0.0.0.0
REMOTE_CLAUDE_SERVER_PORT=8080

# Execution limits
REMOTE_CLAUDE_SERVER_MAX_CONCURRENT_EXECUTIONS=5
REMOTE_CLAUDE_SERVER_DEFAULT_COMMAND_TIMEOUT=300.0

# Logging
REMOTE_CLAUDE_SERVER_LOG_LEVEL=INFO
```

### Volume Mounts

The container uses these volume mounts for persistence:

```bash
./config:/app/config:ro    # Configuration files (read-only)
./data:/app/data           # Session and state data
./logs:/app/logs           # Application logs
./workspace:/workspace:rw  # Optional: claude-code workspace
```

### HTTPS/TLS Setup with Reverse Proxy

The server now only serves HTTP traffic. For HTTPS in production, use a reverse proxy:

**Option 1: nginx reverse proxy**
```nginx
server {
    listen 443 ssl;
    server_name your-domain.com;
    
    ssl_certificate /path/to/cert.pem;
    ssl_certificate_key /path/to/key.pem;
    
    location / {
        proxy_pass http://localhost:8080;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

**Option 2: Traefik (with Docker)**
```yaml
services:
  remote-claude-server:
    image: vtemian/remote-claude-code:latest
    labels:
      - "traefik.enable=true"
      - "traefik.http.routers.claude.rule=Host(`your-domain.com`)"
      - "traefik.http.routers.claude.tls.certresolver=letsencrypt"
```

**Option 3: Caddy**
```
your-domain.com {
    reverse_proxy localhost:8080
}
```

### Advanced Docker Usage

**Using Docker Hub Image:**
```bash
# Pull latest image (linux/amd64 optimized)
docker pull vtemian/remote-claude-code:0.1.1

# Run with custom configuration
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -v $(pwd)/config:/app/config:ro \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/logs:/app/logs \
  -e ANTHROPIC_API_KEY="your-api-key" \
  -e REMOTE_CLAUDE_SERVER_LOG_LEVEL=DEBUG \
  vtemian/remote-claude-code:0.1.1

# Use specific version
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -e ANTHROPIC_API_KEY="your-api-key" \
  vtemian/remote-claude-code:0.1.1
```

**Building from Source:**
```bash
# Build custom image
docker build -t my-remote-claude-code .

# Push to your registry
make docker-push DOCKER_REGISTRY=your-registry.com

# Test container functionality
make docker-test
```

## Configuration

### Server Configuration
- Host: `localhost` (configurable)
- Port: `8080` (configurable)
- Max concurrent executions: `5`
- Default timeout: `300s`
- Allowed commands: `claude-code`, `claude`, `cc`, `echo` (for demo)

### Client Configuration
- Connection timeout: `30s`
- Read timeout: `60s`
- Max retries: `3` with exponential backoff
- Connection pooling: Up to 10 connections

## Claude Authentication Setup

Remote-claude-code requires proper Claude CLI authentication to execute Claude commands. This section covers all authentication setup methods.

### Prerequisites

1. **Claude CLI**: Ensure Claude CLI is installed
   ```bash
   # Install Claude CLI (if not already installed)
   # See: https://docs.anthropic.com/en/docs/quickstart
   ```

2. **API Key**: Get your API key from the [Anthropic Console](https://console.anthropic.com/)

### Authentication Methods

#### Method 1: Environment Variable (Recommended)

Set the `ANTHROPIC_API_KEY` environment variable:

**Linux/macOS:**
```bash
export ANTHROPIC_API_KEY="your-api-key-here"

# Add to your shell profile for persistence
echo 'export ANTHROPIC_API_KEY="your-api-key-here"' >> ~/.bashrc
```

**Windows:**
```cmd
set ANTHROPIC_API_KEY=your-api-key-here

# Or for PowerShell
$env:ANTHROPIC_API_KEY="your-api-key-here"
```

#### Method 2: Configuration File

You can also set the API key in the server configuration:

```bash
# Initialize server config
remote-claude-code server config --init

# Edit the generated config file to add:
# claude_api_key = "your-api-key-here"
```

### Docker Authentication Setup

#### Using Environment Variables

**Option A: Direct environment variable**
```bash
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -e ANTHROPIC_API_KEY="your-api-key-here" \
  vtemian/remote-claude-code:0.1.1
```

**Option B: Using .env file**
```bash
# 1. Copy the example environment file
cp .env.example .env

# 2. Edit .env and add your API key
ANTHROPIC_API_KEY=your-api-key-here

# 3. Use with Docker Compose
docker-compose --env-file .env up
```

**Option C: Docker Compose environment section**
```yaml
services:
  remote-claude-server:
    image: vtemian/remote-claude-code:0.1.1
    ports:
      - "8080:8080"
    environment:
      ANTHROPIC_API_KEY: "your-api-key-here"
```

### Authentication Verification

#### Check Local Claude Authentication

```bash
# Test Claude authentication directly
claude -p "test" --max-turns 1

# Use remote-claude-code to check authentication
remote-claude-code server check-auth
```

#### Check Server Authentication Status

```bash
# Check if the server has proper Claude authentication
remote-claude-code server status

# Or test server's Claude authentication specifically
remote-claude-code server test-server-auth --host localhost --port 8080
```

### Authentication Configuration Options

The server provides several authentication-related configuration options:

```bash
# Environment variables
REMOTE_CLAUDE_SERVER_CLAUDE_API_KEY=your-api-key-here
REMOTE_CLAUDE_SERVER_CLAUDE_CHECK_AUTH_ON_STARTUP=true
REMOTE_CLAUDE_SERVER_CLAUDE_REQUIRE_AUTH=true
```

**Configuration Options:**

- `claude_api_key`: Claude API key (can also use ANTHROPIC_API_KEY)
- `claude_check_auth_on_startup`: Test authentication when server starts (default: true)
- `claude_require_auth`: Require valid Claude authentication to start server (default: true in production)

### Troubleshooting Authentication

#### Common Issues

**"Claude CLI not found"**
```bash
# Install Claude CLI first
# See: https://docs.anthropic.com/en/docs/quickstart
```

**"Authentication failed"**
```bash
# Verify your API key is correct
echo $ANTHROPIC_API_KEY

# Test Claude directly
claude -p "test" --max-turns 1

# Check server authentication
remote-claude-code server check-auth --verbose
```

**"Command timed out"**
```bash
# Check network connectivity
curl -I https://api.anthropic.com

# Increase timeout if needed (in server config)
claude_default_timeout = 60.0
```

#### Debug Mode

Run the server in debug mode to see detailed authentication information:

```bash
remote-claude-code server start --verbose

# Or set log level
REMOTE_CLAUDE_SERVER_LOG_LEVEL=DEBUG remote-claude-code server start
```

### Production Deployment

For production deployments, ensure:

1. **Secure API Key Storage**: Use environment variables or secrets management
2. **Enable Authentication Checks**: Set `claude_require_auth=true`
3. **Monitor Authentication Status**: Regular health checks include Claude auth status

```bash
# Production environment setup
export ANTHROPIC_API_KEY="your-production-api-key"
export REMOTE_CLAUDE_SERVER_CLAUDE_REQUIRE_AUTH=true
export REMOTE_CLAUDE_SERVER_CLAUDE_CHECK_AUTH_ON_STARTUP=true

# Start server
remote-claude-code server start
```

### Docker Production Setup

```yaml
version: '3.8'
services:
  remote-claude-server:
    image: vtemian/remote-claude-code:0.1.1
    ports:
      - "8080:8080"
    environment:
      # Use Docker secrets or external secret management
      ANTHROPIC_API_KEY_FILE: /run/secrets/anthropic_api_key
      REMOTE_CLAUDE_SERVER_CLAUDE_REQUIRE_AUTH: "true"
    secrets:
      - anthropic_api_key

secrets:
  anthropic_api_key:
    external: true
```

## Authentication and Security

### Server Authentication (Optional)

Server authentication is **disabled by default** for easy setup and development. You can optionally enable it for production deployments:

**To enable authentication:**
```bash
# Set in environment variables
export REMOTE_CLAUDE_SERVER_REQUIRE_AUTHENTICATION=true
export REMOTE_CLAUDE_SERVER_AUTH_TOKENS_FILE=/path/to/tokens.txt

# Or in configuration file
require_authentication = true
auth_tokens_file = "/path/to/tokens.txt"
```

**Create tokens file:**
```bash
# Create a tokens file with one token per line
echo "your-secret-token-1" > tokens.txt
echo "your-secret-token-2" >> tokens.txt
```

**Client usage with authentication:**
```bash
# Use authentication token with client commands
remote-claude-code client --token your-secret-token-1 project list
```

### Security Features

The implementation includes several security measures:

1. **Command Whitelist**: Only pre-approved commands can be executed
2. **Process Isolation**: Commands run in separate subprocesses
3. **Resource Limits**: Concurrent execution limits prevent resource exhaustion
4. **Timeout Controls**: All operations have configurable timeouts
5. **Input Validation**: Comprehensive validation of all inputs
6. **Optional Authentication**: Token-based authentication for production use
7. **Claude Authentication**: Secure API key management and validation

## Git Configuration

Remote Claude Code supports comprehensive Git integration for seamless project management and version control. This section covers setting up Git functionality to work with remote repositories and enable claude-code to create and manage Git-enabled projects.

### Git Configuration Overview

Remote Claude Code provides two approaches for Git integration:

1. **Server-wide Git Configuration**: Configure Git credentials once on the server, enabling all projects to access repositories
2. **Per-project Git Setup**: Configure Git on a project-by-project basis

The server-wide approach is recommended for most use cases as it provides:
- Centralized credential management
- Consistent Git configuration across all projects  
- Simplified project creation from existing repositories
- Automatic Git initialization for new projects

### Prerequisites

Before configuring Git functionality, ensure:

1. **Git is installed** on the server:
   ```bash
   git --version
   ```

2. **Personal access tokens** are available for your Git providers (GitHub, GitLab, Bitbucket, etc.)

3. **Repository access** permissions are properly configured

### Personal Access Token Setup

#### GitHub Personal Access Token

1. Go to GitHub Settings → Developer Settings → Personal Access Tokens → Fine-grained tokens
2. Click "Generate new token"
3. Configure token settings:
   - **Expiration**: Set appropriate expiration (recommend 90 days for security)
   - **Repository access**: Select "All repositories" or specific repositories
   - **Permissions**: Grant the following scopes:
     - Contents: Read and write
     - Metadata: Read
     - Pull requests: Read and write (if using PR workflows)
     - Issues: Read and write (if using issue tracking)

```bash
# Example token (never use actual tokens in documentation)
ghp_1234567890abcdefghijklmnopqrstuvwxyz123
```

#### GitLab Personal Access Token

1. Go to GitLab → User Settings → Access Tokens
2. Create new token with:
   - **Name**: "remote-claude-code-server"
   - **Expiration**: Set appropriate date
   - **Scopes**: 
     - `read_repository`
     - `write_repository`
     - `read_api`

```bash
# Example token format
glpat-1234567890abcdefghij
```

#### Bitbucket App Password

1. Go to Bitbucket Settings → Personal Bitbucket Settings → App passwords
2. Create app password with permissions:
   - **Repositories**: Read, Write
   - **Pull requests**: Read, Write

### Server-wide Git Configuration

#### Method 1: CLI Configuration (Recommended)

Configure Git credentials using the remote-claude-code CLI:

```bash
# Configure Git user information
remote-claude-code server config --git-user-name "Your Name"
remote-claude-code server config --git-user-email "your.email@example.com"

# Configure GitHub credentials
remote-claude-code server config --git-provider github
remote-claude-code server config --git-token "ghp_your_github_token_here"

# Configure GitLab credentials  
remote-claude-code server config --git-provider gitlab
remote-claude-code server config --git-token "glpat_your_gitlab_token_here"
remote-claude-code server config --git-host "gitlab.com"  # or your GitLab instance

# Configure Bitbucket credentials
remote-claude-code server config --git-provider bitbucket
remote-claude-code server config --git-username "your-bitbucket-username"
remote-claude-code server config --git-token "your_bitbucket_app_password"

# Verify configuration
remote-claude-code server config --show-git
```

#### Method 2: Environment Variables

Configure Git using environment variables (useful for Docker deployments):

```bash
# Basic Git configuration
export REMOTE_CLAUDE_SERVER_GIT_USER_NAME="Your Name"
export REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="your.email@example.com"

# GitHub configuration
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="github"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="ghp_your_github_token_here"

# GitLab configuration (alternative)
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="gitlab"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="glpat_your_gitlab_token_here"
export REMOTE_CLAUDE_SERVER_GIT_HOST="gitlab.com"

# Bitbucket configuration (alternative)
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="bitbucket"
export REMOTE_CLAUDE_SERVER_GIT_USERNAME="your-bitbucket-username"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="your_bitbucket_app_password"
export REMOTE_CLAUDE_SERVER_GIT_HOST="bitbucket.org"
```

#### Method 3: Configuration File

Create or edit the server configuration file:

```bash
# Initialize configuration file
remote-claude-code server config --init

# Edit the configuration file
# File location: ~/.config/remote-claude-code/server.conf
```

Add Git configuration to the file:

```ini
[git]
user_name = "Your Name"
user_email = "your.email@example.com"
provider = "github"  # or gitlab, bitbucket
token = "your_token_here"
host = "github.com"  # optional, defaults based on provider
username = "your-username"  # required for Bitbucket
```

### Project Creation with Git Integration

#### Creating Projects from Existing Repositories

Use the `--git` flag to create projects from existing Git repositories:

```bash
# GitHub repositories
remote-claude-code client project create "my-project" --git "https://github.com/username/repository.git"
remote-claude-code client project create "my-project" --git "git@github.com:username/repository.git"

# GitLab repositories
remote-claude-code client project create "my-project" --git "https://gitlab.com/username/repository.git"
remote-claude-code client project create "my-project" --git "git@gitlab.com:username/repository.git"

# Bitbucket repositories
remote-claude-code client project create "my-project" --git "https://bitbucket.org/username/repository.git"
remote-claude-code client project create "my-project" --git "git@bitbucket.org:username/repository.git"

# Private GitLab instance
remote-claude-code client project create "my-project" --git "https://gitlab.company.com/team/repository.git"

# With specific branch
remote-claude-code client project create "my-project" --git "https://github.com/username/repository.git" --branch "develop"
```

#### Automatic Git Initialization

When creating projects without the `--git` flag, remote-claude-code automatically initializes a Git repository:

```bash
# Create new project with automatic Git init
remote-claude-code client project create "my-new-project"

# The server will:
# 1. Create project directory
# 2. Run `git init`
# 3. Create initial commit with project structure
# 4. Set up default branch (main)
```

#### URL Format Support

Remote Claude Code supports various Git URL formats:

```bash
# HTTPS URLs (recommended for tokens)
https://github.com/username/repo.git
https://gitlab.com/username/repo.git
https://bitbucket.org/username/repo.git
https://gitlab.company.com/team/repo.git

# SSH URLs (requires SSH key setup)
git@github.com:username/repo.git
git@gitlab.com:username/repo.git
git@bitbucket.org:username/repo.git
git@gitlab.company.com:team/repo.git

# Short GitHub format (expanded automatically)
username/repo  # becomes https://github.com/username/repo.git
```

### Docker Configuration with Git

#### Environment Variables for Docker

```bash
# Docker run with Git configuration
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -e ANTHROPIC_API_KEY="your-api-key" \
  -e REMOTE_CLAUDE_SERVER_GIT_USER_NAME="Your Name" \
  -e REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="your.email@example.com" \
  -e REMOTE_CLAUDE_SERVER_GIT_PROVIDER="github" \
  -e REMOTE_CLAUDE_SERVER_GIT_TOKEN="ghp_your_token_here" \
  vtemian/remote-claude-code:0.1.1
```

#### Docker Compose with Git Setup

Create a `docker-compose.yml` with Git configuration:

```yaml
version: '3.8'

services:
  remote-claude-server:
    image: vtemian/remote-claude-code:0.1.1
    ports:
      - "8080:8080"
    environment:
      # Claude authentication
      ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY}
      
      # Git configuration
      REMOTE_CLAUDE_SERVER_GIT_USER_NAME: "${GIT_USER_NAME}"
      REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL: "${GIT_USER_EMAIL}"
      REMOTE_CLAUDE_SERVER_GIT_PROVIDER: "${GIT_PROVIDER:-github}"
      REMOTE_CLAUDE_SERVER_GIT_TOKEN: "${GIT_TOKEN}"
      REMOTE_CLAUDE_SERVER_GIT_HOST: "${GIT_HOST:-github.com}"
      
      # Optional: Bitbucket username
      REMOTE_CLAUDE_SERVER_GIT_USERNAME: "${GIT_USERNAME}"
    volumes:
      - ./data:/app/data
      - ./logs:/app/logs
      # Optional: Mount SSH keys for SSH Git URLs
      - ~/.ssh:/app/.ssh:ro
    restart: unless-stopped
```

Corresponding `.env` file:

```bash
# Claude API key
ANTHROPIC_API_KEY=your-claude-api-key

# Git configuration
GIT_USER_NAME=Your Name
GIT_USER_EMAIL=your.email@example.com
GIT_PROVIDER=github
GIT_TOKEN=ghp_your_github_token_here
GIT_HOST=github.com

# For Bitbucket (uncomment if using)
# GIT_USERNAME=your-bitbucket-username
```

#### Volume Mounting for SSH Keys

If using SSH Git URLs, mount SSH keys into the container:

```yaml
volumes:
  # Mount SSH directory (read-only)
  - ~/.ssh:/app/.ssh:ro
  
  # Or mount specific key files
  - ~/.ssh/id_rsa:/app/.ssh/id_rsa:ro
  - ~/.ssh/id_rsa.pub:/app/.ssh/id_rsa.pub:ro
  - ~/.ssh/known_hosts:/app/.ssh/known_hosts:ro
```

### Git Provider Configuration Examples

#### GitHub Enterprise

```bash
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="github"
export REMOTE_CLAUDE_SERVER_GIT_HOST="github.company.com"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="ghp_your_enterprise_token"
```

#### GitLab Self-Managed

```bash
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="gitlab"
export REMOTE_CLAUDE_SERVER_GIT_HOST="gitlab.company.com"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="glpat_your_gitlab_token"
```

#### Bitbucket Server (On-Premises)

```bash
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="bitbucket"
export REMOTE_CLAUDE_SERVER_GIT_HOST="bitbucket.company.com"
export REMOTE_CLAUDE_SERVER_GIT_USERNAME="your-username"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="your_bitbucket_token"
```

### Troubleshooting Git Configuration

#### Common Authentication Errors

**Error: "Authentication failed"**
```bash
# Check Git configuration
remote-claude-code server config --show-git

# Test Git credentials manually
git clone https://your-token@github.com/username/repo.git

# Verify token permissions
curl -H "Authorization: token your_github_token" https://api.github.com/user
```

**Error: "Repository not found"**
```bash
# Verify repository URL
git ls-remote https://github.com/username/repo.git

# Check repository permissions
# Ensure your token has access to the repository

# For private repositories, verify token scopes include private repo access
```

**Error: "Permission denied (publickey)"**
```bash
# For SSH URLs, verify SSH key setup
ssh -T git@github.com

# Check SSH agent
ssh-add -l

# Add SSH key to agent
ssh-add ~/.ssh/id_rsa
```

#### Repository Access Issues

**Clone/Pull Failures:**
```bash
# Test repository access
remote-claude-code server test-git --repo "https://github.com/username/repo.git"

# Check network connectivity
curl -I https://github.com

# Verify DNS resolution
nslookup github.com
```

**Large Repository Issues:**
```bash
# For large repositories, increase Git timeout
export REMOTE_CLAUDE_SERVER_GIT_TIMEOUT=600

# Use shallow clone for large repositories
remote-claude-code client project create "my-project" --git "https://github.com/username/large-repo.git" --shallow
```

#### Configuration Validation

```bash
# Validate Git configuration
remote-claude-code server check-git

# Test Git operations
remote-claude-code server test-git --operation clone --repo "https://github.com/username/test-repo.git"

# Check Git credentials
remote-claude-code server test-git --operation auth

# Verbose debugging
remote-claude-code server check-git --verbose
```

### Security Considerations

#### Token Security Best Practices

1. **Use fine-grained tokens**: Create tokens with minimal required permissions
2. **Set expiration dates**: Regularly rotate tokens (recommended: 90 days)
3. **Secure storage**: Never store tokens in code or configuration files committed to Git
4. **Environment variables**: Use environment variables or secrets management for tokens
5. **Audit access**: Regularly review token usage and permissions

#### Docker Security

```bash
# Use Docker secrets for tokens
docker service create \
  --name remote-claude-server \
  --secret source=git_token,target=git_token \
  --env REMOTE_CLAUDE_SERVER_GIT_TOKEN_FILE=/run/secrets/git_token \
  vtemian/remote-claude-code:0.1.1
```

#### Network Security

```bash
# Restrict network access if needed
docker run -d \
  --name remote-claude-server \
  --network custom-network \
  -e REMOTE_CLAUDE_SERVER_GIT_ALLOWED_HOSTS="github.com,gitlab.com" \
  vtemian/remote-claude-code:0.1.1
```

### Complete Setup Examples

#### GitHub Setup Workflow

```bash
# Step 1: Create GitHub Personal Access Token
# Visit: https://github.com/settings/personal-access-tokens/new

# Step 2: Configure server
export REMOTE_CLAUDE_SERVER_GIT_USER_NAME="John Doe"
export REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="john@example.com"
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="github"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="ghp_1234567890abcdefghijklmnopqrstuvwxyz123"

# Step 3: Start server
remote-claude-code server start

# Step 4: Create project from GitHub repo
remote-claude-code client project create "my-github-project" \
  --git "https://github.com/username/repository.git"

# Step 5: Switch to project and start coding
remote-claude-code client project switch "my-github-project"
```

#### GitLab Setup Workflow

```bash
# Step 1: Create GitLab Personal Access Token
# Visit: https://gitlab.com/-/profile/personal_access_tokens

# Step 2: Configure for GitLab
export REMOTE_CLAUDE_SERVER_GIT_USER_NAME="Jane Smith"
export REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="jane@example.com" 
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="gitlab"
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="glpat-1234567890abcdefghij"
export REMOTE_CLAUDE_SERVER_GIT_HOST="gitlab.com"

# Step 3: Start server with authentication check
REMOTE_CLAUDE_SERVER_GIT_CHECK_AUTH_ON_STARTUP=true remote-claude-code server start

# Step 4: Create project
remote-claude-code client project create "my-gitlab-project" \
  --git "https://gitlab.com/username/repository.git" \
  --branch "develop"
```

#### Docker Production Deployment

```yaml
# docker-compose.prod.yml
version: '3.8'

services:
  remote-claude-server:
    image: vtemian/remote-claude-code:0.1.1
    ports:
      - "8080:8080"
    environment:
      # Claude
      ANTHROPIC_API_KEY_FILE: /run/secrets/anthropic_api_key
      
      # Git configuration
      REMOTE_CLAUDE_SERVER_GIT_USER_NAME: "CI/CD Service"
      REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL: "cicd@company.com"
      REMOTE_CLAUDE_SERVER_GIT_PROVIDER: "gitlab"
      REMOTE_CLAUDE_SERVER_GIT_TOKEN_FILE: /run/secrets/gitlab_token
      REMOTE_CLAUDE_SERVER_GIT_HOST: "gitlab.company.com"
      
      # Security
      REMOTE_CLAUDE_SERVER_REQUIRE_AUTHENTICATION: "true"
      REMOTE_CLAUDE_SERVER_GIT_CHECK_AUTH_ON_STARTUP: "true"
      
    secrets:
      - anthropic_api_key
      - gitlab_token
    
    volumes:
      - app_data:/app/data
      - app_logs:/app/logs
    
    restart: unless-stopped
    
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 30s
      timeout: 10s
      retries: 3

secrets:
  anthropic_api_key:
    external: true
  gitlab_token:
    external: true

volumes:
  app_data:
  app_logs:
```

Deploy with:
```bash
# Create secrets
echo "your-anthropic-api-key" | docker secret create anthropic_api_key -
echo "glpat-your-gitlab-token" | docker secret create gitlab_token -

# Deploy stack
docker stack deploy -c docker-compose.prod.yml remote-claude
```

This comprehensive Git configuration enables seamless integration with Git repositories, making it easy for remote-claude-code to manage projects with full version control capabilities.

## Implementation Notes

### Sprint 1 Deliverables (COMPLETED)

✅ **#001** - Wire protocol with JSON serialization  
✅ **#002** - HTTP transport layer with connection pooling  
✅ **#003** - FastAPI server with request routing  
✅ **#004** - Command executor with subprocess management  
✅ **#005** - End-to-end client-server integration  

### Next Steps (Future Sprints)

The following features are planned for upcoming sprints:

- **Authentication & Authorization**: Token-based auth system
- **Session Management**: Persistent client sessions
- **Reverse Proxy Integration**: Documentation for HTTPS setup
- **Configuration Management**: File-based configuration
- **Comprehensive Logging**: Structured logging with rotation
- **Monitoring**: Health checks and metrics
- **Advanced Security**: Sandboxing and access controls

## API Reference

### CommandRequest
```json
{
  "command": "echo",
  "args": ["Hello", "World"],
  "working_directory": "/tmp",
  "timeout": 300.0,
  "session_id": null
}
```

### CommandResponse
```json
{
  "request_id": "uuid-here",
  "status": "completed",
  "result": {
    "exit_code": 0,
    "execution_time": 0.123,
    "stdout": "Hello World\n",
    "stderr": "",
    "error_message": null
  }
}
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make changes following the coding standards
4. Run tests and linting
5. Submit a pull request

## License

This project is licensed under the MIT License.