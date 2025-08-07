"""Session management for remote claude-code."""

import asyncio
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Set

from .exceptions import SessionError
from .logging import get_logger


class SessionAttachmentState:
    """Attachment state of a session."""
    ATTACHED = "attached"
    DETACHED = "detached"
    INACTIVE = "inactive"


@dataclass
class SessionState:
    """Represents the state of a session."""
    
    session_id: str
    created_at: datetime
    last_activity: datetime
    working_directory: Optional[str] = None
    environment_vars: Dict[str, str] = field(default_factory=dict)
    command_history: list[str] = field(default_factory=list)
    conversation_history: list[Dict[str, Any]] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    is_active: bool = True
    project_id: Optional[str] = None
    client_id: Optional[str] = None
    attachment_state: str = SessionAttachmentState.ATTACHED
    persistent: bool = False  # Whether this session survives disconnections
    last_detached: Optional[datetime] = None
    attachments_count: int = 1  # Track how many times session has been attached

    def to_dict(self) -> Dict[str, Any]:
        """Convert session state to dictionary."""
        return {
            "session_id": self.session_id,
            "created_at": self.created_at.isoformat(),
            "last_activity": self.last_activity.isoformat(),
            "working_directory": self.working_directory,
            "environment_vars": self.environment_vars,
            "command_history": self.command_history,
            "conversation_history": self.conversation_history,
            "metadata": self.metadata,
            "is_active": self.is_active,
            "project_id": self.project_id,
            "client_id": self.client_id,
            "attachment_state": self.attachment_state,
            "persistent": self.persistent,
            "last_detached": self.last_detached.isoformat() if self.last_detached else None,
            "attachments_count": self.attachments_count,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "SessionState":
        """Create session state from dictionary."""
        last_detached = None
        if data.get("last_detached"):
            last_detached = datetime.fromisoformat(data["last_detached"])
        
        return cls(
            session_id=data["session_id"],
            created_at=datetime.fromisoformat(data["created_at"]),
            last_activity=datetime.fromisoformat(data["last_activity"]),
            working_directory=data.get("working_directory"),
            environment_vars=data.get("environment_vars", {}),
            command_history=data.get("command_history", []),
            conversation_history=data.get("conversation_history", []),
            metadata=data.get("metadata", {}),
            is_active=data.get("is_active", True),
            project_id=data.get("project_id"),
            client_id=data.get("client_id"),
            attachment_state=data.get("attachment_state", SessionAttachmentState.ATTACHED),
            persistent=data.get("persistent", False),
            last_detached=last_detached,
            attachments_count=data.get("attachments_count", 1),
        )

    def update_activity(self) -> None:
        """Update the last activity timestamp."""
        self.last_activity = datetime.utcnow()

    def add_command(self, command: str) -> None:
        """Add a command to the history."""
        self.command_history.append(command)
        self.update_activity()

    def add_conversation_message(self, role: str, content: str, timestamp: Optional[datetime] = None) -> None:
        """Add a message to the conversation history."""
        if timestamp is None:
            timestamp = datetime.utcnow()

        message = {
            "role": role,
            "content": content,
            "timestamp": timestamp.isoformat(),
        }
        
        self.conversation_history.append(message)
        
        # Keep only the last 50 messages to avoid memory bloat
        if len(self.conversation_history) > 50:
            self.conversation_history = self.conversation_history[-50:]
        
        self.update_activity()

    def get_conversation_context(self, max_messages: int = 10) -> List[Dict[str, Any]]:
        """Get recent conversation context."""
        return self.conversation_history[-max_messages:] if max_messages > 0 else self.conversation_history

    def clear_conversation(self) -> None:
        """Clear conversation history."""
        self.conversation_history.clear()
        self.update_activity()

    def detach(self) -> None:
        """Mark session as detached."""
        self.attachment_state = SessionAttachmentState.DETACHED
        self.last_detached = datetime.utcnow()
        self.update_activity()

    def attach(self, client_id: Optional[str] = None) -> None:
        """Mark session as attached."""
        self.attachment_state = SessionAttachmentState.ATTACHED
        self.attachments_count += 1
        if client_id:
            self.client_id = client_id
        self.update_activity()

    def is_expired(self, timeout: timedelta) -> bool:
        """Check if the session has expired.
        
        Persistent sessions use a longer timeout when detached.
        """
        if self.persistent and self.attachment_state == SessionAttachmentState.DETACHED:
            # Use longer timeout for detached persistent sessions (1 week)
            persistent_timeout = timedelta(days=7)
            return datetime.utcnow() - self.last_activity > persistent_timeout
        
        return datetime.utcnow() - self.last_activity > timeout

    def is_detached(self) -> bool:
        """Check if session is detached."""
        return self.attachment_state == SessionAttachmentState.DETACHED

    def is_attached(self) -> bool:
        """Check if session is attached."""
        return self.attachment_state == SessionAttachmentState.ATTACHED


class SessionManager:
    """Manages session lifecycle and state."""

    def __init__(
        self,
        session_timeout: float = 3600.0,  # 1 hour
        max_sessions_per_client: int = 5,
        cleanup_interval: float = 300.0,  # 5 minutes
    ) -> None:
        """Initialize session manager.

        Args:
            session_timeout: Session timeout in seconds
            max_sessions_per_client: Maximum sessions per client
            cleanup_interval: Cleanup interval in seconds
        """
        self.session_timeout = timedelta(seconds=session_timeout)
        self.max_sessions_per_client = max_sessions_per_client
        self.cleanup_interval = cleanup_interval

        self._sessions: Dict[str, SessionState] = {}
        self._client_sessions: Dict[str, Set[str]] = {}  # client_id -> session_ids
        self._cleanup_task: Optional[asyncio.Task] = None
        self._logger = get_logger("session_manager")

    async def start_cleanup_task(self) -> None:
        """Start the background cleanup task."""
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())
            self._logger.info("Session cleanup task started")

    async def stop_cleanup_task(self) -> None:
        """Stop the background cleanup task."""
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self._logger.info("Session cleanup task stopped")

    async def create_session(
        self,
        client_id: str,
        working_directory: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        project_id: Optional[str] = None,
    ) -> SessionState:
        """Create a new session.

        Args:
            client_id: Client identifier
            working_directory: Initial working directory
            metadata: Additional session metadata
            project_id: Associated project ID

        Returns:
            Created session state

        Raises:
            SessionError: If session creation fails
        """
        # Check session limits
        client_session_count = len(self._client_sessions.get(client_id, set()))
        if client_session_count >= self.max_sessions_per_client:
            raise SessionError(
                f"Maximum sessions per client exceeded: {self.max_sessions_per_client}",
                details={"client_id": client_id, "current_sessions": client_session_count},
            )

        # Generate unique session ID
        session_id = str(uuid.uuid4())
        now = datetime.utcnow()

        # Create session state
        session_state = SessionState(
            session_id=session_id,
            created_at=now,
            last_activity=now,
            working_directory=working_directory,
            metadata=metadata or {},
            project_id=project_id,
            client_id=client_id,
        )

        # Store session
        self._sessions[session_id] = session_state
        if client_id not in self._client_sessions:
            self._client_sessions[client_id] = set()
        self._client_sessions[client_id].add(session_id)

        self._logger.info(
            "Session created",
            session_id=session_id,
            client_id=client_id,
            working_directory=working_directory,
        )

        return session_state

    async def get_session(self, session_id: str) -> Optional[SessionState]:
        """Get session by ID.

        Args:
            session_id: Session identifier

        Returns:
            Session state or None if not found
        """
        session = self._sessions.get(session_id)
        if session and not session.is_expired(self.session_timeout):
            session.update_activity()
            return session
        elif session:
            # Session expired, remove it
            await self._remove_session(session_id)
            return None
        return None

    async def update_session(
        self,
        session_id: str,
        working_directory: Optional[str] = None,
        environment_vars: Optional[Dict[str, str]] = None,
        command: Optional[str] = None,
        conversation_message: Optional[Dict[str, str]] = None,
    ) -> bool:
        """Update session state.

        Args:
            session_id: Session identifier
            working_directory: New working directory
            environment_vars: Environment variables to update
            command: Command to add to history
            conversation_message: Conversation message to add (with 'role' and 'content' keys)

        Returns:
            True if session was updated, False if not found
        """
        session = await self.get_session(session_id)
        if not session:
            return False

        if working_directory is not None:
            session.working_directory = working_directory

        if environment_vars:
            session.environment_vars.update(environment_vars)

        if command:
            session.add_command(command)

        if conversation_message and "role" in conversation_message and "content" in conversation_message:
            session.add_conversation_message(
                role=conversation_message["role"],
                content=conversation_message["content"]
            )

        session.update_activity()
        return True

    async def clear_conversation_history(self, session_id: str) -> bool:
        """Clear conversation history for a session.

        Args:
            session_id: Session identifier

        Returns:
            True if conversation was cleared, False if session not found
        """
        session = await self.get_session(session_id)
        if not session:
            return False

        session.clear_conversation()
        return True

    async def get_conversation_context(self, session_id: str, max_messages: int = 10) -> Optional[List[Dict[str, Any]]]:
        """Get conversation context for a session.

        Args:
            session_id: Session identifier
            max_messages: Maximum number of messages to return

        Returns:
            List of conversation messages or None if session not found
        """
        session = await self.get_session(session_id)
        if not session:
            return None

        return session.get_conversation_context(max_messages)

    async def end_session(self, session_id: str) -> bool:
        """End a session.

        Args:
            session_id: Session identifier

        Returns:
            True if session was ended, False if not found
        """
        return await self._remove_session(session_id)

    async def list_sessions(self, client_id: Optional[str] = None) -> list[SessionState]:
        """List active sessions.

        Args:
            client_id: Optional client ID to filter by

        Returns:
            List of active session states
        """
        sessions = []
        
        if client_id:
            session_ids = self._client_sessions.get(client_id, set())
            for session_id in session_ids:
                session = self._sessions.get(session_id)
                if session and not session.is_expired(self.session_timeout):
                    sessions.append(session)
        else:
            for session in self._sessions.values():
                if not session.is_expired(self.session_timeout):
                    sessions.append(session)

        return sessions

    async def cleanup_expired_sessions(self) -> int:
        """Clean up expired sessions.

        Returns:
            Number of sessions cleaned up
        """
        expired_sessions = []
        
        for session_id, session in self._sessions.items():
            if session.is_expired(self.session_timeout):
                expired_sessions.append(session_id)

        for session_id in expired_sessions:
            await self._remove_session(session_id)

        if expired_sessions:
            self._logger.info(
                "Cleaned up expired sessions",
                count=len(expired_sessions),
            )

        return len(expired_sessions)

    async def _remove_session(self, session_id: str) -> bool:
        """Remove a session and clean up references.

        Args:
            session_id: Session identifier

        Returns:
            True if session was removed, False if not found
        """
        if session_id not in self._sessions:
            return False

        # Remove from main sessions dict
        session = self._sessions.pop(session_id)
        session.is_active = False

        # Remove from client sessions mapping
        for client_id, session_ids in self._client_sessions.items():
            if session_id in session_ids:
                session_ids.remove(session_id)
                if not session_ids:  # Remove empty set
                    del self._client_sessions[client_id]
                break

        self._logger.info(
            "Session removed",
            session_id=session_id,
        )

        return True

    async def _cleanup_loop(self) -> None:
        """Background cleanup loop."""
        while True:
            try:
                await asyncio.sleep(self.cleanup_interval)
                await self.cleanup_expired_sessions()
            except asyncio.CancelledError:
                break
            except Exception as e:
                self._logger.error(
                    "Error in session cleanup",
                    error=str(e),
                    error_type=e.__class__.__name__,
                )

    @asynccontextmanager
    async def session_context(
        self,
        client_id: str,
        working_directory: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        project_id: Optional[str] = None,
    ):
        """Context manager for automatic session lifecycle management.

        Args:
            client_id: Client identifier
            working_directory: Initial working directory
            metadata: Additional session metadata
            project_id: Associated project ID

        Yields:
            SessionState: The created session
        """
        session = await self.create_session(
            client_id=client_id,
            working_directory=working_directory,
            metadata=metadata,
            project_id=project_id,
        )

        try:
            yield session
        finally:
            await self.end_session(session.session_id)

    def get_session_stats(self) -> Dict[str, Any]:
        """Get session statistics.

        Returns:
            Dictionary with session statistics
        """
        active_sessions = [
            s for s in self._sessions.values()
            if not s.is_expired(self.session_timeout)
        ]
        
        return {
            "total_sessions": len(self._sessions),
            "active_sessions": len(active_sessions),
            "expired_sessions": len(self._sessions) - len(active_sessions),
            "clients_with_sessions": len(self._client_sessions),
            "session_timeout_seconds": self.session_timeout.total_seconds(),
            "max_sessions_per_client": self.max_sessions_per_client,
        }


# Global session manager instance
_session_manager: Optional[SessionManager] = None


def get_session_manager(
    session_timeout: float = 3600.0,
    max_sessions_per_client: int = 5,
    cleanup_interval: float = 300.0,
) -> SessionManager:
    """Get the global session manager instance.

    Args:
        session_timeout: Session timeout in seconds
        max_sessions_per_client: Maximum sessions per client
        cleanup_interval: Cleanup interval in seconds

    Returns:
        Global session manager instance
    """
    global _session_manager
    
    if _session_manager is None:
        _session_manager = SessionManager(
            session_timeout=session_timeout,
            max_sessions_per_client=max_sessions_per_client,
            cleanup_interval=cleanup_interval,
        )
    
    return _session_manager