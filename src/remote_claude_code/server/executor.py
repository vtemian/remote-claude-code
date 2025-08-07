"""Command execution engine for claude commands."""

import asyncio
import json
import logging
import os
import shlex
import time
from pathlib import Path
from typing import Optional

from ..common.constants import (
    ALLOWED_COMMANDS, 
    CLAUDE_OUTPUT_FORMATS,
    DEFAULT_COMMAND_TIMEOUT,
)
from ..common.exceptions import ExecutionError, SecurityError, TimeoutError
from ..common.logging import get_logger
from ..common.models import CommandRequest, ExecutionResult
from ..common.utils import is_claude_auth_error, get_claude_auth_setup_instructions
from ..config.server import ServerConfig


class CommandExecutor:
    """Simple executor for claude commands.
    
    Provides command execution with timeout, error handling, and special
    processing for claude CLI commands including piping support.
    """
    
    def __init__(self, config: Optional[ServerConfig] = None, max_concurrent: int = None):
        if config:
            self.config = config
            self.max_concurrent = config.max_concurrent_executions
        else:
            # Create minimal config for backward compatibility
            from ..config.server import ServerConfig
            self.config = ServerConfig()
            self.max_concurrent = max_concurrent or 5
        
        self.logger = get_logger("executor", level=self.config.log_level)
        self._running_processes = {}
        self._semaphore = asyncio.Semaphore(self.max_concurrent)

    async def execute_command(self, request: CommandRequest) -> ExecutionResult:
        """Execute a claude command.

        Args:
            request: Command request containing command, args, and options

        Returns:
            ExecutionResult with output and exit code

        Raises:
            ExecutionError: If command execution fails
            SecurityError: If command violates security constraints
            TimeoutError: If command exceeds timeout
        """
        # Validate security constraints
        self._validate_command(request)
        
        # Use semaphore to limit concurrent executions
        async with self._semaphore:
            # Check for piped commands first
            source_request, claude_request = self._detect_piped_input(request)
            
            if source_request is not None and claude_request is not None:
                # This is a piped command like "cat file.py | claude -p 'explain'"
                return await self._execute_piped_command(source_request, claude_request)
            
            # Regular command execution
            if self._is_claude_command(request.command):
                # Transform claude commands to use proper CLI interface
                transformed_request = self._transform_claude_request(request)
                return await self._run_command(transformed_request)
            elif self._is_git_command(request.command):
                # Git commands execute in project context if available
                return await self._run_command(request)
            else:
                # Other allowed commands execute normally
                return await self._run_command(request)

    def _validate_command(self, request: CommandRequest) -> None:
        """Validate command against security constraints.
        
        Args:
            request: Command request to validate
            
        Raises:
            SecurityError: If command is not allowed
        """
        # Check allowed commands (use config if available, fallback to constants)
        allowed_commands = getattr(self.config, 'forbidden_commands', None)
        if allowed_commands is not None:
            if not self.config.is_command_allowed(request.command):
                self.logger.warning("Forbidden command attempted", 
                                  command=request.command,
                                  forbidden_commands=self.config.forbidden_commands)
                raise SecurityError(f"Command '{request.command}' is forbidden by security policy")
        else:
            # Fallback to hardcoded allowed commands
            if request.command not in ALLOWED_COMMANDS:
                self.logger.warning("Disallowed command attempted", command=request.command)
                raise SecurityError(f"Command '{request.command}' is not allowed")
        
        # Check working directory constraints
        if request.working_directory and hasattr(self.config, 'is_working_dir_allowed'):
            if not self.config.is_working_dir_allowed(request.working_directory):
                self.logger.warning("Forbidden working directory attempted", 
                                  working_dir=request.working_directory)
                raise SecurityError(f"Working directory '{request.working_directory}' is not allowed")
        
        self.logger.debug("Command validation passed", command=request.command)

    def _is_claude_command(self, command: str) -> bool:
        """Check if the command is a claude CLI command."""
        return command in {"claude", "cc"}

    def _is_git_command(self, command: str) -> bool:
        """Check if the command is a git command."""
        return command == "git"

    def _transform_claude_request(self, request: CommandRequest) -> CommandRequest:
        """Transform a claude command request to use proper CLI interface.
        
        This method handles:
        1. Adding -p flag for programmatic mode if needed
        2. Setting default output format 
        3. Adding other claude-specific flags
        4. Handling piped input scenarios
        """
        if not self._is_claude_command(request.command):
            return request
            
        # Create a new request with transformed args
        new_args = list(request.args)
        
        # Check if this looks like a simple prompt (no flags provided)
        has_flags = any(arg.startswith('-') for arg in new_args)
        
        if not has_flags and new_args:
            # Simple case: claude "some prompt" -> claude -p "some prompt"
            if self.config.claude_auto_add_programmatic_flag:
                new_args = ["-p"] + new_args
        
        # Add default output format if not specified
        if "--output-format" not in new_args and "-o" not in new_args:
            new_args.extend(["--output-format", self.config.claude_default_output_format])
            
        # Add verbose flag if enabled in config
        if self.config.claude_enable_verbose and "--verbose" not in new_args and "-v" not in new_args:
            new_args.append("--verbose")
            
        # Create new request with modified args
        return CommandRequest(
            command=request.command,
            args=new_args,
            working_directory=request.working_directory,
            environment=request.environment,
            timeout=request.timeout or self.config.claude_default_timeout,
            session_id=request.session_id
        )

    def _detect_piped_input(self, request: CommandRequest) -> tuple[CommandRequest | None, CommandRequest | None]:
        """Detect if this is a piped command like 'cat file.py | claude -p "explain"'.
        
        Returns:
            Tuple of (source_request, claude_request) where both are CommandRequests
            for piped execution, or (None, None) if no piping is needed.
        """
        # Check if we have a pipe character in the command or args
        full_command = f"{request.command} {' '.join(request.args)}"
        
        if "|" not in full_command:
            return None, None
            
        # Split on pipe to get the source command and claude command
        parts = full_command.split("|", 1)
        if len(parts) != 2:
            return None, None
            
        source_cmd = parts[0].strip()
        claude_cmd = parts[1].strip()
        
        # Parse the source command
        source_parts = shlex.split(source_cmd)
        if not source_parts:
            return None, None
            
        # Validate the source command is allowed
        if source_parts[0] not in ALLOWED_COMMANDS:
            raise SecurityError(f"Source command '{source_parts[0]}' in pipe is not allowed")
            
        # Parse the claude command part
        claude_parts = shlex.split(claude_cmd)
        if not claude_parts or not self._is_claude_command(claude_parts[0]):
            return None, None
            
        # We have a valid pipe scenario, so we need to:
        # 1. Execute the source command to get its output
        # 2. Use that output as stdin for the claude command
        
        # Create a request for the source command
        source_request = CommandRequest(
            command=source_parts[0],
            args=source_parts[1:],
            working_directory=request.working_directory,
            environment=request.environment,
            timeout=30.0,  # Short timeout for source commands
        )
        
        # Create a request for the claude command
        claude_request = CommandRequest(
            command=claude_parts[0],
            args=claude_parts[1:],
            working_directory=request.working_directory,
            environment=request.environment,
            timeout=request.timeout,
            session_id=request.session_id,
        )
        
        return source_request, claude_request
        
    async def _execute_piped_command(self, source_request: CommandRequest, 
                                   claude_request: CommandRequest) -> ExecutionResult:
        """Execute a piped command where source output goes to claude stdin."""
        
        # First execute the source command
        source_result = await self._run_command_internal(source_request)
        
        if source_result.exit_code != 0:
            # Source command failed, return its result
            return source_result
            
        # Transform the claude request
        transformed_claude_request = self._transform_claude_request(claude_request)
        
        # Execute claude with the source output as stdin
        return await self._run_command_with_stdin(
            transformed_claude_request, 
            source_result.stdout
        )

    async def _run_command_with_stdin(self, request: CommandRequest, stdin_input: str) -> ExecutionResult:
        """Execute a command with specific stdin input."""
        start_time = time.time()
        timeout = request.timeout or DEFAULT_COMMAND_TIMEOUT
        
        # Prepare command and environment
        cmd = [request.command] + request.args
        env = dict(os.environ)
        if request.environment:
            env.update(request.environment)
        
        # Add Claude API key to environment if available
        if self._is_claude_command(request.command) and self.config.claude_api_key:
            env["ANTHROPIC_API_KEY"] = self.config.claude_api_key
            
        # Set working directory
        cwd = None
        if request.working_directory:
            cwd = Path(request.working_directory)
            if not cwd.exists():
                raise ExecutionError(f"Working directory does not exist: {cwd}")

        self.logger.info("Executing command with stdin", 
                         command=cmd,
                         working_directory=str(cwd) if cwd else None,
                         timeout=timeout,
                         stdin_length=len(stdin_input))
        
        try:
            # Create subprocess with stdin pipe
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=cwd
            )
            
            # Send input and wait for completion with timeout
            try:
                stdout_data, stderr_data = await asyncio.wait_for(
                    process.communicate(input=stdin_input.encode('utf-8')),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                # Kill the process if it times out
                process.kill()
                await process.wait()
                raise TimeoutError(f"Command timed out after {timeout} seconds")
            
            # Decode output
            stdout = stdout_data.decode('utf-8', errors='replace') if stdout_data else ""
            stderr = stderr_data.decode('utf-8', errors='replace') if stderr_data else ""
            
            execution_time = time.time() - start_time
            
            result = ExecutionResult(
                exit_code=process.returncode or 0,
                execution_time=execution_time,
                stdout=stdout,
                stderr=stderr
            )
            
            # Parse JSON output if claude returned JSON format
            if (self._is_claude_command(request.command) and 
                "--output-format" in request.args):
                
                format_idx = request.args.index("--output-format")
                if format_idx + 1 < len(request.args) and request.args[format_idx + 1] == "json":
                    result = self._parse_claude_json_output(result)
            
            if result.exit_code != 0:
                result.error_message = f"Command failed with exit code {result.exit_code}"
                
                # Check for authentication errors and provide helpful guidance
                if self._is_claude_command(request.command) and is_claude_auth_error(result.stderr):
                    result.error_message += "\n\nClaude Authentication Error:\n" + get_claude_auth_setup_instructions()
                    self.logger.error("Claude authentication error detected", 
                                    stderr=result.stderr,
                                    exit_code=result.exit_code)
                
                self.logger.warning("Command with stdin failed", 
                                  exit_code=result.exit_code,
                                  execution_time=execution_time,
                                  error_message=result.error_message)
            else:
                self.logger.info("Command with stdin completed successfully", 
                               execution_time=execution_time,
                               stdout_length=len(result.stdout),
                               stderr_length=len(result.stderr))
            
            return result
            
        except FileNotFoundError:
            raise ExecutionError(f"Command not found: {request.command}")
        except PermissionError:
            raise ExecutionError(f"Permission denied executing command: {request.command}")
        except Exception as e:
            self.logger.error("Unexpected error executing command with stdin", 
                            command=request.command,
                            error=str(e),
                            error_type=e.__class__.__name__)
            raise ExecutionError(f"Unexpected error executing command: {e}")

    def _parse_claude_json_output(self, result: ExecutionResult) -> ExecutionResult:
        """Parse JSON output from claude CLI when using --output-format json."""
        if not result.stdout:
            return result
            
        try:
            # Try to parse as JSON
            json_output = json.loads(result.stdout)
            
            # Claude JSON output typically has a structure like:
            # {"response": "the actual response", "metadata": {...}}
            # We'll extract the main response if available
            if isinstance(json_output, dict):
                if "response" in json_output:
                    # Replace stdout with just the response content for cleaner output
                    result.stdout = json_output["response"]
                elif "content" in json_output:
                    result.stdout = json_output["content"]
                # Keep the full JSON in stderr for debugging if needed
                if not result.stderr:
                    result.stderr = f"Full JSON output: {json.dumps(json_output, indent=2)}"
                    
        except json.JSONDecodeError:
            # If it's not valid JSON, just leave it as-is
            self.logger.debug("Could not parse claude output as JSON", 
                            stdout_preview=result.stdout[:100])
            
        return result

    async def _run_command_internal(self, request: CommandRequest) -> ExecutionResult:
        """Internal method to run a command without transformation."""
        return await self._run_command(request)

    async def _run_command(self, request: CommandRequest) -> ExecutionResult:
        """Execute the command using asyncio subprocess.
        
        Args:
            request: Command request to execute
            
        Returns:
            ExecutionResult with output and exit code
        """
        start_time = time.time()
        timeout = request.timeout or DEFAULT_COMMAND_TIMEOUT
        
        # Prepare command and environment
        cmd = [request.command] + request.args
        env = dict(os.environ)
        if request.environment:
            env.update(request.environment)
        
        # Add Claude API key to environment if available
        if self._is_claude_command(request.command) and self.config.claude_api_key:
            env["ANTHROPIC_API_KEY"] = self.config.claude_api_key
            
        # Set working directory
        cwd = None
        if request.working_directory:
            cwd = Path(request.working_directory)
            if not cwd.exists():
                raise ExecutionError(f"Working directory does not exist: {cwd}")

        self.logger.info("Executing command", 
                         command=cmd,
                         working_directory=str(cwd) if cwd else None,
                         timeout=timeout)
        
        try:
            # Create subprocess
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
                cwd=cwd
            )
            
            # Wait for completion with timeout
            try:
                stdout_data, stderr_data = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                # Kill the process if it times out
                process.kill()
                await process.wait()
                raise TimeoutError(f"Command timed out after {timeout} seconds")
            
            # Decode output
            stdout = stdout_data.decode('utf-8', errors='replace') if stdout_data else ""
            stderr = stderr_data.decode('utf-8', errors='replace') if stderr_data else ""
            
            execution_time = time.time() - start_time
            
            result = ExecutionResult(
                exit_code=process.returncode or 0,
                execution_time=execution_time,
                stdout=stdout,
                stderr=stderr
            )
            
            # Parse JSON output if claude returned JSON format
            if (self._is_claude_command(request.command) and 
                "--output-format" in request.args):
                
                format_idx = request.args.index("--output-format")
                if format_idx + 1 < len(request.args) and request.args[format_idx + 1] == "json":
                    result = self._parse_claude_json_output(result)
            
            if result.exit_code != 0:
                result.error_message = f"Command failed with exit code {result.exit_code}"
                
                # Check for authentication errors and provide helpful guidance
                if self._is_claude_command(request.command) and is_claude_auth_error(result.stderr):
                    result.error_message += "\n\nClaude Authentication Error:\n" + get_claude_auth_setup_instructions()
                    self.logger.error("Claude authentication error detected", 
                                    stderr=result.stderr,
                                    exit_code=result.exit_code)
                
                self.logger.warning("Command failed", 
                                  exit_code=result.exit_code,
                                  execution_time=execution_time,
                                  error_message=result.error_message)
            else:
                self.logger.info("Command completed successfully", 
                               execution_time=execution_time,
                               stdout_length=len(result.stdout),
                               stderr_length=len(result.stderr))
            
            return result
            
        except FileNotFoundError:
            raise ExecutionError(f"Command not found: {request.command}")
        except PermissionError:
            raise ExecutionError(f"Permission denied executing command: {request.command}")
        except Exception as e:
            self.logger.error("Unexpected error executing command", 
                            command=request.command,
                            error=str(e),
                            error_type=e.__class__.__name__)
            raise ExecutionError(f"Unexpected error executing command: {e}")

    async def shutdown(self) -> None:
        """Shutdown the executor and clean up resources."""
        self.logger.info("Shutting down command executor")
        
        # Wait for all running processes to complete or terminate them
        if self._running_processes:
            self.logger.info("Waiting for running processes to complete", 
                           process_count=len(self._running_processes))
            
            # Give processes a chance to complete gracefully
            await asyncio.sleep(2)
            
            # Force terminate any remaining processes
            for process_id, process in list(self._running_processes.items()):
                if process and process.returncode is None:
                    try:
                        process.terminate()
                        await asyncio.wait_for(process.wait(), timeout=5)
                    except (ProcessLookupError, asyncio.TimeoutError):
                        try:
                            process.kill()
                        except ProcessLookupError:
                            pass
                    finally:
                        self._running_processes.pop(process_id, None)
        
        self.logger.info("Command executor shutdown complete")

