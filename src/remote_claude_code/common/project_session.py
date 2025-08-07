"""Project-specific session management for persistent conversations."""

import asyncio
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

from .logging import get_logger
from .session import SessionState, SessionAttachmentState


class ProjectSessionManager:
    """Manages persistent sessions tied to specific projects.
    
    Each project gets exactly one persistent session that:
    - Survives client disconnections
    - Maintains conversation history across detach/attach cycles  
    - Can be detached and reattached seamlessly
    - Persists conversation data to disk
    """

    def __init__(self, session_dir: Path = Path("/tmp/remote-claude-sessions"), cleanup_interval: float = 3600.0):
        """Initialize project session manager.
        
        Args:
            session_dir: Directory to store session data files
            cleanup_interval: Cleanup interval in seconds (default: 1 hour)
        """
        self.session_dir = session_dir
        self.session_dir.mkdir(parents=True, exist_ok=True)
        self.cleanup_interval = cleanup_interval
        
        # In-memory cache of active sessions
        self._project_sessions: Dict[str, SessionState] = {}
        self._cleanup_task: Optional[asyncio.Task] = None
        
        self.logger = get_logger("project_session_manager")
        
        # Load existing sessions from disk
        self._load_existing_sessions()

    def _get_session_file_path(self, project_id: str) -> Path:
        """Get the file path for a project's session data."""
        return self.session_dir / f"project_{project_id}.json"

    def _load_existing_sessions(self) -> None:
        """Load existing project sessions from disk."""
        if not self.session_dir.exists():
            return
            
        for session_file in self.session_dir.glob("project_*.json"):
            try:
                project_id = session_file.stem.replace("project_", "")
                session = self._load_session_from_disk(project_id)
                if session and not session.is_expired(timedelta(days=7)):  # 1 week expiry
                    self._project_sessions[project_id] = session
                    self.logger.debug(f"Loaded session for project {project_id}")
                elif session:
                    # Clean up expired session
                    session_file.unlink(missing_ok=True)
                    self.logger.debug(f"Cleaned up expired session for project {project_id}")
            except Exception as e:
                self.logger.warning(f"Failed to load session from {session_file}: {e}")

    def _load_session_from_disk(self, project_id: str) -> Optional[SessionState]:
        """Load a session from disk storage."""
        session_file = self._get_session_file_path(project_id)
        
        if not session_file.exists():
            return None
            
        try:
            with open(session_file, 'r') as f:
                data = json.load(f)
            return SessionState.from_dict(data)
        except Exception as e:
            self.logger.error(f"Failed to load session for project {project_id}: {e}")
            return None

    def _save_session_to_disk(self, project_id: str, session: SessionState) -> None:
        """Save a session to disk storage."""
        session_file = self._get_session_file_path(project_id)
        
        try:
            with open(session_file, 'w') as f:
                json.dump(session.to_dict(), f, indent=2)
        except Exception as e:
            self.logger.error(f"Failed to save session for project {project_id}: {e}")

    def get_latest_active_session_for_project(self, project_id: str) -> Optional[SessionState]:
        """Get the latest active session for a project without creating or modifying it.
        
        Args:
            project_id: Project identifier
            
        Returns:
            Latest active session if exists, None otherwise
        """
        # Check if session exists in memory
        if project_id in self._project_sessions:
            session = self._project_sessions[project_id]
            if not session.is_expired(timedelta(days=7)):
                return session
            else:
                # Session expired, clean it up
                del self._project_sessions[project_id]
                session_file = self._get_session_file_path(project_id)
                session_file.unlink(missing_ok=True)
                return None

        # Try to load from disk
        session = self._load_session_from_disk(project_id)
        if session and not session.is_expired(timedelta(days=7)):
            return session
            
        return None

    def get_or_create_project_session(
        self, 
        project_id: str, 
        project_name: str,
        project_path: str,
        client_id: Optional[str] = None,
        auto_attach: bool = True
    ) -> SessionState:
        """Get existing project session or create a new one with automatic session continuity.
        
        Args:
            project_id: Project identifier
            project_name: Project name for display
            project_path: Project working directory
            client_id: Client requesting the session
            auto_attach: Whether to automatically attach to existing sessions
            
        Returns:
            Project session (existing or newly created)
        """
        session_created = False
        session_resumed = False
        
        # First try to find existing session
        existing_session = self.get_latest_active_session_for_project(project_id)
        
        if existing_session:
            if auto_attach:
                # Check if session needs reattachment
                if existing_session.is_detached():
                    existing_session.attach(client_id)
                    session_resumed = True
                    self.logger.info(f"Automatically reattached to detached session for project {project_name} "
                                   f"(attachment #{existing_session.attachments_count})")
                else:
                    # Session is already attached, just update activity
                    existing_session.update_activity()
                    existing_session.client_id = client_id  # Update client ID
                    self.logger.info(f"Continued existing session for project {project_name} "
                                   f"(attachment #{existing_session.attachments_count})")
                
                # Ensure session is in memory cache
                self._project_sessions[project_id] = existing_session
                self._save_session_to_disk(project_id, existing_session)
                return existing_session
            else:
                return existing_session

        # Create new project session
        now = datetime.utcnow()
        session = SessionState(
            session_id=f"project_{project_id}",
            created_at=now,
            last_activity=now,
            working_directory=project_path,
            project_id=project_id,
            client_id=client_id,
            attachment_state=SessionAttachmentState.ATTACHED if auto_attach else SessionAttachmentState.DETACHED,
            persistent=True,
            metadata={
                "project_name": project_name,
                "project_path": project_path,
                "session_type": "project_persistent"
            }
        )
        
        self._project_sessions[project_id] = session
        self._save_session_to_disk(project_id, session)
        session_created = True
        
        self.logger.info(f"Created new persistent session for project {project_name}")
        return session

    def detach_project_session(self, project_id: str) -> bool:
        """Detach from a project session without ending it.
        
        Args:
            project_id: Project identifier
            
        Returns:
            True if session was detached, False if not found
        """
        if project_id not in self._project_sessions:
            return False
            
        session = self._project_sessions[project_id]
        session.detach()
        self._save_session_to_disk(project_id, session)
        
        project_name = session.metadata.get("project_name", project_id)
        self.logger.info(f"Detached from session for project {project_name}")
        return True

    def get_project_session(self, project_id: str) -> Optional[SessionState]:
        """Get project session without creating or modifying it.
        
        Args:
            project_id: Project identifier
            
        Returns:
            Project session if exists, None otherwise
        """
        if project_id in self._project_sessions:
            return self._project_sessions[project_id]
            
        return self._load_session_from_disk(project_id)

    def update_project_session(
        self,
        project_id: str,
        command: Optional[str] = None,
        conversation_message: Optional[Dict[str, str]] = None
    ) -> bool:
        """Update project session with new activity.
        
        Args:
            project_id: Project identifier
            command: Command to add to history
            conversation_message: Message to add to conversation
            
        Returns:
            True if session was updated, False if not found
        """
        if project_id not in self._project_sessions:
            return False
            
        session = self._project_sessions[project_id]
        
        if command:
            session.add_command(command)
            
        if conversation_message and "role" in conversation_message and "content" in conversation_message:
            session.add_conversation_message(
                role=conversation_message["role"],
                content=conversation_message["content"]
            )
            
        session.update_activity()
        self._save_session_to_disk(project_id, session)
        return True

    def cleanup_expired_sessions(self) -> int:
        """Clean up expired project sessions.
        
        Returns:
            Number of sessions cleaned up
        """
        expired_sessions = []
        
        # Check in-memory sessions
        for project_id, session in list(self._project_sessions.items()):
            if session.is_expired(timedelta(days=7)):
                expired_sessions.append(project_id)
                
        # Check disk sessions
        if self.session_dir.exists():
            for session_file in self.session_dir.glob("project_*.json"):
                try:
                    project_id = session_file.stem.replace("project_", "")
                    if project_id not in self._project_sessions:
                        session = self._load_session_from_disk(project_id)
                        if session and session.is_expired(timedelta(days=7)):
                            expired_sessions.append(project_id)
                except Exception:
                    # If we can't read it, consider it for cleanup
                    project_id = session_file.stem.replace("project_", "")
                    expired_sessions.append(project_id)
                    
        # Clean up expired sessions
        for project_id in expired_sessions:
            self._remove_project_session(project_id)
            
        if expired_sessions:
            self.logger.info(f"Cleaned up {len(expired_sessions)} expired project sessions")
            
        return len(expired_sessions)

    def _remove_project_session(self, project_id: str) -> None:
        """Remove project session from memory and disk."""
        # Remove from memory
        if project_id in self._project_sessions:
            del self._project_sessions[project_id]
            
        # Remove from disk
        session_file = self._get_session_file_path(project_id)
        session_file.unlink(missing_ok=True)

    def get_session_stats(self) -> Dict[str, int]:
        """Get statistics about project sessions.
        
        Returns:
            Dictionary with session statistics
        """
        attached_count = 0
        detached_count = 0
        
        for session in self._project_sessions.values():
            if session.is_attached():
                attached_count += 1
            elif session.is_detached():
                detached_count += 1
                
        return {
            "total_project_sessions": len(self._project_sessions),
            "attached_sessions": attached_count,
            "detached_sessions": detached_count,
            "disk_sessions": len(list(self.session_dir.glob("project_*.json"))) if self.session_dir.exists() else 0
        }

    def list_project_sessions(self) -> Dict[str, Dict[str, any]]:
        """List all project sessions with their status.
        
        Returns:
            Dictionary mapping project_id to session info
        """
        sessions_info = {}
        
        for project_id, session in self._project_sessions.items():
            project_name = session.metadata.get("project_name", project_id)
            sessions_info[project_id] = {
                "project_name": project_name,
                "attachment_state": session.attachment_state,
                "last_activity": session.last_activity.isoformat(),
                "conversation_messages": len(session.conversation_history),
                "attachments_count": session.attachments_count,
                "created_at": session.created_at.isoformat(),
                "last_detached": session.last_detached.isoformat() if session.last_detached else None,
            }
            
        return sessions_info

    async def start_cleanup_task(self) -> None:
        """Start the background cleanup task."""
        if self._cleanup_task is None or self._cleanup_task.done():
            self._cleanup_task = asyncio.create_task(self._cleanup_loop())
            self.logger.info("Project session cleanup task started")

    async def stop_cleanup_task(self) -> None:
        """Stop the background cleanup task."""
        if self._cleanup_task and not self._cleanup_task.done():
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
            self.logger.info("Project session cleanup task stopped")

    async def _cleanup_loop(self) -> None:
        """Background cleanup loop."""
        while True:
            try:
                await asyncio.sleep(self.cleanup_interval)
                cleaned_up = self.cleanup_expired_sessions()
                if cleaned_up > 0:
                    self.logger.info(f"Background cleanup: removed {cleaned_up} expired project sessions")
            except asyncio.CancelledError:
                break
            except Exception as e:
                self.logger.error(
                    "Error in project session cleanup",
                    error=str(e),
                    error_type=e.__class__.__name__,
                )


# Global project session manager instance
_project_session_manager: Optional[ProjectSessionManager] = None


def get_project_session_manager(
    session_dir: Optional[Path] = None, 
    cleanup_interval: float = 3600.0
) -> ProjectSessionManager:
    """Get the global project session manager instance.
    
    Args:
        session_dir: Directory for session storage (only used on first call)
        cleanup_interval: Cleanup interval in seconds (only used on first call)
        
    Returns:
        Global project session manager instance
    """
    global _project_session_manager
    
    if _project_session_manager is None:
        if session_dir is None:
            session_dir = Path("/tmp/remote-claude-sessions")
        _project_session_manager = ProjectSessionManager(session_dir, cleanup_interval)
        
    return _project_session_manager