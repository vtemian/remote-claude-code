"""Project management for remote claude-code server."""

import asyncio
import json
import os
import subprocess
import uuid
from pathlib import Path
from typing import Dict, List, Optional, Set

from ..common.exceptions import ValidationError, ExecutionError
from ..common.logging import get_logger
from ..common.models import ProjectInfo, ExecutionResult, GitConfig, GitProvider
from ..common.security import encrypt_token, decrypt_token, transform_git_url_with_token
from ..config.server import ServerConfig


class ProjectManager:
    """Manages project discovery, creation, and lifecycle."""

    def __init__(self, config: ServerConfig) -> None:
        """Initialize project manager.

        Args:
            config: Server configuration
        """
        self.config = config
        self.logger = get_logger("project_manager")
        
        # In-memory project storage
        self._projects: Dict[str, ProjectInfo] = {}
        self._projects_by_path: Dict[str, str] = {}  # path -> project_id
        self._current_project_id: Optional[str] = None
    
    def _validate_git_url(self, git_url: str) -> bool:
        """Validate Git URL format.
        
        Args:
            git_url: Git repository URL
            
        Returns:
            True if URL is valid, False otherwise
        """
        if not git_url or not isinstance(git_url, str):
            return False
            
        git_url = git_url.strip()
        if not git_url:
            return False
        
        # Handle GitHub shorthand (user/repo)
        if "/" in git_url and not git_url.startswith(("http", "git@", "ssh://", "file://")):
            parts = git_url.split("/")
            return len(parts) == 2 and all(part.strip() for part in parts)
        
        # Handle various URL formats
        valid_prefixes = [
            "https://",
            "http://",
            "git@",
            "ssh://",
            "file://",
        ]
        
        return any(git_url.startswith(prefix) for prefix in valid_prefixes)
    
    def _normalize_git_url(self, git_url: str) -> str:
        """Normalize Git URL to a standard format.
        
        Args:
            git_url: Raw Git URL input
            
        Returns:
            Normalized Git URL
            
        Raises:
            ValidationError: If URL format is invalid
        """
        if not self._validate_git_url(git_url):
            raise ValidationError(f"Invalid Git URL format: {git_url}")
        
        git_url = git_url.strip()
        
        # Handle GitHub shorthand (user/repo -> https://github.com/user/repo.git)
        if "/" in git_url and not git_url.startswith(("http", "git@", "ssh://", "file://")):
            return f"https://github.com/{git_url}.git"
        
        # Ensure HTTPS URLs end with .git
        if git_url.startswith("https://") and not git_url.endswith(".git"):
            return f"{git_url}.git"
        
        return git_url
    
    def _extract_repo_name_from_url(self, git_url: str) -> str | None:
        """Extract repository name from Git URL.
        
        Args:
            git_url: Git repository URL
            
        Returns:
            Repository name or None if cannot be determined
        """
        if not git_url:
            return None
        
        # Handle GitHub shorthand (user/repo)
        if "/" in git_url and not git_url.startswith(("http", "git@", "ssh://", "file://")):
            return git_url.split("/")[-1]
        
        # Handle full URLs
        # Remove .git suffix if present
        if git_url.endswith('.git'):
            git_url = git_url[:-4]
        
        # Extract repository name from URL path
        if "/" in git_url:
            return git_url.split("/")[-1]
        
        return None

    async def discover_projects(
        self, 
        root_paths: Optional[List[str]] = None,
        force_rescan: bool = False
    ) -> List[ProjectInfo]:
        """Discover projects in the specified root paths.

        Args:
            root_paths: Paths to search for projects. If None, uses config defaults.
            force_rescan: Whether to force a rescan of existing projects

        Returns:
            List of discovered project information
        """
        # Check if auto-discovery is disabled
        if not getattr(self.config, 'project_auto_discovery', True):
            self.logger.info("Project auto-discovery is disabled")
            return []
        
        if root_paths is None:
            root_paths = getattr(self.config, 'project_search_paths', ["/tmp/projects"])
        
        discovered_projects = []
        max_depth = getattr(self.config, 'project_discovery_depth', 3)
        
        for root_path in root_paths:
            root = Path(root_path)
            if not root.exists() or not root.is_dir():
                self.logger.debug(f"Root path does not exist or is not a directory: {root_path}")
                continue
            
            # Skip system directories entirely
            if self._is_system_directory(root):
                self.logger.debug(f"Skipping system directory: {root_path}")
                continue
                
            # Check if this root path is within allowed working directories
            if not self.config.is_working_dir_allowed(str(root)):
                self.logger.debug(f"Root path not in allowed working directories: {root_path}")
                continue
                
            try:
                projects = await self._scan_directory(root, force_rescan, current_depth=0, max_depth=max_depth)
                discovered_projects.extend(projects)
            except Exception as e:
                self.logger.error(f"Error scanning directory {root_path}: {e}")
        
        self.logger.info(f"Discovered {len(discovered_projects)} actual projects")
        return discovered_projects

    async def _scan_directory(self, root_path: Path, force_rescan: bool = False, current_depth: int = 0, max_depth: int = 3) -> List[ProjectInfo]:
        """Scan a directory for projects."""
        projects = []
        
        # Check if root_path itself should be treated as a project
        # Only consider directories that exist and are accessible
        if self._is_potential_project(root_path):
            existing_project_id = self._projects_by_path.get(str(root_path))
            
            if existing_project_id and not force_rescan:
                # Project already exists, just update access time
                existing_project = self._projects[existing_project_id]
                existing_project.update_access_time()
                projects.append(existing_project)
            else:
                # Create new project or update existing
                project_info = self._create_project_info(root_path)
                if existing_project_id and force_rescan:
                    project_info.project_id = existing_project_id
                    self._projects[existing_project_id] = project_info
                else:
                    project_id = str(uuid.uuid4())
                    project_info.project_id = project_id
                    self._projects[project_id] = project_info
                    self._projects_by_path[str(root_path)] = project_id
                
                projects.append(project_info)
                self.logger.debug(f"Found project: {project_info.name}")
        
        # Scan subdirectories (limited depth to avoid performance issues)
        if current_depth < max_depth:
            try:
                for child in root_path.iterdir():
                    if child.is_dir() and self._should_scan_subdirectory(child):
                        child_projects = await self._scan_directory(
                            child, force_rescan, current_depth + 1, max_depth
                        )
                        projects.extend(child_projects)
            except (OSError, PermissionError) as e:
                self.logger.debug(f"Cannot access directory {root_path}: {e}")
        
        return projects

    def _is_potential_project(self, path: Path) -> bool:
        """Check if a directory should be treated as a project.
        
        Uses intelligent criteria to detect actual projects:
        - Must have project indicators (git repo, project files, etc.)
        - Exclude system directories and common non-project paths
        - Respect minimum depth requirements
        """
        if not path.is_dir():
            return False
        
        # Skip system directories and common non-project paths
        if self._is_system_directory(path):
            return False
        
        # Skip directories that are clearly not projects
        skip_dirs = {
            "node_modules", ".git", ".venv", "venv", "__pycache__", 
            ".pytest_cache", "dist", "build", ".next", ".nuxt",
            "target", "bin", "obj", "out", "logs", "tmp", "temp",
            ".cache", ".config", ".local", ".ssh", "Library", "Applications",
            "System", "usr", "var", "etc", "dev", "proc", "sys", "boot",
            "media", "mnt", "run", "srv", "snap"
        }
        
        if path.name in skip_dirs or path.name.startswith('.'):
            return False
        
        # Check minimum depth requirement to avoid root-level directories
        if self._is_too_shallow(path):
            return False
        
        # Must have actual project indicators
        return self._has_project_indicators(path)
    
    def _is_system_directory(self, path: Path) -> bool:
        """Check if a directory is a system directory that should be excluded."""
        path_str = str(path.resolve())
        
        # Common system paths to exclude
        system_paths = [
            "/app", "/app/data", "/app/config", "/app/logs", "/app/cache",
            "/root", "/bin", "/sbin", "/lib", "/lib64", "/usr", "/var", "/etc",
            "/dev", "/proc", "/sys", "/boot", "/media", "/mnt", "/run", "/srv",
            "/snap", "/opt/miniconda3", "/opt/conda", "/opt/homebrew", 
            "/System", "/Library", "/Applications", "/Volumes",
            "/Windows", "/Program Files", "/Program Files (x86)", "/ProgramData"
        ]
        
        # Check if path starts with any system path
        for sys_path in system_paths:
            if path_str.startswith(sys_path + "/") or path_str == sys_path:
                return True
        
        # Special case for macOS /private - exclude /private/var, /private/etc but not /private/tmp
        if path_str.startswith("/private/var/") or path_str == "/private/var":
            return True
        if path_str.startswith("/private/etc/") or path_str == "/private/etc":
            return True
        
        # Check for Docker/container specific paths
        if path_str.startswith("/app") and "projects" not in path_str:
            return True
        
        return False
    
    def _is_too_shallow(self, path: Path) -> bool:
        """Check if directory is too shallow (at root level) to be a project."""
        path_parts = path.resolve().parts
        
        # Exclude root-level directories on Unix/Linux
        if len(path_parts) <= 2:  # e.g., "/", "/home", "/tmp", "/opt"
            return True
        
        # Exclude user home directories directly under /Users or /home
        if (len(path_parts) == 3 and 
            path_parts[1] in ['Users', 'home'] and 
            not any(indicator in path.name.lower() for indicator in ['project', 'dev', 'code', 'src', 'work'])):
            return True
        
        return False
    
    def _has_project_indicators(self, path: Path) -> bool:
        """Check if directory has indicators that it's an actual project."""
        if not path.is_dir():
            return False
        
        try:
            # Check for Git repository
            if (path / ".git").exists():
                return True
            
            # Check for common project files
            project_files = [
                "package.json",        # Node.js
                "pyproject.toml",      # Python (modern)
                "requirements.txt",    # Python
                "setup.py",            # Python (legacy)
                "Pipfile",             # Python (pipenv)
                "poetry.lock",         # Python (poetry)
                "Cargo.toml",          # Rust
                "go.mod",              # Go
                "pom.xml",             # Java (Maven)
                "build.gradle",        # Java (Gradle)
                "Makefile",            # Make
                "makefile",            # Make (lowercase)
                "CMakeLists.txt",      # CMake
                "composer.json",       # PHP
                "Gemfile",             # Ruby
                "mix.exs",             # Elixir
                "deno.json",           # Deno
                "bun.lockb",           # Bun
                ".project",            # Eclipse
                ".vscode",             # VS Code workspace
                "README.md",           # Documentation
                "README.rst",          # Documentation
                "README.txt",          # Documentation
                "LICENSE",             # License file
                "CHANGELOG.md",        # Changelog
                "docker-compose.yml",  # Docker Compose
                "Dockerfile",          # Docker
                ".dockerignore",       # Docker
                ".gitignore",          # Git ignore
                "config.toml",         # Configuration
                "config.yaml",         # Configuration
                "config.yml",          # Configuration
                "config.json",         # Configuration
            ]
            
            for file_name in project_files:
                if (path / file_name).exists():
                    return True
            
            # Check for common project directories (but only if they contain files)
            project_dirs = ["src", "lib", "app", "tests", "test", "docs", "scripts", "bin"]
            for dir_name in project_dirs:
                project_dir = path / dir_name
                if project_dir.is_dir():
                    # Check if directory has files (not empty)
                    try:
                        if any(item.is_file() for item in project_dir.iterdir()):
                            return True
                    except (OSError, PermissionError):
                        continue
            
            # Check for manually created projects (from metadata)
            project_id = self._projects_by_path.get(str(path))
            if project_id and project_id in self._projects:
                project = self._projects[project_id]
                if project.metadata and (
                    project.metadata.get("creation_time") or 
                    project.metadata.get("source") == "manual_creation"
                ):
                    return True
            
            return False
            
        except (OSError, PermissionError):
            return False

    def _create_project_info(self, path: Path) -> ProjectInfo:
        """Create a simple ProjectInfo for the given path."""
        return ProjectInfo(
            project_id="",  # Will be set by caller
            name=path.name,
            path=str(path),
            metadata={},
        )

    def _should_scan_subdirectory(self, path: Path) -> bool:
        """Determine if a subdirectory should be scanned for projects."""
        # Skip system directories
        if self._is_system_directory(path):
            return False
        
        # Skip common directories that are unlikely to contain projects
        skip_dirs = {
            "node_modules", ".git", ".venv", "venv", "__pycache__", 
            ".pytest_cache", "dist", "build", ".next", ".nuxt",
            "target", "bin", "obj", "out", "logs", "tmp", "temp",
            ".cache", ".config", ".local", ".ssh", "Library", "Applications",
            "System", "usr", "var", "etc", "dev", "proc", "sys", "boot",
            "media", "mnt", "run", "srv", "snap", "data", "config"
        }
        
        return path.name not in skip_dirs and not path.name.startswith('.')
    
    def _find_best_project_directory(self, project_name: str) -> str:
        """Find the best allowed directory to create a new project.
        
        Args:
            project_name: Name of the project to create
            
        Returns:
            Best allowed directory path for the project
            
        Raises:
            ExecutionError: If no suitable directory is found
        """
        # Preferred directories in order of preference
        preferred_dirs = [
            "/tmp/projects",
            "/workspace", 
            "/opt/projects",
            "/home/projects",
            "/Users/" + os.environ.get("USER", "user") + "/projects" if os.environ.get("USER") else None,
            "/tmp",
            os.getcwd() if os.getcwd() != "/app" else None,
        ]
        
        # Filter out None values and directories that don't exist or aren't allowed
        for directory in preferred_dirs:
            if not directory:
                continue
                
            # Check if this directory is allowed
            if not self.config.is_working_dir_allowed(directory):
                continue
                
            # Try to create the directory if it doesn't exist
            try:
                Path(directory).mkdir(parents=True, exist_ok=True)
                # Test if we can actually write to it
                test_path = Path(directory) / f".test_{project_name}"
                test_path.touch()
                test_path.unlink()
                
                self.logger.info(f"Selected project directory: {directory}")
                return directory
            except (OSError, PermissionError, FileNotFoundError) as e:
                self.logger.debug(f"Cannot use directory {directory}: {e}")
                continue
        
        # If no preferred directory works, try to find any allowed directory
        for allowed_pattern in self.config.allowed_working_dirs or []:
            # Convert pattern to concrete path by removing wildcards
            if allowed_pattern.endswith("/*"):
                base_dir = allowed_pattern[:-2]
            else:
                base_dir = allowed_pattern
                
            try:
                Path(base_dir).mkdir(parents=True, exist_ok=True)
                if Path(base_dir).exists() and Path(base_dir).is_dir():
                    # Test write access
                    test_path = Path(base_dir) / f".test_{project_name}"
                    test_path.touch()
                    test_path.unlink()
                    
                    self.logger.info(f"Using allowed directory: {base_dir}")
                    return base_dir
            except (OSError, PermissionError, FileNotFoundError):
                continue
        
        # Last resort - use /tmp if allowed
        if self.config.is_working_dir_allowed("/tmp"):
            try:
                Path("/tmp").mkdir(parents=True, exist_ok=True)
                return "/tmp"
            except (OSError, PermissionError):
                pass
        
        raise ExecutionError(
            f"Cannot find a suitable directory to create project '{project_name}'. "
            f"Available allowed directories: {self.config.allowed_working_dirs}"
        )

    async def get_project(self, project_identifier: str) -> Optional[ProjectInfo]:
        """Get project by ID or name.
        
        Args:
            project_identifier: Either project ID or project name
            
        Returns:
            ProjectInfo if found, None otherwise
        """
        # First try exact ID match
        if project_identifier in self._projects:
            return self._projects[project_identifier]
        
        # Then try name match (case-insensitive)
        for project in self._projects.values():
            if project.name.lower() == project_identifier.lower():
                return project
        
        # Finally try partial name match
        for project in self._projects.values():
            if project_identifier.lower() in project.name.lower():
                return project
                
        return None

    async def get_project_by_name(self, name: str) -> Optional[ProjectInfo]:
        """Get project by name (case-insensitive).
        
        Args:
            name: Project name to search for
            
        Returns:
            ProjectInfo if found, None otherwise
        """
        for project in self._projects.values():
            if project.name.lower() == name.lower():
                return project
        return None
    
    async def get_project_by_path(self, path: str) -> Optional[ProjectInfo]:
        """Get project by path."""
        project_id = self._projects_by_path.get(path)
        if project_id:
            return self._projects.get(project_id)
        return None

    async def list_projects(self) -> List[ProjectInfo]:
        """List all known projects."""
        return list(self._projects.values())

    async def get_current_project(self) -> Optional[ProjectInfo]:
        """Get the current active project."""
        if self._current_project_id:
            return self._projects.get(self._current_project_id)
        return None

    async def set_current_project(self, project_identifier: str) -> bool:
        """Set the current active project by ID or name.
        
        Args:
            project_identifier: Either project ID or project name
            
        Returns:
            True if project was found and set, False otherwise
        """
        project = await self.get_project(project_identifier)
        if project:
            self._current_project_id = project.project_id
            project.update_access_time()
            self.logger.info(f"Switched to project: {project.name} ({project.project_id})")
            return True
        return False

    async def create_project(
        self, 
        name: str, 
        path: Optional[str] = None, 
        metadata: Optional[Dict[str, any]] = None,
        init_git: bool = True
    ) -> ProjectInfo:
        """Create a new project manually."""
        # Generate path if not provided
        if not path:
            base_dir = self._find_best_project_directory(name)
            path = str(Path(base_dir) / name)
            self.logger.info(f"Generated project path: {path}")
        
        # Resolve and validate path
        project_path = Path(path).resolve()
        
        # Create directory if it doesn't exist
        try:
            project_path.mkdir(parents=True, exist_ok=True)
            self.logger.info(f"Created directory: {project_path}")
        except Exception as e:
            raise ExecutionError(f"Failed to create project directory: {e}")
        
        if not self.config.is_working_dir_allowed(str(project_path)):
            raise ValidationError(f"Project path is not in allowed working directories: {project_path}")
        
        # Check if project already exists at this path
        path_str = str(project_path)
        existing_project_id = self._projects_by_path.get(path_str)
        if existing_project_id:
            raise ValidationError(f"Project already exists at path: {path_str}")
        
        # Initialize git repository if requested
        if init_git:
            await self._init_git_repository(str(project_path))
        
        # Create new project
        project_id = str(uuid.uuid4())
        project_metadata = metadata or {}
        project_metadata["source"] = "manual_creation"
        project_metadata["creation_time"] = str(asyncio.get_event_loop().time())
        if init_git:
            project_metadata["git_initialized"] = True
            
        project_info = ProjectInfo(
            project_id=project_id,
            name=name,
            path=path_str,
            metadata=project_metadata,
        )
        
        self._projects[project_id] = project_info
        self._projects_by_path[path_str] = project_id
        
        self.logger.info(f"Created project: {name} at {path_str} (git_init: {init_git})")
        return project_info

    async def create_project_from_git(
        self, 
        git_url: str, 
        name: Optional[str] = None, 
        destination_dir: Optional[str] = None
    ) -> ProjectInfo:
        """Create a new project by cloning a Git repository.
        
        Args:
            git_url: Git repository URL to clone
            name: Project name (derived from repo if not provided)
            destination_dir: Parent directory for clone (uses best allowed dir if not provided)
            
        Returns:
            ProjectInfo for the created project
            
        Raises:
            ValidationError: If git_url is invalid or name cannot be derived
            ExecutionError: If clone operation fails
        """
        # Validate and normalize the Git URL
        normalized_url = self._normalize_git_url(git_url)
        
        # Derive project name from repository if not provided
        if not name:
            name = self._extract_repo_name_from_url(git_url)
            if not name:
                raise ValidationError(f"Cannot derive project name from Git URL: {git_url}")
        
        # Determine destination directory
        if not destination_dir:
            destination_dir = self._find_best_project_directory(name)
            self.logger.info(f"Generated destination directory for git clone: {destination_dir}")
        
        destination_path = Path(destination_dir) / name
        
        # Clone the repository
        clone_result = await self.git_clone(
            repository_url=normalized_url,
            project_name=name,
            destination_path=str(destination_path)
        )
        
        if clone_result.exit_code != 0:
            raise ExecutionError(f"Failed to clone repository: {clone_result.error_message or clone_result.stderr}")
        
        # Create project entry for the cloned repository
        project = await self.create_project(
            name=name,
            path=str(destination_path.resolve()),
            metadata={
                "repository_url": normalized_url,
                "creation_time": str(asyncio.get_event_loop().time()),
                "source": "git_clone"
            },
            init_git=False  # Don't initialize git - repository was already cloned!
        )
        
        # Apply additional git configuration to the cloned repository
        try:
            await self._setup_git_config(str(destination_path.resolve()))
        except Exception as e:
            self.logger.warning(f"Could not apply additional git config to cloned repo: {e}")
        
        self.logger.info(f"Successfully created project '{name}' from Git repository: {git_url}")
        return project

    async def delete_project(self, project_id: str) -> bool:
        """Remove a project from management."""
        project = self._projects.get(project_id)
        if not project:
            return False
        
        # Remove from mappings
        self._projects.pop(project_id)
        self._projects_by_path.pop(project.path, None)
        
        # Clear current project if it was the deleted one
        if self._current_project_id == project_id:
            self._current_project_id = None
        
        self.logger.info(f"Deleted project: {project.name} ({project_id})")
        return True

    async def get_project_stats(self) -> Dict[str, any]:
        """Get statistics about managed projects."""
        return {
            "total_projects": len(self._projects),
            "active_projects": len([p for p in self._projects.values() if p.is_active]),
            "current_project_id": self._current_project_id,
        }





    def find_project_for_path(self, working_dir: str) -> Optional[ProjectInfo]:
        """Find the best matching project for a given working directory.
        
        This method looks for projects that contain the given path,
        selecting the most specific (deepest) match.
        
        Args:
            working_dir: Directory to find project for
            
        Returns:
            Best matching project info, or None if no match found
        """
        working_path = Path(working_dir).resolve()
        best_match = None
        best_match_depth = -1
        
        for project in self._projects.values():
            project_path = Path(project.path).resolve()
            
            # Check if working_dir is within this project
            try:
                if working_path == project_path or project_path in working_path.parents:
                    # Calculate depth - more specific paths have higher depth
                    depth = len(project_path.parts)
                    if depth > best_match_depth:
                        best_match = project
                        best_match_depth = depth
            except (OSError, ValueError):
                # Handle path resolution issues
                continue
        
        return best_match

    async def _transform_git_urls_in_command(self, cmd: List[str], username: str, token: str, project_path: str) -> List[str]:
        """Transform git URLs in a command to include authentication credentials.
        
        Args:
            cmd: Git command as list
            username: Git username
            token: Git token
            project_path: Project path to resolve remote URLs
            
        Returns:
            Modified command with authenticated URLs
        """
        if len(cmd) < 2:
            return cmd
        
        git_cmd = cmd[1]  # The git subcommand (clone, push, etc.)
        new_cmd = cmd[:]  # Copy the command
        
        # Handle different git commands that might need URL transformation
        if git_cmd == "clone" and len(cmd) > 2:
            # git clone <url> [directory]
            original_url = cmd[2]
            new_cmd[2] = transform_git_url_with_token(original_url, username, token)
        
        elif git_cmd in ["push", "pull", "fetch"] and len(cmd) > 2:
            # These might have remote names, need to check git config
            try:
                # Get remote URL from git config
                remote_name = cmd[2] if len(cmd) > 2 else "origin"
                get_url_cmd = ["git", "config", "--get", f"remote.{remote_name}.url"]
                
                process = await asyncio.create_subprocess_exec(
                    *get_url_cmd,
                    cwd=project_path,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE
                )
                stdout_data, _ = await process.communicate()
                
                if process.returncode == 0 and stdout_data:
                    current_url = stdout_data.decode().strip()
                    new_url = transform_git_url_with_token(current_url, username, token)
                    
                    # Set the URL temporarily for this command
                    set_url_cmd = ["git", "config", f"remote.{remote_name}.url", new_url]
                    await asyncio.create_subprocess_exec(
                        *set_url_cmd,
                        cwd=project_path,
                        stdout=asyncio.subprocess.DEVNULL,
                        stderr=asyncio.subprocess.DEVNULL
                    )
                    
                    # Note: URL will be reset after command execution if needed
                    self.logger.debug(f"Temporarily set remote URL with credentials for {git_cmd}")
                    
            except Exception as e:
                self.logger.debug(f"Could not transform remote URL: {e}")
        
        return new_cmd

    async def _run_git_command(self, args: List[str], project_path: str, timeout: float = 30.0) -> ExecutionResult:
        """Run a git command in the specified project directory.
        
        Args:
            args: Git command arguments (without 'git' prefix)
            project_path: Project directory to run git command in
            timeout: Command timeout in seconds
            
        Returns:
            ExecutionResult with command output and status
            
        Raises:
            ExecutionError: If git command fails or project path is invalid
        """
        # Validate project path
        project_dir = Path(project_path)
        if not project_dir.exists() or not project_dir.is_dir():
            raise ExecutionError(f"Project directory does not exist: {project_path}")
        
        # Validate path is allowed
        if not self.config.is_working_dir_allowed(project_path):
            raise ExecutionError(f"Project path not allowed: {project_path}")
        
        # Prepare git command
        cmd = ["git"] + args
        
        # Setup environment with server-wide Git credentials
        env = dict(os.environ)
        git_username = self.config.git_username
        git_token = None
        
        if self.config.git_token:
            try:
                git_token = decrypt_token(self.config.git_token)
            except Exception as e:
                self.logger.warning(f"Failed to decrypt Git token: {e}")
                git_token = None
        
        # Set environment variables for git authentication
        if git_username and git_token:
            env.update({
                'GIT_USERNAME': git_username,
                'GIT_PASSWORD': git_token,
                'GIT_ASKPASS': 'echo',  # Prevents interactive password prompts
                'GIT_TERMINAL_PROMPT': '0',  # Disables terminal prompts
            })
            self.logger.debug(f"Injected Git credentials for user: {git_username}")
        
        # Transform URLs for commands that might need authentication
        if args and any(cmd in args[0] for cmd in ['clone', 'push', 'pull', 'fetch']) and git_username and git_token:
            cmd = await self._transform_git_urls_in_command(cmd, git_username, git_token, project_path)
        
        self.logger.info(f"Running git command in {project_path}: {' '.join(cmd[:2])}...")  # Don't log full command to avoid token exposure
        
        try:
            # Run git command in project directory
            process = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=project_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env
            )
            
            try:
                stdout_data, stderr_data = await asyncio.wait_for(
                    process.communicate(),
                    timeout=timeout
                )
            except asyncio.TimeoutError:
                process.kill()
                await process.wait()
                raise ExecutionError(f"Git command timed out after {timeout} seconds")
            
            stdout = stdout_data.decode('utf-8', errors='replace') if stdout_data else ""
            stderr = stderr_data.decode('utf-8', errors='replace') if stderr_data else ""
            exit_code = process.returncode or 0
            
            result = ExecutionResult(
                exit_code=exit_code,
                stdout=stdout,
                stderr=stderr,
                execution_time=0.0  # Not tracking exact time for simplicity
            )
            
            if exit_code != 0:
                result.error_message = f"Git command failed with exit code {exit_code}: {stderr}"
                self.logger.warning(f"Git command failed: {' '.join(cmd)}", 
                                  exit_code=exit_code, 
                                  stderr=stderr)
            else:
                self.logger.info(f"Git command succeeded: {' '.join(cmd)}")
            
            return result
            
        except FileNotFoundError:
            raise ExecutionError("Git is not installed or not in PATH")
        except Exception as e:
            self.logger.error(f"Error executing git command: {e}")
            raise ExecutionError(f"Error executing git command: {e}")

    async def git_status(self, project_id: str) -> ExecutionResult:
        """Get git status for a project.
        
        Args:
            project_id: Project ID
            
        Returns:
            ExecutionResult with git status output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        return await self._run_git_command(["status", "--porcelain", "-b"], project.path)

    async def git_add(self, project_id: str, files: Optional[List[str]] = None) -> ExecutionResult:
        """Add files to git staging area.
        
        Args:
            project_id: Project ID
            files: List of files to add (default: add all)
            
        Returns:
            ExecutionResult with git add output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["add"]
        if files:
            args.extend(files)
        else:
            args.append(".")
        
        return await self._run_git_command(args, project.path)

    async def git_commit(self, project_id: str, message: str, files: Optional[List[str]] = None) -> ExecutionResult:
        """Commit changes to git repository.
        
        Args:
            project_id: Project ID
            message: Commit message
            files: Specific files to commit (optional)
            
        Returns:
            ExecutionResult with git commit output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["commit", "-m", message]
        if files:
            args.extend(files)
        
        return await self._run_git_command(args, project.path)

    async def git_push(self, project_id: str, remote: str = "origin", branch: Optional[str] = None) -> ExecutionResult:
        """Push changes to remote git repository.
        
        Args:
            project_id: Project ID
            remote: Remote name (default: origin)
            branch: Branch name (optional)
            
        Returns:
            ExecutionResult with git push output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["push", remote]
        if branch:
            args.append(branch)
        
        return await self._run_git_command(args, project.path, timeout=60.0)  # Longer timeout for push

    async def git_pull(self, project_id: str, remote: str = "origin", branch: Optional[str] = None) -> ExecutionResult:
        """Pull changes from remote git repository.
        
        Args:
            project_id: Project ID
            remote: Remote name (default: origin)
            branch: Branch name (optional)
            
        Returns:
            ExecutionResult with git pull output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["pull", remote]
        if branch:
            args.append(branch)
        
        return await self._run_git_command(args, project.path, timeout=60.0)  # Longer timeout for pull

    async def git_init(self, project_id: str, bare: bool = False) -> ExecutionResult:
        """Initialize git repository in project directory.
        
        Args:
            project_id: Project ID
            bare: Whether to create a bare repository
            
        Returns:
            ExecutionResult with git init output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["init"]
        if bare:
            args.append("--bare")
        
        return await self._run_git_command(args, project.path)

    async def git_clone(self, repository_url: str, project_name: str, destination_path: str) -> ExecutionResult:
        """Clone a git repository and create a new project.
        
        Args:
            repository_url: URL of repository to clone
            project_name: Name for the new project
            destination_path: Directory where to clone the repository
            
        Returns:
            ExecutionResult with git clone output
            
        Raises:
            ValidationError: If repository URL is invalid or path issues
            ExecutionError: If clone operation fails
        """
        # Validate and normalize repository URL
        normalized_url = self._normalize_git_url(repository_url)
        
        dest_dir = Path(destination_path)
        if not dest_dir.parent.exists():
            raise ExecutionError(f"Parent directory does not exist: {dest_dir.parent}")
        
        # Check if destination already exists
        if dest_dir.exists():
            raise ExecutionError(f"Destination directory already exists: {dest_dir}")
        
        # Validate destination path is allowed
        if not self.config.is_working_dir_allowed(str(dest_dir.parent)):
            raise ExecutionError(f"Destination path not allowed: {dest_dir.parent}")
        
        # Attempt clone with multiple strategies
        clone_attempts = []
        
        # Strategy 1: Try with server-configured authentication if available
        git_username = self.config.git_username
        git_token = None
        
        if self.config.git_token:
            try:
                git_token = decrypt_token(self.config.git_token)
                self.logger.debug(f"Successfully decrypted Git token for authentication")
            except Exception as e:
                self.logger.warning(f"Failed to decrypt Git token, will try without authentication: {e}")
                git_token = None
        
        if git_username and git_token:
            clone_attempts.append({
                'name': 'authenticated_clone',
                'url': transform_git_url_with_token(normalized_url, git_username, git_token),
                'env': {
                    'GIT_USERNAME': git_username,
                    'GIT_PASSWORD': git_token,
                    'GIT_ASKPASS': 'echo',  # Prevents interactive password prompts
                    'GIT_TERMINAL_PROMPT': '0',  # Disables terminal prompts
                }
            })
        
        # Strategy 2: Try public clone (no authentication)
        clone_attempts.append({
            'name': 'public_clone',
            'url': normalized_url,
            'env': {
                'GIT_ASKPASS': 'echo',  # Prevents interactive password prompts
                'GIT_TERMINAL_PROMPT': '0',  # Disables terminal prompts
            }
        })
        
        last_result = None
        all_errors = []
        
        for attempt in clone_attempts:
            self.logger.info(f"Attempting {attempt['name']} for {normalized_url} to {dest_dir}")
            
            # Setup environment
            env = dict(os.environ)
            env.update(attempt['env'])
            
            # Run git clone
            args = ["clone", attempt['url'], str(dest_dir)]
            
            try:
                process = await asyncio.create_subprocess_exec(
                    "git", *args,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=env
                )
                
                stdout_data, stderr_data = await asyncio.wait_for(
                    process.communicate(),
                    timeout=300.0  # 5 minute timeout for clone
                )
                
                stdout = stdout_data.decode('utf-8', errors='replace') if stdout_data else ""
                stderr = stderr_data.decode('utf-8', errors='replace') if stderr_data else ""
                exit_code = process.returncode or 0
                
                result = ExecutionResult(
                    exit_code=exit_code,
                    stdout=stdout,
                    stderr=stderr,
                    execution_time=0.0
                )
                
                if exit_code == 0:
                    self.logger.info(f"Successfully cloned repository using {attempt['name']}")
                    
                    # Add clone method information to the result
                    result.stdout += f"\n✓ Repository cloned successfully using {attempt['name']}"
                    
                    return result
                else:
                    error_msg = f"{attempt['name']} failed with exit code {exit_code}: {stderr}"
                    all_errors.append(error_msg)
                    self.logger.warning(error_msg)
                    last_result = result
                    
                    # Clean up partial clone directory if it exists
                    await self._cleanup_failed_clone(dest_dir)
                    
                    # Continue to next attempt
                    continue
                    
            except asyncio.TimeoutError:
                error_msg = f"{attempt['name']} timed out after 300 seconds"
                all_errors.append(error_msg)
                self.logger.error(error_msg)
                await self._cleanup_failed_clone(dest_dir)
                continue
                
            except FileNotFoundError:
                raise ExecutionError("Git is not installed or not in PATH")
                
            except Exception as e:
                error_msg = f"{attempt['name']} failed with error: {e}"
                all_errors.append(error_msg)
                self.logger.error(error_msg)
                await self._cleanup_failed_clone(dest_dir)
                continue
        
        # All clone attempts failed
        error_summary = "; ".join(all_errors)
        self.logger.error(f"All clone attempts failed: {error_summary}")
        
        if last_result:
            last_result.error_message = f"All clone attempts failed: {error_summary}"
            return last_result
        else:
            raise ExecutionError(f"Failed to clone repository after all attempts: {error_summary}")

    async def git_log(self, project_id: str, max_count: int = 10, oneline: bool = False) -> ExecutionResult:
        """Get git log for a project.
        
        Args:
            project_id: Project ID
            max_count: Maximum number of commits to show
            oneline: Whether to use oneline format
            
        Returns:
            ExecutionResult with git log output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["log", f"--max-count={max_count}"]
        if oneline:
            args.append("--oneline")
        
        return await self._run_git_command(args, project.path)

    async def git_branch(self, project_id: str, list_all: bool = False) -> ExecutionResult:
        """Get git branches for a project.
        
        Args:
            project_id: Project ID
            list_all: Whether to list all branches (including remote)
            
        Returns:
            ExecutionResult with git branch output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["branch"]
        if list_all:
            args.append("-a")
        
        return await self._run_git_command(args, project.path)

    async def git_diff(self, project_id: str, cached: bool = False) -> ExecutionResult:
        """Get git diff for a project.
        
        Args:
            project_id: Project ID
            cached: Whether to show staged changes (--cached)
            
        Returns:
            ExecutionResult with git diff output
        """
        project = await self.get_project(project_id)
        if not project:
            raise ExecutionError(f"Project not found: {project_id}")
        
        args = ["diff"]
        if cached:
            args.append("--cached")
        
        return await self._run_git_command(args, project.path)
    
    async def _init_git_repository(self, project_path: str) -> None:
        """Initialize a git repository and apply server-wide configuration.
        
        Args:
            project_path: Path to the project directory
            
        Raises:
            ExecutionError: If git init or configuration fails
        """
        try:
            # Run git init
            init_result = await self._run_git_command(["init"], project_path)
            if init_result.exit_code != 0:
                raise ExecutionError(f"Git init failed: {init_result.error_message or init_result.stderr}")
            
            self.logger.info(f"Initialized git repository in {project_path}")
            
            # Apply server-wide git configuration if available
            await self._setup_git_config(project_path)
            
        except Exception as e:
            self.logger.error(f"Failed to initialize git repository: {e}")
            raise ExecutionError(f"Failed to initialize git repository: {e}")
    
    async def _setup_git_config(self, project_path: str) -> None:
        """Set up git configuration in a repository using server-wide settings.
        
        Args:
            project_path: Path to the git repository
        """
        try:
            # Set git user configuration if available
            if self.config.git_username:
                config_result = await self._run_git_command(
                    ["config", "user.name", self.config.git_username],
                    project_path
                )
                if config_result.exit_code == 0:
                    self.logger.debug(f"Set git user.name to {self.config.git_username}")
                else:
                    self.logger.warning(f"Failed to set git user.name: {config_result.stderr}")
            
            if self.config.git_email:
                config_result = await self._run_git_command(
                    ["config", "user.email", self.config.git_email],
                    project_path
                )
                if config_result.exit_code == 0:
                    self.logger.debug(f"Set git user.email to {self.config.git_email}")
                else:
                    self.logger.warning(f"Failed to set git user.email: {config_result.stderr}")
            
            # Set default branch to main (modern convention)
            default_branch_result = await self._run_git_command(
                ["config", "init.defaultBranch", "main"],
                project_path
            )
            if default_branch_result.exit_code == 0:
                self.logger.debug("Set default branch to 'main'")
            
            self.logger.info(f"Applied git configuration to repository at {project_path}")
            
        except Exception as e:
            self.logger.warning(f"Could not apply git configuration: {e}")
            # Don't fail the whole operation if git config fails
    
    async def _cleanup_failed_clone(self, dest_dir: Path) -> None:
        """Clean up a failed clone directory.
        
        Args:
            dest_dir: Directory to clean up
        """
        try:
            if dest_dir.exists():
                import shutil
                shutil.rmtree(dest_dir)
                self.logger.debug(f"Cleaned up failed clone directory: {dest_dir}")
        except Exception as cleanup_e:
            self.logger.warning(f"Failed to clean up directory {dest_dir}: {cleanup_e}")