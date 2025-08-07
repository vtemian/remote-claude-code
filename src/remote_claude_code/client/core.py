"""Core client functionality for remote claude-code execution."""

import logging
from typing import Optional

from ..common.constants import DEFAULT_HOST, DEFAULT_PORT
from ..common.exceptions import ConnectionError, ExecutionError
from ..common.logging import get_logger
from ..common.models import CommandRequest, CommandResponse, create_request_message, deserialize_command_response
from ..config.client import ClientConfig
from .transport import HTTPTransport


class RemoteClient:
    """Main client class for executing commands on remote claude-code servers."""
    
    def __init__(self, config: Optional[ClientConfig] = None, host: str = None, port: int = None):
        # Support both config object and legacy parameters
        if config:
            self.config = config
        else:
            # Create default config with legacy parameters
            from ..config.client import ClientConfig
            self.config = ClientConfig(
                server_host=host or DEFAULT_HOST,
                server_port=port or DEFAULT_PORT
            )
        
        self.logger = get_logger("client", level=self.config.log_level)
        base_url = self.config.get_server_url()
        self.transport = HTTPTransport(
            base_url=base_url,
            timeout=self.config.connection_timeout,
            auth_token=self.config.load_auth_token()
        )
        self.connected = False

    async def connect(self) -> None:
        """Establish connection to remote claude-code server.

        Raises:
            ConnectionError: If connection fails
        """
        try:
            await self.transport.connect()
            self.connected = True
            self.logger.info("Connected to remote claude-code server", 
                           server_url=self.config.get_server_url())
        except Exception as e:
            self.logger.error("Failed to connect to server", 
                            server_url=self.config.get_server_url(),
                            error=str(e))
            raise ConnectionError(f"Failed to connect to server: {e}") from e

    async def execute_command(
        self, 
        command: str, 
        args: list[str], 
        working_directory: Optional[str] = None,
        timeout: Optional[float] = None
    ) -> CommandResponse:
        """Execute a claude-code command on the remote server.

        Args:
            command: The claude-code command to execute
            args: Command line arguments
            working_directory: Optional working directory for command
            timeout: Optional timeout in seconds

        Returns:
            CommandResponse containing execution results

        Raises:
            ConnectionError: If not connected to server
            ExecutionError: If command fails on remote server
        """
        if not self.connected:
            await self.connect()

        try:
            # Create command request
            request = CommandRequest(
                command=command,
                args=args,
                working_directory=working_directory,
                timeout=timeout or 300.0
            )
            
            # Create message
            message = create_request_message(request)
            
            self.logger.info(f"Executing command: {command} {' '.join(args)}")
            
            # Send request and get response
            response_message = await self.transport.send_message(message)
            
            # Parse response
            if response_message.message_type != "command_response":
                raise ExecutionError(f"Unexpected response type: {response_message.message_type}")
            
            response = deserialize_command_response(response_message.payload)
            
            self.logger.info(f"Command completed with status: {response.status}")
            return response
            
        except Exception as e:
            self.logger.error(f"Command execution failed: {e}")
            if not isinstance(e, (ConnectionError, ExecutionError)):
                raise ExecutionError(f"Command execution failed: {e}") from e
            raise

    async def get_server_info(self) -> dict:
        """Get information about the remote server.
        
        Returns:
            Server information dictionary
        """
        if not self.connected:
            await self.connect()
            
        return await self.transport.get_server_info()

    async def disconnect(self) -> None:
        """Close connection to remote server."""
        if self.connected:
            await self.transport.disconnect()
            self.connected = False
            self.logger.info("Disconnected from remote server")
