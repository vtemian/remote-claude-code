"""Core server functionality for remote claude-code execution."""

import asyncio
import logging
from typing import Optional

import uvicorn

from ..common.constants import DEFAULT_HOST, DEFAULT_PORT
from ..common.exceptions import ServerStartError
from ..common.logging import get_logger
from ..common.project_session import get_project_session_manager
from ..common.utils import check_claude_authentication, get_claude_auth_setup_instructions
from ..config.server import ServerConfig
from .executor import CommandExecutor
from .handlers import create_app
from .projects import ProjectManager


class RemoteServer:
    """Main server class for handling remote claude-code execution requests."""
    
    def __init__(self, config: Optional[ServerConfig] = None, host: str = None, port: int = None):
        # Support both config object and legacy parameters
        if config:
            self.config = config
        else:
            # Create default config with legacy parameters
            from ..config.server import ServerConfig
            self.config = ServerConfig(
                host=host or DEFAULT_HOST,
                port=port or DEFAULT_PORT
            )
        
        self.logger = get_logger("server", level=self.config.log_level)
        self.executor = CommandExecutor(config=self.config)
        self.project_manager = ProjectManager(config=self.config) if self.config.enable_project_management else None
        self.project_session_manager = get_project_session_manager() if self.config.enable_project_management else None
        self.app = None
        self.is_running = False
        self.claude_auth_status = None

    async def start(self) -> None:
        """Start the server and begin accepting client connections.

        Raises:
            ServerStartError: If server fails to start
        """
        try:
            # Check Claude authentication if enabled
            if self.config.claude_check_auth_on_startup:
                self.logger.info("Checking Claude authentication status")
                auth_status, auth_message = await check_claude_authentication(self.config.claude_api_key)
                self.claude_auth_status = (auth_status, auth_message)
                
                if not auth_status:
                    if self.config.claude_require_auth:
                        self.logger.error("Claude authentication required but failed", 
                                        error=auth_message)
                        self.logger.error("Setup instructions:\n" + get_claude_auth_setup_instructions())
                        raise ServerStartError(f"Claude authentication failed: {auth_message}")
                    else:
                        self.logger.warning("Claude authentication failed but not required", 
                                          error=auth_message)
                else:
                    self.logger.info("Claude authentication successful")
            
            # Create FastAPI app and inject dependencies
            self.app = create_app(config=self.config)
            self.app.state.executor = self.executor
            self.app.state.config = self.config
            self.app.state.claude_auth_status = self.claude_auth_status
            self.app.state.project_manager = self.project_manager
            self.app.state.project_session_manager = self.project_session_manager
            
            # Start session manager cleanup task
            await self.app.state.session_manager.start_cleanup_task()
            
            # Start project session cleanup task
            if self.project_session_manager:
                await self.project_session_manager.start_cleanup_task()
            
            # Initial project discovery if enabled
            if self.project_manager and self.config.project_auto_discovery:
                try:
                    discovered_projects = await self.project_manager.discover_projects()
                    self.logger.info(f"Discovered {len(discovered_projects)} projects on startup")
                except Exception as e:
                    self.logger.warning(f"Project discovery failed on startup: {e}")
            
            bind_addr = self.config.get_bind_address()
            self.logger.info("Starting server", 
                           host=bind_addr[0], 
                           port=bind_addr[1],
                           auth_required=self.config.require_authentication)
            
            # Configure uvicorn for HTTP only
            uvicorn_config = {
                "app": self.app,
                "host": bind_addr[0],
                "port": bind_addr[1],
                "log_level": self.config.log_level.lower()
            }
            
            config = uvicorn.Config(**uvicorn_config)
            server = uvicorn.Server(config)
            
            self.is_running = True
            self.logger.info("Server started successfully")
            
            # Run the server
            await server.serve()
            
        except Exception as e:
            self.logger.error("Failed to start server", error=str(e))
            raise ServerStartError(f"Failed to start server: {e}") from e

    async def stop(self) -> None:
        """Stop the server and cleanup resources."""
        self.logger.info("Stopping server")
        
        # Stop session manager cleanup task
        if self.app and hasattr(self.app.state, 'session_manager'):
            await self.app.state.session_manager.stop_cleanup_task()
            
        # Stop project session cleanup task
        if self.project_session_manager:
            await self.project_session_manager.stop_cleanup_task()
        
        if self.executor:
            await self.executor.shutdown()
        self.is_running = False
        self.logger.info("Server stopped")
    
    async def check_claude_auth(self) -> tuple[bool, str]:
        """Check Claude authentication status.
        
        Returns:
            Tuple of (is_authenticated, status_message)
        """
        if self.claude_auth_status:
            return self.claude_auth_status
        
        # Perform fresh check if not cached
        auth_status, auth_message = await check_claude_authentication(self.config.claude_api_key)
        self.claude_auth_status = (auth_status, auth_message)
        return self.claude_auth_status

    def run(self) -> None:
        """Run the server (convenience method for non-async contexts)."""
        try:
            asyncio.run(self.start())
        except KeyboardInterrupt:
            self.logger.info("Server interrupted by user")
        except Exception as e:
            self.logger.error(f"Server error: {e}")
            raise
