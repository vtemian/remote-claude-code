"""Utility functions for serialization and common operations."""

import asyncio
import json
import os
import subprocess
import uuid
from datetime import datetime
from typing import Optional, Tuple

from .exceptions import ValidationError
from .models import Message


def serialize_message(message: Message) -> str:
    """Serialize a Message object to JSON string.

    Args:
        message: Message object to serialize

    Returns:
        JSON string representation

    Raises:
        ValidationError: If message cannot be serialized
    """
    try:
        data = {
            "message_type": message.message_type,
            "payload": message.payload,
            "message_id": message.message_id,
            "timestamp": message.timestamp.isoformat() if message.timestamp else None,
        }
        return json.dumps(data)
    except (TypeError, ValueError) as e:
        raise ValidationError(f"Failed to serialize message: {e}") from e


def deserialize_message(data: str) -> Message:
    """Deserialize JSON string to Message object.

    Args:
        data: JSON string to deserialize

    Returns:
        Message object

    Raises:
        ValidationError: If data cannot be deserialized
    """
    try:
        parsed = json.loads(data)
        timestamp = None
        if parsed.get("timestamp"):
            timestamp = datetime.fromisoformat(parsed["timestamp"])

        message = Message(
            message_type=parsed["message_type"],
            payload=parsed["payload"],
            message_id=parsed["message_id"],
        )
        if timestamp:
            message.timestamp = timestamp
        return message
    except (json.JSONDecodeError, KeyError, ValueError) as e:
        raise ValidationError(f"Failed to deserialize message: {e}") from e


def generate_request_id() -> str:
    """Generate a unique request ID.

    Returns:
        Unique request identifier
    """

    return str(uuid.uuid4())


def validate_command_args(command: str, args: list[str]) -> bool:
    """Validate command and arguments for basic safety.

    Args:
        command: Command to validate
        args: Command arguments to validate

    Returns:
        True if command appears safe, False otherwise
    """
    if not command or not isinstance(command, str):
        return False

    if not isinstance(args, list):
        return False

    # Basic security checks - prevent obvious dangerous patterns
    dangerous_patterns = [
        ";",
        "&&",
        "||",
        "|",
        ">",
        ">>",
        "<",
        "$(",
        "`",
        "rm -rf",
        "dd if=",
        "mkfs",
    ]

    full_command = f"{command} {' '.join(args)}"
    return all(pattern not in full_command for pattern in dangerous_patterns)


def sanitize_environment_vars(env_vars: dict[str, str]) -> dict[str, str]:
    """Sanitize environment variables for safe execution.

    Args:
        env_vars: Dictionary of environment variables

    Returns:
        Sanitized environment variables
    """
    if not env_vars:
        return {}

    # Remove potentially dangerous environment variables
    dangerous_vars = {
        "PATH",
        "LD_LIBRARY_PATH",
        "PYTHONPATH",
        "HOME",
        "USER",
        "SUDO_USER",
        "SHELL",
        "PWD",
    }

    return {
        key: value
        for key, value in env_vars.items()
        if key not in dangerous_vars and isinstance(value, str)
    }


async def check_claude_authentication(api_key: Optional[str] = None) -> Tuple[bool, str]:
    """Check if Claude CLI is authenticated and working.
    
    Args:
        api_key: Optional API key to test. If not provided, uses environment variable.
        
    Returns:
        Tuple of (is_authenticated, status_message)
    """
    try:
        # Set up environment with API key if provided
        env = dict(os.environ)
        if api_key:
            env["ANTHROPIC_API_KEY"] = api_key
        
        # Test claude authentication with a simple command
        process = await asyncio.create_subprocess_exec(
            "claude", "-p", "test", "--max-turns", "1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env
        )
        
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=10.0)
        
        if process.returncode == 0:
            return True, "Claude authentication successful"
        else:
            error_msg = stderr.decode('utf-8', errors='replace')
            if "authentication" in error_msg.lower() or "api key" in error_msg.lower():
                return False, f"Claude authentication failed: {error_msg.strip()}"
            else:
                return False, f"Claude command failed: {error_msg.strip()}"
                
    except FileNotFoundError:
        return False, "Claude CLI not found. Please install Claude CLI first."
    except asyncio.TimeoutError:
        return False, "Claude authentication check timed out"
    except Exception as e:
        return False, f"Error checking Claude authentication: {str(e)}"


def check_claude_authentication_sync(api_key: Optional[str] = None) -> Tuple[bool, str]:
    """Synchronous version of check_claude_authentication.
    
    Args:
        api_key: Optional API key to test. If not provided, uses environment variable.
        
    Returns:
        Tuple of (is_authenticated, status_message)
    """
    try:
        # Set up environment with API key if provided
        env = dict(os.environ)
        if api_key:
            env["ANTHROPIC_API_KEY"] = api_key
        
        # Test claude authentication with a simple command
        result = subprocess.run(
            ["claude", "-p", "test", "--max-turns", "1"],
            capture_output=True,
            text=True,
            env=env,
            timeout=10.0
        )
        
        if result.returncode == 0:
            return True, "Claude authentication successful"
        else:
            if "authentication" in result.stderr.lower() or "api key" in result.stderr.lower():
                return False, f"Claude authentication failed: {result.stderr.strip()}"
            else:
                return False, f"Claude command failed: {result.stderr.strip()}"
                
    except FileNotFoundError:
        return False, "Claude CLI not found. Please install Claude CLI first."
    except subprocess.TimeoutExpired:
        return False, "Claude authentication check timed out"
    except Exception as e:
        return False, f"Error checking Claude authentication: {str(e)}"


def get_claude_auth_setup_instructions() -> str:
    """Get instructions for setting up Claude authentication.
    
    Returns:
        Multi-line string with setup instructions
    """
    return """
Claude Authentication Setup Required

To use remote-claude-code, you need to set up Claude authentication:

1. Get your API key from the Anthropic Console:
   https://console.anthropic.com/

2. Set the ANTHROPIC_API_KEY environment variable:
   
   For Linux/macOS:
   export ANTHROPIC_API_KEY="your-api-key-here"
   
   For Windows:
   set ANTHROPIC_API_KEY=your-api-key-here
   
   Or add it to your shell profile (~/.bashrc, ~/.zshrc, etc.)

3. For Docker deployments:
   - Add ANTHROPIC_API_KEY to your docker-compose.yml environment section
   - Or pass it as an environment variable: docker run -e ANTHROPIC_API_KEY=your-key

4. Verify authentication works:
   claude -p "test" --max-turns 1

For more information, visit: https://docs.anthropic.com/en/docs/quickstart
""".strip()


def is_claude_auth_error(error_message: str) -> bool:
    """Check if an error message indicates a Claude authentication problem.
    
    Args:
        error_message: Error message to check
        
    Returns:
        True if this appears to be an authentication error
    """
    auth_indicators = [
        "authentication",
        "api key",
        "unauthorized",
        "401",
        "403",
        "invalid key",
        "missing key",
        "not authenticated",
    ]
    
    error_lower = error_message.lower()
    return any(indicator in error_lower for indicator in auth_indicators)
