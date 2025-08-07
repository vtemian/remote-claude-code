"""Constants used throughout the remote claude-code system."""

# Network configuration
DEFAULT_PORT = 8080
DEFAULT_HOST = "localhost"
MAX_MESSAGE_SIZE = 1024 * 1024  # 1MB
PROTOCOL_VERSION = "1.0"

# Timeouts (in seconds)
DEFAULT_COMMAND_TIMEOUT = 300.0  # 5 minutes
DEFAULT_CONNECTION_TIMEOUT = 30.0
DEFAULT_READ_TIMEOUT = 60.0

# Security limits
MAX_CONCURRENT_EXECUTIONS = 5
MAX_COMMAND_LENGTH = 1000
MAX_ARGS_COUNT = 100
MAX_ARG_LENGTH = 500
MAX_ENVIRONMENT_VARS = 50

# Output handling
MAX_OUTPUT_CHUNK_SIZE = 8192  # 8KB
OUTPUT_BUFFER_SIZE = 65536  # 64KB
MAX_TOTAL_OUTPUT_SIZE = 10 * 1024 * 1024  # 10MB

# Session management
SESSION_TIMEOUT = 3600.0  # 1 hour
MAX_SESSIONS_PER_CLIENT = 5
SESSION_CLEANUP_INTERVAL = 300.0  # 5 minutes

# Supported claude commands (whitelist approach)
ALLOWED_COMMANDS = {
    "claude",  # primary claude CLI command
    "cc",      # common alias
    "echo",    # for testing/demo purposes
    "cat",     # for piping file content to claude
    "head",    # for partial file content
    "tail",    # for partial file content
    "git",     # git version control operations
}

# File system constraints
MAX_WORKING_DIR_DEPTH = 10
ALLOWED_WORKING_DIR_PATTERNS = [
    "/tmp/*",
    "/home/*/projects/*",
    "/opt/projects/*",
    "/workspace/*",
]

# Authentication
TOKEN_EXPIRY_TIME = 3600  # 1 hour
MAX_AUTH_ATTEMPTS = 3
AUTH_LOCKOUT_TIME = 300  # 5 minutes

# Claude CLI configuration
CLAUDE_OUTPUT_FORMATS = {
    "text",
    "json", 
    "stream-json",
}

CLAUDE_DEFAULT_OUTPUT_FORMAT = "text"
CLAUDE_MAX_TURNS = 50
CLAUDE_DEFAULT_TIMEOUT = 600.0  # 10 minutes for claude commands
