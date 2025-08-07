# Remote Claude Code

> **Ultra-Simple Remote Execution for Claude Code** — A professional client-server architecture that makes claude-code commands available anywhere, with session persistence and seamless Git integration.

[![Version](https://img.shields.io/badge/version-0.7.0-blue.svg)](pyproject.toml)
[![Python](https://img.shields.io/badge/python-3.11+-green.svg)](https://python.org)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

## What is Remote Claude Code?

Remote Claude Code is a **tmux/screen-like** remote execution system for [claude-code](https://claude.ai/code), Anthropic's official CLI. It enables you to:

- **Execute claude-code commands on remote servers** with full session persistence
- **Maintain continuous conversations** that survive disconnects and reconnects
- **Seamlessly manage Git repositories** with server-wide configuration
- **Use a simple 4-command CLI** that feels natural and intuitive

### Key Features

🚀 **Ultra-Simple CLI**: Just 4 commands — `list`, `create`, `info`, `execute`  
🔄 **Session Persistence**: One persistent session per project, like tmux  
🎯 **Interactive REPL**: Professional Claude-like interface with rich features  
⌨️  **Keyboard Shortcuts**: Familiar shortcuts including Ctrl+D to detach  
🔧 **Git Integration**: Clone repositories, automatic git init, server-wide config  
🐳 **Docker Ready**: Production-ready containerization with health checks  
🔐 **Security First**: Optional authentication, command whitelisting, resource limits  

## Quick Start

### 1. Installation

**Using uvx (Recommended - No Installation Required):**
```bash
# Run directly without installing
uvx remote-claude-code client --help
uvx remote-claude-code server --help
```

**Using pip/uv:**
```bash
# Install globally
uv pip install remote-claude-code

# Or for development
git clone <repository-url>
cd remote-claude-code
make install-dev
```

**Using Docker:**
```bash
# Run server container
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -e ANTHROPIC_API_KEY="your-api-key" \
  vtemian/remote-claude-code:latest
```

### 2. Start the Server

```bash
# Start server with Claude authentication
export ANTHROPIC_API_KEY="your-anthropic-api-key"
uvx remote-claude-code server start --host 0.0.0.0 --port 8080

# Verify server is running
curl http://localhost:8080/health
```

### 3. Configure the Client

```bash
# Interactive configuration
uvx remote-claude-code client config --init
# Follow the prompts to set server address, port, and auth settings
```

### 4. Create and Use Projects

```bash
# Create a new project from Git repository
uvx remote-claude-code client create --name "my-app" --git "user/repo"

# Or create a new project with git init
uvx remote-claude-code client create --name "my-app"

# List all projects
uvx remote-claude-code client list

# Start interactive session (REPL mode)
uvx remote-claude-code client execute my-app

# One-shot command
uvx remote-claude-code client execute my-app --command "help with Python setup"
```

## The 4-Command CLI

Remote Claude Code is designed around simplicity. There are only **4 essential commands**:

### 1. `list` - Show all projects
```bash
uvx remote-claude-code client list
```
Lists all available projects on the server with their status.

### 2. `create` - Create new projects
```bash
# From existing Git repository
uvx remote-claude-code client create --name "my-project" --git "github.com/user/repo"

# New project with automatic git init
uvx remote-claude-code client create --name "my-project"
```

### 3. `info` - Get project details
```bash
uvx remote-claude-code client info my-project
```
Shows detailed information about a specific project.

### 4. `execute` - Run commands with Claude
```bash
# Interactive REPL mode (default)
uvx remote-claude-code client execute my-project

# One-shot command
uvx remote-claude-code client execute my-project --command "review my code"
```

## Session Management - The Magic

**Remote Claude Code works like tmux or screen** - each project has **one persistent session** that survives disconnects:

### Seamless Session Continuity

```bash
# First time - creates new session
uvx remote-claude-code client execute my-project
> Started new session for my-project
> You: "Create a Python web app"
> Claude: "I'll help you create a Python web app..."
> You: "Thanks!" 
> # Press Ctrl+D to detach
> Session detached

# Later - automatically reattaches to same session
uvx remote-claude-code client execute my-project  
> Resumed session (attachment #2)
> 15 messages in conversation history
> You: "Now add authentication"  # Full context preserved!
```

### No Explicit Session Management

- **Automatic attachment**: Always connects to the latest session
- **Persistent history**: Full conversation context maintained
- **Seamless reconnection**: Network issues don't break your flow
- **One session per project**: Simple, predictable behavior

## Interactive REPL Features

The REPL mode provides a rich, Claude-like experience:

### Special Commands
- `/exit` - Exit the REPL
- `/clear` - Clear screen (preserves history)
- `/help` - Show available commands
- `/project` - Show current project info
- `/detach` - Detach from session (same as Ctrl+D)

### Keyboard Shortcuts
- **Ctrl+D** - Detach from session (like screen/tmux)
- **Ctrl+C** - Cancel current input
- **↑/↓** - Navigate command history
- **Tab** - Command completion for special commands

### Rich Output
- **Syntax highlighting** for code blocks
- **Progress indicators** during command execution
- **Session status** display on attach/detach
- **Real-time streaming** of command output

## Git Integration

Remote Claude Code includes comprehensive Git support:

### Server-Wide Git Configuration

Configure Git once on the server for all projects:

```bash
# Configure via environment variables
export REMOTE_CLAUDE_SERVER_GIT_USER_NAME="Your Name"
export REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="your@email.com"
export REMOTE_CLAUDE_SERVER_GIT_PROVIDER="github"  # or gitlab, bitbucket
export REMOTE_CLAUDE_SERVER_GIT_TOKEN="your-personal-access-token"
```

### Repository Support

Create projects from various Git sources:

```bash
# GitHub repositories
uvx remote-claude-code client create --name "my-app" --git "user/repo"
uvx remote-claude-code client create --name "my-app" --git "https://github.com/user/repo.git"

# GitLab repositories  
uvx remote-claude-code client create --name "my-app" --git "https://gitlab.com/user/repo.git"

# Private repositories (with token configured)
uvx remote-claude-code client create --name "my-app" --git "https://github.com/company/private-repo.git"
```

### Automatic Git Initialization

Projects created without `--git` get automatic Git setup:
- `git init` automatically run
- Initial commit created
- Default branch set to `main`
- Server-wide Git config applied

## Configuration

### Client Configuration

```bash
# Interactive setup
uvx remote-claude-code client config --init

# Show current configuration
uvx remote-claude-code client config --show
```

**Configuration file:** `~/.config/remote-claude-code/client.toml`

```toml
server_host = "localhost"
server_port = 8080
connection_timeout = 30.0
read_timeout = 60.0
max_retries = 3
auto_reconnect = true
auth_token = ""  # Optional
```

### Server Configuration

**Environment Variables (Docker-friendly):**
```bash
# Core settings
REMOTE_CLAUDE_SERVER_HOST=0.0.0.0
REMOTE_CLAUDE_SERVER_PORT=8080

# Git integration
REMOTE_CLAUDE_SERVER_GIT_USER_NAME="Your Name"
REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="your@email.com"
REMOTE_CLAUDE_SERVER_GIT_PROVIDER=github
REMOTE_CLAUDE_SERVER_GIT_TOKEN=your-token

# Security (optional)
REMOTE_CLAUDE_SERVER_REQUIRE_AUTHENTICATION=false
REMOTE_CLAUDE_SERVER_AUTH_TOKENS_FILE=/path/to/tokens.txt

# Performance
REMOTE_CLAUDE_SERVER_MAX_CONCURRENT_EXECUTIONS=5
REMOTE_CLAUDE_SERVER_DEFAULT_COMMAND_TIMEOUT=300.0
```

## Docker Deployment

### Quick Start with Docker

```bash
# Start server with Docker
docker run -d \
  --name remote-claude-server \
  -p 8080:8080 \
  -e ANTHROPIC_API_KEY="your-claude-api-key" \
  -e REMOTE_CLAUDE_SERVER_GIT_USER_NAME="Your Name" \
  -e REMOTE_CLAUDE_SERVER_GIT_USER_EMAIL="your@email.com" \
  -e REMOTE_CLAUDE_SERVER_GIT_PROVIDER="github" \
  -e REMOTE_CLAUDE_SERVER_GIT_TOKEN="your-github-token" \
  -v remote-claude-data:/app/data \
  vtemian/remote-claude-code:latest
```

### Docker Compose

**docker-compose.yml:**
```yaml
version: '3.8'

services:
  remote-claude-server:
    image: vtemian/remote-claude-code:latest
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
      
      # Optional authentication
      REMOTE_CLAUDE_SERVER_REQUIRE_AUTHENTICATION: "false"
    volumes:
      - remote-claude-data:/app/data
      - remote-claude-logs:/app/logs
    restart: unless-stopped
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
      interval: 30s
      timeout: 5s
      retries: 3

volumes:
  remote-claude-data:
  remote-claude-logs:
```

**Environment file (.env):**
```bash
ANTHROPIC_API_KEY=your-claude-api-key-here
GIT_USER_NAME=Your Name
GIT_USER_EMAIL=your.email@example.com
GIT_PROVIDER=github
GIT_TOKEN=your-github-personal-access-token
```

### Production Deployment with HTTPS

Use a reverse proxy for HTTPS:

**nginx configuration:**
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
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

## Architecture

Remote Claude Code uses a clean client-server architecture:

```
┌─────────────────┐   HTTP/JSON   ┌─────────────────┐
│                 │   Messages    │                 │
│   Client CLI    │◄─────────────►│  FastAPI Server │
│                 │               │                 │
├─────────────────┤               ├─────────────────┤
│ • REPL Interface│               │ • Session Mgmt  │
│ • Transport     │               │ • Command Exec  │
│ • Session Mgmt  │               │ • Git Integration│
│ • Config Mgmt   │               │ • Project Mgmt  │
└─────────────────┘               └─────────────────┘
```

### Key Components

**Client Side:**
- **CLI Interface**: Typer-based commands with rich output
- **REPL**: Interactive prompt-toolkit based session
- **Transport**: Robust HTTP client with retries and connection pooling
- **Session Management**: Automatic attach/detach handling

**Server Side:**
- **FastAPI Application**: High-performance async HTTP server
- **Project Management**: Git-integrated project lifecycle
- **Session Persistence**: Per-project conversation state
- **Command Execution**: Secure subprocess management with claude-code
- **Git Integration**: Clone, init, and repository management

## Authentication & Security

### Claude API Authentication

**Required**: Claude API key for server operation:

```bash
# Set environment variable
export ANTHROPIC_API_KEY="your-api-key-from-anthropic-console"

# Or in server configuration
claude_api_key = "your-api-key-here"
```

### Server Authentication (Optional)

Server authentication is **disabled by default** for easy setup:

```bash
# Enable authentication
export REMOTE_CLAUDE_SERVER_REQUIRE_AUTHENTICATION=true
export REMOTE_CLAUDE_SERVER_AUTH_TOKENS_FILE=/path/to/tokens.txt

# Create tokens file
echo "secret-token-1" > tokens.txt
echo "secret-token-2" >> tokens.txt
```

**Use with client:**
```bash
uvx remote-claude-code client --token secret-token-1 list
```

### Security Features

- **Command Whitelisting**: Only claude-code related commands allowed
- **Process Isolation**: Commands run in isolated subprocesses  
- **Resource Limits**: Configurable concurrency and timeout controls
- **Input Validation**: Comprehensive request validation
- **Optional Authentication**: Token-based access control
- **Network Security**: HTTP-only server (use reverse proxy for HTTPS)

## Development

### Project Structure

```
src/remote_claude_code/
├── main.py              # Unified CLI entry point
├── cli/
│   ├── client.py       # Client commands
│   └── server.py       # Server commands
├── client/
│   ├── core.py         # RemoteClient implementation
│   ├── repl.py         # Interactive REPL
│   ├── session.py      # Session management
│   └── transport.py    # HTTP transport
├── server/
│   ├── core.py         # Server implementation
│   ├── executor.py     # Command execution
│   ├── handlers.py     # FastAPI handlers
│   └── projects.py     # Project management
├── common/
│   ├── models.py       # Data models
│   ├── exceptions.py   # Custom exceptions
│   └── utils.py        # Shared utilities
└── config/
    ├── client.py       # Client configuration
    └── server.py       # Server configuration
```

### Development Setup

```bash
# Clone and setup
git clone <repository-url>
cd remote-claude-code

# Install development dependencies
make install-dev

# Run code quality checks
make check  # format + lint + test

# Start development server
make docker-dev
```

### Development Commands

```bash
# Code formatting
make format

# Linting
make lint  

# Testing
make test

# Docker development
make docker-dev     # Start dev container
make docker-logs    # View logs
make docker-stop    # Stop containers

# Build and packaging
make build          # Build package
make clean          # Clean artifacts
```

## Examples & Use Cases

### Software Development Workflow

```bash
# 1. Create project from GitHub repo
uvx remote-claude-code client create --name "web-app" --git "your-org/web-app"

# 2. Start interactive development session
uvx remote-claude-code client execute web-app

# In REPL:
> "Review the current codebase and suggest improvements"
> "Add user authentication to this Flask app" 
> "Help me debug this API endpoint"
> "Create comprehensive tests for the user module"
> Ctrl+D  # Detach but preserve session

# 3. Later - resume exactly where you left off
uvx remote-claude-code client execute web-app
> "Now let's deploy this to production"  # Full context maintained!
```

### Code Review & Collaboration

```bash
# Create project for code review
uvx remote-claude-code client create --name "feature-review" --git "company/repo"

# Start review session
uvx remote-claude-code client execute feature-review

# In REPL:
> "Review the latest commits for security issues"
> "Analyze performance bottlenecks in the new feature"  
> "Generate documentation for the API changes"
> /detach

# Team member can continue the same session
uvx remote-claude-code client execute feature-review
> "Add the suggested unit tests from the previous review"
```

### Learning & Experimentation

```bash
# Create learning project
uvx remote-claude-code client create --name "learning-rust"

# Extended learning session
uvx remote-claude-code client execute learning-rust

# Session survives days/weeks of learning:
> "Teach me Rust basics with hands-on examples"
> # Next day: session remembered everything!
> "Now show me advanced memory management in Rust"
> # Week later: full context still available
> "Help me build a CLI tool using what we've learned"
```

## Troubleshooting

### Common Issues

**Connection Refused:**
```bash
# Check server is running
curl http://localhost:8080/health

# Check client configuration
uvx remote-claude-code client config --show

# Test connectivity
uvx remote-claude-code client info --verbose
```

**Authentication Errors:**
```bash
# Verify Claude API key
echo $ANTHROPIC_API_KEY

# Test claude-code directly
claude --version
claude -p "test" --max-turns 1

# Check server authentication status
uvx remote-claude-code server status
```

**Git Issues:**
```bash
# Check Git configuration
git config --global --list

# Test repository access
git clone https://github.com/user/repo.git

# Verify Git token permissions
curl -H "Authorization: token YOUR_GITHUB_TOKEN" https://api.github.com/user
```

### Debug Mode

```bash
# Enable verbose client output
uvx remote-claude-code client --verbose list

# Enable server debug logging
REMOTE_CLAUDE_SERVER_LOG_LEVEL=DEBUG uvx remote-claude-code server start

# Docker debug mode
docker-compose -f docker-compose.yml -f docker-compose.dev.yml up
```

## Contributing

We welcome contributions! Here's how to get started:

1. **Fork the repository**
2. **Create a feature branch**: `git checkout -b feature/amazing-feature`
3. **Make your changes** following our coding standards
4. **Run tests**: `make check`
5. **Commit your changes**: `git commit -m "Add amazing feature"`
6. **Push to your branch**: `git push origin feature/amazing-feature`
7. **Open a Pull Request**

### Development Guidelines

- Follow Python PEP 8 style guidelines
- Add type hints to all functions
- Write comprehensive docstrings
- Include tests for new features
- Update documentation as needed

### Code Quality

We use modern Python tooling:
- **ruff** for formatting and linting
- **mypy** for type checking  
- **pytest** for testing
- **uv** for dependency management

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.

## Support

- **Documentation**: This README covers all major use cases
- **Issues**: Report bugs and feature requests on GitHub
- **Discussions**: Join community discussions on GitHub Discussions

---

**Remote Claude Code** - Making claude-code accessible everywhere, with the simplicity of 4 commands and the power of persistent sessions.