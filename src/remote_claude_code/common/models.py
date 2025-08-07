"""Data models for client-server communication."""

import json
import uuid
from dataclasses import asdict, dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Any, Optional


class GitProvider(Enum):
    """Supported Git providers."""
    
    GITHUB = "github"
    GITLAB = "gitlab"
    BITBUCKET = "bitbucket"
    CUSTOM = "custom"


@dataclass
class GitConfig:
    """Git configuration for a project."""
    
    provider: GitProvider = GitProvider.GITHUB
    username: str | None = None
    email: str | None = None
    token: str | None = None  # Will be encrypted at rest
    remote_url: str | None = None
    
    def to_dict(self, include_token: bool = False) -> dict[str, Any]:
        """Convert to dictionary with optional token inclusion."""
        data = {
            "provider": self.provider.value if self.provider else None,
            "username": self.username,
            "email": self.email,
            "remote_url": self.remote_url,
        }
        if include_token:
            data["token"] = self.token
        return data
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "GitConfig":
        """Create from dictionary."""
        provider = GitProvider(data.get("provider", GitProvider.GITHUB.value))
        return cls(
            provider=provider,
            username=data.get("username"),
            email=data.get("email"),
            token=data.get("token"),
            remote_url=data.get("remote_url"),
        )


class CommandStatus(Enum):
    """Status of command execution."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class OutputStream(Enum):
    """Output stream types."""

    STDOUT = "stdout"
    STDERR = "stderr"


@dataclass
class CommandRequest:
    """Request to execute a claude-code command on remote server."""

    command: str
    args: list[str]
    working_directory: str | None = None
    environment: dict[str, str] | None = None
    timeout: float = 300.0
    session_id: str | None = None


@dataclass
class OutputChunk:
    """A chunk of output data from command execution."""

    data: str
    stream: str  # "stdout" or "stderr"
    timestamp: datetime | None = None

    def __post_init__(self) -> None:
        if self.timestamp is None:
            self.timestamp = datetime.now()


@dataclass
class ExecutionResult:
    """Final result of command execution."""

    exit_code: int
    execution_time: float
    stdout: str = ""
    stderr: str = ""
    error_message: str | None = None


@dataclass
class CommandResponse:
    """Response containing command execution results."""

    request_id: str
    status: CommandStatus
    result: ExecutionResult | None = None
    output_chunks: list[OutputChunk] | None = None
    error_message: str | None = None

    def __post_init__(self) -> None:
        if self.output_chunks is None:
            self.output_chunks = []


@dataclass
class SessionInfo:
    """Information about a client session."""

    session_id: str
    client_id: str
    created_at: datetime
    last_activity: datetime
    is_active: bool = True


@dataclass
class Message:
    """Base message format for client-server communication."""

    message_type: str
    payload: dict[str, Any]
    message_id: str
    timestamp: datetime | None = None

    def __post_init__(self) -> None:
        if self.timestamp is None:
            self.timestamp = datetime.now()
        if not self.message_id:
            self.message_id = str(uuid.uuid4())

    def to_json(self) -> str:
        """Serialize message to JSON string."""
        data = asdict(self)
        if data["timestamp"]:
            data["timestamp"] = data["timestamp"].isoformat()
        return json.dumps(data)

    @classmethod
    def from_json(cls, json_str: str) -> "Message":
        """Deserialize message from JSON string."""
        data = json.loads(json_str)
        if data.get("timestamp"):
            data["timestamp"] = datetime.fromisoformat(data["timestamp"])
        return cls(**data)


@dataclass
class ServerInfo:
    """Information about server capabilities and status."""

    version: str
    supported_protocols: list[str]
    max_concurrent_executions: int
    authentication_required: bool
    features: dict[str, Any]


@dataclass
class ProjectInfo:
    """Information about a project."""
    
    project_id: str
    name: str
    path: str
    created_at: datetime = None
    last_accessed: datetime = None
    metadata: dict[str, Any] = None
    is_active: bool = True
    
    def __post_init__(self) -> None:
        if self.created_at is None:
            self.created_at = datetime.now()
        if self.last_accessed is None:
            self.last_accessed = datetime.now()
        if self.metadata is None:
            self.metadata = {}
    
    def update_access_time(self) -> None:
        """Update the last accessed timestamp."""
        self.last_accessed = datetime.now()
    
    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary with proper serialization."""
        return {
            "project_id": self.project_id,
            "name": self.name,
            "path": self.path,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "last_accessed": self.last_accessed.isoformat() if self.last_accessed else None,
            "metadata": self.metadata,
            "is_active": self.is_active,
        }
    
    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectInfo":
        """Create from dictionary."""
        return cls(
            project_id=data["project_id"],
            name=data["name"],
            path=data["path"],
            created_at=datetime.fromisoformat(data["created_at"]) if data.get("created_at") else None,
            last_accessed=datetime.fromisoformat(data["last_accessed"]) if data.get("last_accessed") else None,
            metadata=data.get("metadata", {}),
            is_active=data.get("is_active", True),
        )


