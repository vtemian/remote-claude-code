"""HTTP request handlers for the remote server using FastAPI."""

import json
import logging
import uuid
from typing import Any, Dict, Optional

from fastapi import FastAPI, HTTPException, Request, Depends, Header
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from ..common.constants import PROTOCOL_VERSION, ALLOWED_COMMANDS, MAX_COMMAND_LENGTH
from ..common.exceptions import ValidationError, ExecutionError, AuthenticationError, SessionError
from ..common.logging import get_logger
from ..common.models import (
    CommandRequest, 
    CommandResponse, 
    CommandStatus, 
    ExecutionResult,
    Message,
    ServerInfo,
    ProjectInfo,
    ProjectListResponse,
    ProjectSwitchRequest,
    ProjectScanRequest,
    GitConfigRequest,
    GitConfigResponse,
    deserialize_command_request,
    serialize_dataclass
)
from ..common.session import get_session_manager
from ..common.project_session import get_project_session_manager
from ..config.server import ServerConfig


logger = get_logger("handlers")
security = HTTPBearer(auto_error=False)


def create_app(config: Optional[ServerConfig] = None) -> FastAPI:
    """Create and configure the FastAPI application.
    
    Returns:
        Configured FastAPI application
    """
    if config is None:
        config = ServerConfig()
    
    app = FastAPI(
        title="Remote Claude Code Server",
        description="Server for executing claude-code commands remotely",
        version="0.2.0"
    )
    
    # This will be injected by the server core
    app.state.executor = None
    app.state.config = config
    app.state.session_manager = get_session_manager(
        session_timeout=config.session_timeout,
        max_sessions_per_client=config.max_sessions_per_client,
        cleanup_interval=config.session_cleanup_interval,
    )
    
    # Initialize project session manager
    app.state.project_session_manager = get_project_session_manager()
    
    # Authentication dependency
    def verify_token(credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)):
        """Verify authentication token if required."""
        if not config.require_authentication:
            return None  # Authentication is optional
        
        if not credentials:
            logger.warning("Authentication required but no token provided")
            raise HTTPException(status_code=401, detail="Authentication required")
        
        # Simple token verification - in production, use proper JWT validation
        if config.auth_tokens_file and config.auth_tokens_file.exists():
            try:
                valid_tokens = set()
                with open(config.auth_tokens_file) as f:
                    for line in f:
                        token = line.strip()
                        if token and not token.startswith('#'):
                            valid_tokens.add(token)
                
                if credentials.credentials not in valid_tokens:
                    logger.warning("Invalid authentication token provided")
                    raise HTTPException(status_code=401, detail="Invalid token")
                
                logger.debug("Authentication successful")
                return credentials.credentials
                
            except Exception as e:
                logger.error("Error validating token", error=str(e))
                raise HTTPException(status_code=500, detail="Authentication error")
        else:
            # No token file configured - deny access if auth is required
            logger.error("Authentication required but no token file configured")
            raise HTTPException(status_code=500, detail="Authentication not properly configured")
    
    @app.get("/health")
    async def health_check():
        """Health check endpoint."""
        health_data = {
            "status": "healthy", 
            "version": "0.2.0"
        }
        
        # Include Claude authentication status if available
        if hasattr(app.state, 'claude_auth_status') and app.state.claude_auth_status:
            is_authenticated, message = app.state.claude_auth_status
            health_data["claude_authentication"] = {
                "authenticated": is_authenticated,
                "message": message
            }
        
        return health_data
    
    @app.get("/api/v1/info")
    async def get_server_info(token: Optional[str] = Depends(verify_token)):
        """Get server information and capabilities."""
        server_info = ServerInfo(
            version="0.2.0",
            supported_protocols=[PROTOCOL_VERSION],
            max_concurrent_executions=config.max_concurrent_executions,
            authentication_required=config.require_authentication,
            features={"streaming": False, "sessions": False}
        )
        return serialize_dataclass(server_info)
    
    @app.post("/api/v1/execute")
    async def execute_command_new(request: Request, token: Optional[str] = Depends(verify_token)):
        """Execute a command with simpler request/response format.
        
        Accepts direct JSON with command, args, project_id, timeout, session_id, and conversation_context.
        Returns execution result directly.
        """
        try:
            # Parse the incoming request
            body = await request.body()
            data = json.loads(body.decode())
            
            # Extract parameters
            command = data.get("command")
            args = data.get("args", [])
            project_id = data.get("project_id")
            timeout = data.get("timeout", 300.0)
            session_id = data.get("session_id")
            conversation_context = data.get("conversation_context", [])
            
            if not command:
                raise ValidationError("Command is required")
            
            # Get executor from app state
            executor = app.state.executor
            if executor is None:
                raise ExecutionError("Command executor not available")
            
            # Handle project session or regular session context with seamless continuity
            session = None
            project_session = None
            session_resumed = False
            
            if project_id and app.state.project_manager and app.state.project_session_manager:
                # Get or create project session with automatic attachment
                project = await app.state.project_manager.get_project(project_id)
                if project:
                    project_session_manager = app.state.project_session_manager
                    
                    # First check if there's an existing session to resume
                    existing_session = project_session_manager.get_latest_active_session_for_project(project.project_id)
                    if existing_session:
                        session_resumed = True
                        logger.info(f"Found existing session for project {project.name}, resuming seamlessly")
                    
                    # Get or create with automatic attachment
                    project_session = project_session_manager.get_or_create_project_session(
                        project_id=project.project_id,
                        project_name=project.name,
                        project_path=project.path,
                        client_id=data.get("client_id", "unknown_client"),
                        auto_attach=True
                    )
                    
                    # Update project session with command
                    command_str = f"{command} {' '.join(args)}"
                    project_session_manager.update_project_session(
                        project_id=project.project_id,
                        command=command_str
                    )
                    
                    # Automatically use project session conversation context if none provided
                    if not conversation_context and project_session.conversation_history:
                        conversation_context = project_session.conversation_history
                        logger.info(f"Loading conversation context from project session: {len(conversation_context)} messages")
                    
            elif session_id:
                # Handle regular session
                session_manager = app.state.session_manager
                session = await session_manager.get_session(session_id)
                if session:
                    # Update session activity and add command to history
                    command_str = f"{command} {' '.join(args)}"
                    await session_manager.update_session(session_id, command=command_str)
            
            # Determine working directory from project session, project, or regular session
            working_directory = None
            if project_session:
                working_directory = project_session.working_directory
                logger.debug(f"Using project session working directory: {working_directory}")
            elif project_id and app.state.project_manager:
                project = await app.state.project_manager.get_project(project_id)
                if project:
                    working_directory = project.path
                    # Log the successful project resolution
                    logger.debug(f"Resolved project '{project_id}' to '{project.name}' at {working_directory}")
                else:
                    raise ValidationError(f"Project '{project_id}' not found")
            elif session and session.working_directory:
                working_directory = session.working_directory
            
            # Create command request
            command_request = CommandRequest(
                command=command,
                args=args,
                working_directory=working_directory,
                timeout=timeout
            )
            
            validate_command_request(command_request)
            
            # For claude commands, append conversation context to the prompt
            if command == "claude" and conversation_context:
                # Extract the current prompt from args
                current_prompt = ""
                if len(args) >= 2 and args[0] == "-p":
                    current_prompt = args[1]
                
                # Build context string from conversation history
                context_messages = []
                for msg in conversation_context[-10:]:  # Last 10 messages for context
                    role = msg.get("role", "")
                    content = msg.get("content", "")
                    if role and content:
                        if role == "user":
                            context_messages.append(f"User: {content}")
                        elif role == "assistant":
                            context_messages.append(f"Assistant: {content}")
                
                if context_messages:
                    context_str = "\n".join(context_messages)
                    enhanced_prompt = f"Previous conversation context:\n{context_str}\n\nCurrent question: {current_prompt}"
                    # Update the args with enhanced prompt
                    command_request.args = ["-p", enhanced_prompt]
            
            # Execute the command
            logger.info("Executing command via new endpoint", 
                       command=command, 
                       args=args,
                       working_dir=working_directory,
                       project_id=project_id,
                       session_id=session_id,
                       has_project_session=project_session is not None,
                       has_context=len(conversation_context) > 0,
                       authenticated=token is not None)
            
            result = await executor.execute_command(command_request)
            
            # Update project session with response for claude commands
            if project_session and command == "claude" and result.stdout:
                project_session_manager = app.state.project_session_manager
                project_session_manager.update_project_session(
                    project_id=project_id,
                    conversation_message={"role": "assistant", "content": result.stdout}
                )
                
                # Also add user message if we haven't already
                user_prompt = ""
                if len(args) >= 2 and args[0] == "-p":
                    user_prompt = args[1]
                if user_prompt:
                    project_session_manager.update_project_session(
                        project_id=project_id,
                        conversation_message={"role": "user", "content": user_prompt}
                    )
            
            # Return the result directly
            # Prepare response
            response = {
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "error_message": result.error_message,
                "execution_time": result.execution_time,
                "session_id": session_id  # Echo back session ID
            }
            
            # Add project session info if applicable
            if project_session:
                response["project_session_id"] = project_session.session_id
                response["project_session_state"] = project_session.attachment_state
                response["session_resumed"] = session_resumed
                
                # Add session statistics for display
                if session_resumed:
                    response["session_stats"] = {
                        "attachments_count": project_session.attachments_count,
                        "conversation_messages": len(project_session.conversation_history),
                        "last_activity": project_session.last_activity.isoformat() if project_session.last_activity else None,
                        "created_at": project_session.created_at.isoformat() if project_session.created_at else None
                    }
                
            return response
            
        except ValidationError as e:
            logger.warning(f"Validation error: {e}")
            raise HTTPException(status_code=400, detail=str(e))
        except ExecutionError as e:
            logger.error(f"Execution error: {e}")
            raise HTTPException(status_code=500, detail=str(e))
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            raise HTTPException(status_code=500, detail="Internal server error")

    @app.post("/api/v1/execute_message")
    async def execute_command_message(request: Request, token: Optional[str] = Depends(verify_token)):
        """Execute a claude-code command (legacy message format).
        
        Expects a Message with CommandRequest payload.
        Returns a Message with CommandResponse payload.
        """
        try:
            # Parse the incoming message
            body = await request.body()
            message_data = json.loads(body.decode())
            message = Message.from_json(json.dumps(message_data))
            
            # Validate message type
            if message.message_type != "command_request":
                raise ValidationError(f"Expected message_type 'command_request', got '{message.message_type}'")
            
            # Extract and validate command request
            command_request = deserialize_command_request(message.payload)
            validate_command_request(command_request)
            
            # Get executor from app state
            executor = app.state.executor
            if executor is None:
                raise ExecutionError("Command executor not available")
            
            # Execute the command
            logger.info("Executing command", 
                       command=command_request.command, 
                       args=command_request.args,
                       working_dir=command_request.working_directory,
                       authenticated=token is not None)
            result = await executor.execute_command(command_request)
            
            # Create response
            response = CommandResponse(
                request_id=message.message_id,
                status=CommandStatus.COMPLETED,
                result=result
            )
            
            # Return as Message payload
            response_message = Message(
                message_type="command_response",
                payload=serialize_dataclass(response),
                message_id=str(uuid.uuid4())
            )
            
            return json.loads(response_message.to_json())
            
        except ValidationError as e:
            logger.warning(f"Validation error: {e}")
            raise HTTPException(status_code=400, detail=str(e))
        except ExecutionError as e:
            logger.error(f"Execution error: {e}")
            raise HTTPException(status_code=500, detail=str(e))
        except Exception as e:
            logger.error(f"Unexpected error: {e}")
            raise HTTPException(status_code=500, detail="Internal server error")
    
    # Session management endpoints
    @app.post("/api/v1/sessions")
    async def create_session(
        request: Request, 
        token: Optional[str] = Depends(verify_token)
    ):
        """Create a new session."""
        try:
            session_manager = app.state.session_manager
            body = await request.body()
            data = json.loads(body.decode()) if body else {}
            
            client_id = data.get("client_id", "anonymous")
            working_directory = data.get("working_directory")
            metadata = data.get("metadata", {})
            project_id = data.get("project_id")
            
            # If no project_id provided, try to find a project for the working directory
            if not project_id and working_directory and app.state.project_manager:
                project = app.state.project_manager.find_project_for_path(working_directory)
                if project:
                    project_id = project.project_id
            
            session = await session_manager.create_session(
                client_id=client_id,
                working_directory=working_directory,
                metadata=metadata,
                project_id=project_id
            )
            
            logger.info("Session created", 
                       session_id=session.session_id, 
                       client_id=client_id)
            
            return session.to_dict()
            
        except SessionError as e:
            logger.error("Session creation failed", error=e.message)
            raise HTTPException(status_code=400, detail=e.message)
        except Exception as e:
            logger.error("Unexpected error creating session", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to create session")
    
    @app.get("/api/v1/sessions/{session_id}")
    async def get_session(
        session_id: str, 
        token: Optional[str] = Depends(verify_token)
    ):
        """Get session information."""
        try:
            session_manager = app.state.session_manager
            session = await session_manager.get_session(session_id)
            
            if not session:
                raise HTTPException(status_code=404, detail="Session not found")
            
            return session.to_dict()
            
        except Exception as e:
            logger.error("Error retrieving session", session_id=session_id, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to retrieve session")
    
    @app.delete("/api/v1/sessions/{session_id}")
    async def end_session(
        session_id: str, 
        token: Optional[str] = Depends(verify_token)
    ):
        """End a session."""
        try:
            session_manager = app.state.session_manager
            success = await session_manager.end_session(session_id)
            
            if not success:
                raise HTTPException(status_code=404, detail="Session not found")
            
            logger.info("Session ended", session_id=session_id)
            return {"message": "Session ended successfully"}
            
        except Exception as e:
            logger.error("Error ending session", session_id=session_id, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to end session")
    
    @app.get("/api/v1/sessions")
    async def list_sessions(
        client_id: Optional[str] = None,
        token: Optional[str] = Depends(verify_token)
    ):
        """List active sessions."""
        try:
            session_manager = app.state.session_manager
            sessions = await session_manager.list_sessions(client_id=client_id)
            
            return {
                "sessions": [session.to_dict() for session in sessions],
                "count": len(sessions)
            }
            
        except Exception as e:
            logger.error("Error listing sessions", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to list sessions")
    
    @app.get("/api/v1/sessions/stats")
    async def get_session_stats(token: Optional[str] = Depends(verify_token)):
        """Get session statistics."""
        try:
            session_manager = app.state.session_manager
            stats = session_manager.get_session_stats()
            return stats
            
        except Exception as e:
            logger.error("Error retrieving session stats", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to retrieve session stats")
    
    # Project management endpoints
    @app.get("/api/v1/projects")
    async def list_projects(token: Optional[str] = Depends(verify_token)):
        """List all available projects."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            projects = await project_manager.list_projects()
            current_project = await project_manager.get_current_project()
            
            response = ProjectListResponse(
                projects=projects,
                current_project_id=current_project.project_id if current_project else None
            )
            
            return serialize_dataclass(response)
            
        except Exception as e:
            logger.error("Error listing projects", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to list projects")
    
    @app.get("/api/v1/projects/{project_identifier}")
    async def get_project(project_identifier: str, token: Optional[str] = Depends(verify_token)):
        """Get project details by ID or name."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            project = await project_manager.get_project(project_identifier)
            if not project:
                raise HTTPException(status_code=404, detail=f"Project '{project_identifier}' not found")
            
            return serialize_dataclass(project)
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error getting project", project_id=project_id, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to get project")
    
    @app.post("/api/v1/projects/scan")
    async def scan_projects(
        request: Request,
        token: Optional[str] = Depends(verify_token)
    ):
        """Discover/scan for new projects."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            body = await request.body()
            data = json.loads(body.decode()) if body else {}
            
            scan_request = ProjectScanRequest(
                root_paths=data.get("root_paths"),
                force_rescan=data.get("force_rescan", False)
            )
            
            projects = await project_manager.discover_projects(
                root_paths=scan_request.root_paths,
                force_rescan=scan_request.force_rescan
            )
            
            logger.info("Project scan completed", discovered_count=len(projects))
            
            return {
                "discovered_projects": [serialize_dataclass(p) for p in projects],
                "count": len(projects)
            }
            
        except Exception as e:
            logger.error("Error scanning projects", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to scan projects")
    
    @app.post("/api/v1/projects/{project_identifier}/switch")
    async def switch_project(
        project_identifier: str,
        request: Request,
        token: Optional[str] = Depends(verify_token)
    ):
        """Switch to a different project by ID or name."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            body = await request.body()
            data = json.loads(body.decode()) if body else {}
            
            session_id = data.get("session_id")
            
            # Switch to the project (now supports both ID and name)
            success = await project_manager.set_current_project(project_identifier)
            if not success:
                raise HTTPException(status_code=404, detail=f"Project '{project_identifier}' not found")
            
            # Get the resolved project for session update and response
            project = await project_manager.get_project(project_identifier)
            
            # Update session if provided
            if session_id and project:
                session_manager = app.state.session_manager
                await session_manager.update_session(
                    session_id=session_id,
                    working_directory=project.path,
                )
            
            logger.info("Switched to project", project_identifier=project_identifier, project_id=project.project_id, project_name=project.name)
            
            return {
                "message": f"Switched to project: {project.name}",
                "project": serialize_dataclass(project)
            }
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error switching project", project_id=project_id, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to switch project")
    
    @app.get("/api/v1/projects/current")
    async def get_current_project(token: Optional[str] = Depends(verify_token)):
        """Get the current active project."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            current_project = await project_manager.get_current_project()
            if not current_project:
                return {"message": "No current project set"}
            
            return serialize_dataclass(current_project)
            
        except Exception as e:
            logger.error("Error getting current project", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to get current project")
    
    @app.post("/api/v1/projects")
    async def create_project(
        request: Request,
        token: Optional[str] = Depends(verify_token)
    ):
        """Create a new project manually or from a Git repository."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            body = await request.body()
            data = json.loads(body.decode())
            
            name = data.get("name")
            path = data.get("path")
            git_url = data.get("git_url")
            metadata = data.get("metadata", {})
            
            # Validate input parameters
            if git_url:
                # Git clone project creation
                if not name:
                    # Try to derive name from git URL
                    name = project_manager._extract_repo_name_from_url(git_url)
                    if not name:
                        raise HTTPException(status_code=400, detail="Could not derive project name from Git URL. Please provide a name.")
                
                # Determine destination directory
                destination_dir = path if path else None
                
                logger.info("Creating project from Git repository", 
                          name=name, 
                          git_url=git_url, 
                          destination_dir=destination_dir)
                
                project = await project_manager.create_project_from_git(
                    git_url=git_url,
                    name=name,
                    destination_dir=destination_dir
                )
                
                logger.info("Created project from Git repository", 
                          project_id=project.project_id, 
                          name=name, 
                          git_url=git_url)
                
            else:
                # Regular project creation with git init
                if not name:
                    raise HTTPException(status_code=400, detail="Name is required when not using git_url")
                
                # Path is optional - project manager will generate one if not provided
                project_path = None
                if path:
                    # If path is provided, use it directly
                    project_path = path
                
                logger.info("Creating regular project with git init", name=name, path=project_path or "auto-generated")
                
                project = await project_manager.create_project(
                    name=name,
                    path=project_path,
                    metadata=metadata,
                    init_git=True  # Always initialize git for new projects
                )
                
                logger.info("Created regular project with git init", 
                          project_id=project.project_id, 
                          name=name, 
                          path=project_path)
            
            return serialize_dataclass(project)
            
        except ValidationError as e:
            logger.warning("Project creation validation error", error=str(e))
            raise HTTPException(status_code=400, detail=str(e))
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error creating project", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to create project")
    
    @app.delete("/api/v1/projects/{project_identifier}")
    async def delete_project(
        project_identifier: str,
        token: Optional[str] = Depends(verify_token)
    ):
        """Delete a project from management by ID or name."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            # First resolve the project to get its actual ID
            project = await project_manager.get_project(project_identifier)
            if not project:
                raise HTTPException(status_code=404, detail=f"Project '{project_identifier}' not found")
            
            success = await project_manager.delete_project(project.project_id)
            if not success:
                raise HTTPException(status_code=404, detail="Project not found")
            
            logger.info("Deleted project", project_identifier=project_identifier, project_id=project.project_id)
            
            return {"message": f"Project '{project.name}' deleted successfully"}
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error deleting project", project_identifier=project_identifier, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to delete project")
    
    @app.get("/api/v1/projects/stats")
    async def get_project_stats(token: Optional[str] = Depends(verify_token)):
        """Get project statistics."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            stats = await project_manager.get_project_stats()
            
            # Add project session stats
            if app.state.project_session_manager:
                session_stats = app.state.project_session_manager.get_session_stats()
                stats.update(session_stats)
            
            return stats
            
        except Exception as e:
            logger.error("Error getting project stats", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to get project stats")
    
    # Project session management endpoints
    @app.get("/api/v1/projects/{project_identifier}/session")
    async def get_project_session(
        project_identifier: str,
        token: Optional[str] = Depends(verify_token)
    ):
        """Get project session information."""
        try:
            project_manager = app.state.project_manager
            project_session_manager = app.state.project_session_manager
            
            if not project_manager or not project_session_manager:
                raise HTTPException(status_code=501, detail="Project session management not enabled")
            
            # Resolve project identifier to get actual project
            project = await project_manager.get_project(project_identifier)
            if not project:
                raise HTTPException(status_code=404, detail=f"Project '{project_identifier}' not found")
            
            # Get project session
            session = project_session_manager.get_project_session(project.project_id)
            
            if not session:
                return {"message": "No session found for this project"}
            
            return {
                "session": {
                    "session_id": session.session_id,
                    "attachment_state": session.attachment_state,
                    "created_at": session.created_at.isoformat(),
                    "last_activity": session.last_activity.isoformat(),
                    "conversation_messages": len(session.conversation_history),
                    "attachments_count": session.attachments_count,
                    "last_detached": session.last_detached.isoformat() if session.last_detached else None,
                    "persistent": session.persistent,
                    "project_name": session.metadata.get("project_name", project.name)
                }
            }
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error getting project session", project_identifier=project_identifier, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to get project session")
    
    @app.post("/api/v1/projects/{project_identifier}/detach")
    async def detach_project_session(
        project_identifier: str,
        token: Optional[str] = Depends(verify_token)
    ):
        """Detach from a project session without ending it."""
        try:
            project_manager = app.state.project_manager
            project_session_manager = app.state.project_session_manager
            
            if not project_manager or not project_session_manager:
                raise HTTPException(status_code=501, detail="Project session management not enabled")
            
            # Resolve project identifier to get actual project
            project = await project_manager.get_project(project_identifier)
            if not project:
                raise HTTPException(status_code=404, detail=f"Project '{project_identifier}' not found")
            
            # Detach from project session
            success = project_session_manager.detach_project_session(project.project_id)
            
            if not success:
                return {"message": "No active session found for this project"}
            
            logger.info("Project session detached", project_identifier=project_identifier, project_id=project.project_id)
            
            return {
                "message": f"Detached from {project.name} session",
                "project_name": project.name,
                "project_id": project.project_id
            }
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error detaching project session", project_identifier=project_identifier, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to detach project session")
    
    @app.get("/api/v1/sessions/projects")
    async def list_project_sessions(token: Optional[str] = Depends(verify_token)):
        """List all project sessions."""
        try:
            project_session_manager = app.state.project_session_manager
            
            if not project_session_manager:
                raise HTTPException(status_code=501, detail="Project session management not enabled")
            
            sessions_info = project_session_manager.list_project_sessions()
            
            return {
                "project_sessions": sessions_info,
                "count": len(sessions_info)
            }
            
        except Exception as e:
            logger.error("Error listing project sessions", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to list project sessions")
    
    # Git operation endpoints
    @app.post("/api/v1/projects/{project_identifier}/git")
    async def execute_git_command(
        project_identifier: str,
        request: Request,
        token: Optional[str] = Depends(verify_token)
    ):
        """Execute git command in project context."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            # Resolve project identifier to get actual project
            project = await project_manager.get_project(project_identifier)
            if not project:
                raise HTTPException(status_code=404, detail=f"Project '{project_identifier}' not found")
            
            project_id = project.project_id
            
            body = await request.body()
            data = json.loads(body.decode())
            
            command = data.get("command")
            args = data.get("args", [])
            
            if not command:
                raise HTTPException(status_code=400, detail="Git command is required")
            
            # Map common git operations to project manager methods
            if command == "status":
                result = await project_manager.git_status(project_id)
            elif command == "add":
                files = args if args else None
                result = await project_manager.git_add(project_id, files=files)
            elif command == "commit":
                if not args:
                    raise HTTPException(status_code=400, detail="Commit message is required")
                message = args[0]
                files = args[1:] if len(args) > 1 else None
                result = await project_manager.git_commit(project_id, message=message, files=files)
            elif command == "push":
                remote = args[0] if args else "origin"
                branch = args[1] if len(args) > 1 else None
                result = await project_manager.git_push(project_id, remote=remote, branch=branch)
            elif command == "pull":
                remote = args[0] if args else "origin"
                branch = args[1] if len(args) > 1 else None
                result = await project_manager.git_pull(project_id, remote=remote, branch=branch)
            elif command == "init":
                bare = "--bare" in args
                result = await project_manager.git_init(project_id, bare=bare)
            elif command == "log":
                max_count = 10
                oneline = False
                for arg in args:
                    if arg.startswith("--max-count="):
                        max_count = int(arg.split("=")[1])
                    elif arg == "--oneline":
                        oneline = True
                result = await project_manager.git_log(project_id, max_count=max_count, oneline=oneline)
            elif command == "branch":
                list_all = "-a" in args or "--all" in args
                result = await project_manager.git_branch(project_id, list_all=list_all)
            elif command == "diff":
                cached = "--cached" in args or "--staged" in args
                result = await project_manager.git_diff(project_id, cached=cached)
            else:
                # For other git commands, execute via general git command runner
                full_args = [command] + args
                result = await project_manager._run_git_command(full_args, 
                    (await project_manager.get_project(project_id)).path)
            
            return {
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "error_message": result.error_message,
                "execution_time": result.execution_time
            }
            
        except ExecutionError as e:
            logger.error("Git command execution error", project_identifier=project_identifier, error=str(e))
            raise HTTPException(status_code=500, detail=str(e))
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error executing git command", project_identifier=project_identifier, error=str(e))
            raise HTTPException(status_code=500, detail="Failed to execute git command")
    
    @app.post("/api/v1/git/clone")
    async def clone_repository(
        request: Request,
        token: Optional[str] = Depends(verify_token)
    ):
        """Clone a git repository and create a new project."""
        try:
            project_manager = app.state.project_manager
            if not project_manager:
                raise HTTPException(status_code=501, detail="Project management not enabled")
            
            body = await request.body()
            data = json.loads(body.decode())
            
            repository_url = data.get("repository_url")
            project_name = data.get("project_name")
            destination_path = data.get("destination_path")
            
            if not all([repository_url, project_name, destination_path]):
                raise HTTPException(
                    status_code=400, 
                    detail="repository_url, project_name, and destination_path are required"
                )
            
            result = await project_manager.git_clone(
                repository_url=repository_url,
                project_name=project_name,
                destination_path=destination_path
            )
            
            return {
                "exit_code": result.exit_code,
                "stdout": result.stdout,
                "stderr": result.stderr,
                "error_message": result.error_message,
                "execution_time": result.execution_time,
                "project_created": result.exit_code == 0
            }
            
        except ExecutionError as e:
            logger.error("Git clone error", error=str(e))
            raise HTTPException(status_code=500, detail=str(e))
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error cloning repository", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to clone repository")
    
    # Server-wide Git configuration endpoints
    @app.put("/api/v1/server/git/config")
    async def configure_server_git(
        request: Request,
        token: Optional[str] = Depends(verify_token)
    ):
        """Configure Git settings for the entire server."""
        try:
            body = await request.body()
            data = json.loads(body.decode())
            
            # Validate required fields
            provider = data.get("provider", "github")
            username = data.get("username")
            email = data.get("email")
            git_token = data.get("token")
            
            if not username:
                raise HTTPException(status_code=400, detail="Username is required")
            
            if not git_token:
                raise HTTPException(status_code=400, detail="Token is required")
            
            # Validate provider
            valid_providers = ["github", "gitlab", "bitbucket", "custom"]
            if provider not in valid_providers:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Invalid provider. Must be one of: {', '.join(valid_providers)}"
                )
            
            # Update server configuration
            from ..common.security import encrypt_token
            config.git_provider = provider
            config.git_username = username
            config.git_email = email
            config.git_token = encrypt_token(git_token)  # Encrypt the token
            
            logger.info("Server Git configuration updated", username=username, provider=provider)
            
            # Return response without sensitive token data
            response = GitConfigResponse(
                provider=provider,
                username=username,
                email=email,
                remote_url=None,
                has_token=True
            )
            
            return serialize_dataclass(response)
            
        except HTTPException:
            raise
        except Exception as e:
            logger.error("Error configuring server git", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to configure git")
    
    @app.get("/api/v1/server/git/config")
    async def get_server_git_config(
        token: Optional[str] = Depends(verify_token)
    ):
        """Get server Git configuration (without sensitive data)."""
        try:
            if not config.has_git_config():
                return {"message": "No git configuration found for this server"}
            
            # Return response without sensitive token data
            response = GitConfigResponse(
                provider=config.git_provider,
                username=config.git_username,
                email=config.git_email,
                remote_url=None,
                has_token=bool(config.git_token)
            )
            
            return serialize_dataclass(response)
            
        except Exception as e:
            logger.error("Error retrieving server git config", error=str(e))
            raise HTTPException(status_code=500, detail="Failed to get git configuration")
    
    # Note: Session cleanup tasks are now managed by the server core
    
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        """Global exception handler for consistent error responses."""
        logger.error(f"Unhandled exception: {exc}")
        return JSONResponse(
            status_code=500,
            content={"error": "Internal server error"}
        )
    
    return app


def validate_command_request(request: CommandRequest) -> None:
    """Validate command request parameters.
    
    Args:
        request: Command request to validate
        
    Raises:
        ValidationError: If validation fails
    """
    if not request.command:
        raise ValidationError("Command cannot be empty")
        
    if request.command not in ALLOWED_COMMANDS:
        raise ValidationError(f"Command '{request.command}' not allowed")
        
    if len(request.command) > MAX_COMMAND_LENGTH:
        raise ValidationError("Command too long")
        
    if len(request.args) > 100:  # Reasonable limit
        raise ValidationError("Too many arguments")
        
    for arg in request.args:
        if len(arg) > 500:  # Reasonable limit per arg
            raise ValidationError("Argument too long")
    
    logger.debug(f"Validated command request: {request.command}")