@dataclass
class ProjectListResponse:
    """Response for project list requests."""
    
    projects: list[ProjectInfo]
    current_project_id: Optional[str] = None
    total_count: int = 0
    
    def __post_init__(self) -> None:
        if self.total_count == 0:
            self.total_count = len(self.projects)


@dataclass
class ProjectSwitchRequest:
    """Request to switch to a different project."""
    
    project_id: str
    session_id: Optional[str] = None


@dataclass
class ProjectScanRequest:
    """Request to scan for projects."""
    
    root_paths: Optional[list[str]] = None
    force_rescan: bool = False


@dataclass
class GitConfigRequest:
    """Request to configure Git settings for a project."""
    
    provider: str = "github"
    username: str | None = None
    email: str | None = None
    token: str | None = None
    remote_url: str | None = None


@dataclass
class GitConfigResponse:
    """Response containing Git configuration (without sensitive data)."""
    
    provider: str | None = None
    username: str | None = None
    email: str | None = None
    remote_url: str | None = None
    has_token: bool = False


# Protocol utilities
def serialize_dataclass(obj: Any) -> dict[str, Any]:
    """Serialize a dataclass to a dictionary with datetime handling."""
    data = asdict(obj)
    return _convert_datetimes_to_isoformat(data)


def _convert_datetimes_to_isoformat(data: Any) -> Any:
    """Recursively convert datetime objects to ISO format strings."""
    if isinstance(data, datetime):
        return data.isoformat()
    elif isinstance(data, dict):
        return {k: _convert_datetimes_to_isoformat(v) for k, v in data.items()}
    elif isinstance(data, list):
        return [_convert_datetimes_to_isoformat(item) for item in data]
    elif isinstance(data, Enum):
        return data.value
    return data


def deserialize_command_request(data: dict[str, Any]) -> CommandRequest:
    """Deserialize dictionary to CommandRequest."""
    return CommandRequest(**data)


def deserialize_command_response(data: dict[str, Any]) -> CommandResponse:
    """Deserialize dictionary to CommandResponse."""
    if data.get("result"):
        data["result"] = ExecutionResult(**data["result"])
    if data.get("output_chunks"):
        chunks = []
        for chunk_data in data["output_chunks"]:
            if chunk_data.get("timestamp"):
                chunk_data["timestamp"] = datetime.fromisoformat(chunk_data["timestamp"])
            chunks.append(OutputChunk(**chunk_data))
        data["output_chunks"] = chunks
    if data.get("status"):
        data["status"] = CommandStatus(data["status"])
    return CommandResponse(**data)


def create_request_message(command_request: CommandRequest) -> Message:
    """Create a Message containing a CommandRequest."""
    return Message(
        message_type="command_request",
        payload=serialize_dataclass(command_request),
        message_id=str(uuid.uuid4()),
    )


def create_response_message(command_response: CommandResponse) -> Message:
    """Create a Message containing a CommandResponse."""
    return Message(
        message_type="command_response", 
        payload=serialize_dataclass(command_response),
        message_id=str(uuid.uuid4()),
    )
