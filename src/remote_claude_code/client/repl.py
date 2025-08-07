"""Interactive REPL (Read-Eval-Print-Loop) for continuous conversation with Claude."""

import asyncio
import json
import shlex
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from prompt_toolkit import PromptSession
from prompt_toolkit.completion import Completer, Completion, WordCompleter
from prompt_toolkit.document import Document
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.keys import Keys
from prompt_toolkit.shortcuts import confirm
from rich.console import Console
from rich.live import Live
from rich.markup import escape
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.syntax import Syntax
from rich.text import Text

from ..common.exceptions import RemoteClaudeError
from ..config.client import ClientConfig
from .core import RemoteClient


class CommandCompleter(Completer):
    """Custom completer that only shows command completions when line starts with '/'."""
    
    def __init__(self, commands: List[str]):
        self.commands = commands
    
    def get_completions(self, document: Document, complete_event) -> List[Completion]:
        """Get completions only when the line starts with '/'."""
        # Get the current line text
        line_text = document.current_line
        
        # Only provide completions if the line starts with '/'
        if not line_text.lstrip().startswith('/'):
            return []
        
        # Get the word being typed (from start of line to cursor)
        current_word = document.get_word_before_cursor()
        
        # If we're typing a command, find matching commands
        for command in self.commands:
            if command.startswith(line_text.strip()):
                # Calculate how much to complete
                completion_text = command[len(line_text.strip()):]
                yield Completion(completion_text, start_position=0)


class ConversationHistory:
    """Manages conversation history for context continuity."""

    def __init__(self, max_history: int = 50):
        self.max_history = max_history
        self.messages: List[Dict[str, Any]] = []
        self.session_id: Optional[str] = None

    def add_message(self, role: str, content: str, timestamp: Optional[datetime] = None) -> None:
        """Add a message to the conversation history."""
        if timestamp is None:
            timestamp = datetime.utcnow()

        message = {
            "role": role,
            "content": content,
            "timestamp": timestamp.isoformat(),
        }
        
        self.messages.append(message)
        
        # Trim history if it exceeds max_history
        if len(self.messages) > self.max_history:
            self.messages = self.messages[-self.max_history:]

    def get_context(self) -> List[Dict[str, Any]]:
        """Get conversation context for sending to server."""
        return self.messages.copy()

    def clear(self) -> None:
        """Clear conversation history."""
        self.messages.clear()

    def save_to_file(self, file_path: Path) -> None:
        """Save conversation history to file."""
        with open(file_path, 'w') as f:
            json.dump({
                "session_id": self.session_id,
                "messages": self.messages,
                "saved_at": datetime.utcnow().isoformat()
            }, f, indent=2)

    def load_from_file(self, file_path: Path) -> None:
        """Load conversation history from file."""
        if not file_path.exists():
            raise FileNotFoundError(f"History file not found: {file_path}")
        
        with open(file_path, 'r') as f:
            data = json.load(f)
        
        self.session_id = data.get("session_id")
        self.messages = data.get("messages", [])


class REPLCommands:
    """Handles special REPL commands."""

    def __init__(self, repl: "RemoteClaudeREPL"):
        self.repl = repl

    async def exit(self, args: List[str]) -> bool:
        """Exit the REPL."""
        if self.repl.history.messages:
            should_save = self._confirm_sync("Save conversation history before exiting?")
            if should_save:
                await self.save(["conversation_history.json"])
        
        self.repl.console.print("\n[dim]Goodbye![/dim]")
        return True

    async def clear(self, args: List[str]) -> bool:
        """Clear conversation context."""
        self.repl.history.clear()
        self.repl.console.print("[green]Conversation context cleared.[/green]")
        return False

    async def help(self, args: List[str]) -> bool:
        """Show available commands."""
        help_text = """
[bold blue]Remote Claude REPL Commands:[/bold blue]

[bold]Special Commands:[/bold]
  /exit, /quit       - Exit the REPL
  /clear             - Clear conversation context
  /help              - Show this help message
  /project           - Show current project
  /switch <project>  - Switch to project by ID (REPL only)
  /detach            - Detach from current project session
  /save <filename>   - Save conversation to file
  /load <filename>   - Load conversation from file

[bold]Keyboard Shortcuts:[/bold]
  Ctrl+D             - Quick detach from project session

[bold]Usage:[/bold]
  - Type questions or commands naturally
  - Use arrow keys to navigate command history
  - Multiline input is supported (Claude will detect incomplete statements)
  - Conversation context is maintained across commands

[bold]Notes:[/bold]
  - /switch command is only available in REPL mode
  - For one-shot execution, use: remote-claude-code execute --project <id>
  - Ctrl+D provides quick detach when Claude's output interferes with typing

[bold]Examples:[/bold]
  explain the main.py file
  what are the main functions?
  /detach
  /save my_session.json
  /switch abc123def
"""
        self.repl.console.print(help_text)
        return False

    async def project(self, args: List[str]) -> bool:
        """Show current project information."""
        if not self.repl.current_project:
            self.repl.console.print("[yellow]No current project set.[/yellow]")
            return False

        try:
            project_info = await self.repl._get_current_project()
            self.repl.console.print(f"[bold]Current Project:[/bold] {project_info.get('name', 'Unknown')}")
            self.repl.console.print(f"[dim]Path:[/dim] {project_info.get('path', 'Unknown')}")
            self.repl.console.print(f"[dim]ID:[/dim] {project_info.get('project_id', self.repl.current_project)}")
        except Exception as e:
            # Fall back to showing basic info if API call fails
            self.repl.console.print(f"[bold]Current Project ID:[/bold] {self.repl.current_project}")
            if self.repl.current_project_name:
                self.repl.console.print(f"[dim]Name:[/dim] {self.repl.current_project_name}")
            self.repl.console.print(f"[dim yellow]Note: Could not retrieve full project info ({e})[/dim yellow]")

        return False

    async def switch(self, args: List[str]) -> bool:
        """Switch to a different project."""
        if not args:
            self.repl.console.print("[red]Usage: /switch <project_id_or_name>[/red]")
            return False

        project_identifier = args[0]
        try:
            await self.repl._switch_project(project_identifier)
            # Update both ID and name after successful switch
            try:
                project_info = await self.repl._get_current_project()
                self.repl.current_project = project_info.get('project_id', project_identifier)
                self.repl.current_project_name = project_info.get('name', 'Unknown')
                self.repl.console.print(f"[green]Switched to project: {self.repl.current_project_name}[/green]")
            except:
                # Fall back to using identifier if we can't get project info
                self.repl.current_project = project_identifier
                self.repl.current_project_name = project_identifier
                self.repl.console.print(f"[green]Switched to project: {project_identifier}[/green]")
        except Exception as e:
            self.repl.console.print(f"[red]Error switching project: {e}[/red]")

        return False

    async def save(self, args: List[str]) -> bool:
        """Save conversation history to file."""
        if not args:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"claude_conversation_{timestamp}.json"
        else:
            filename = args[0]

        try:
            file_path = Path(filename)
            self.repl.history.save_to_file(file_path)
            self.repl.console.print(f"[green]Conversation saved to: {file_path.absolute()}[/green]")
        except Exception as e:
            self.repl.console.print(f"[red]Error saving conversation: {e}[/red]")

        return False

    async def load(self, args: List[str]) -> bool:
        """Load conversation history from file."""
        if not args:
            self.repl.console.print("[red]Usage: /load <filename>[/red]")
            return False

        filename = args[0]
        try:
            file_path = Path(filename)
            self.repl.history.load_from_file(file_path)
            message_count = len(self.repl.history.messages)
            self.repl.console.print(f"[green]Loaded {message_count} messages from: {file_path.absolute()}[/green]")
        except FileNotFoundError:
            self.repl.console.print(f"[red]File not found: {filename}[/red]")
        except Exception as e:
            self.repl.console.print(f"[red]Error loading conversation: {e}[/red]")

        return False

    async def detach(self, args: List[str]) -> bool:
        """Detach from current project session."""
        if not self.repl.current_project:
            self.repl.console.print("[yellow]No current project to detach from.[/yellow]")
            return False

        try:
            # Call server endpoint to detach from project session
            await self.repl.client.transport.make_request(
                method="POST",
                endpoint=f"/api/v1/projects/{self.repl.current_project}/detach",
                data={}
            )
            
            project_name = self.repl.current_project_name or self.repl.current_project
            self.repl.console.print(f"\n[green]Detached from {project_name} session.[/green]")
            self.repl.console.print(f"[dim]Session will continue running on server.[/dim]")
            self.repl.console.print(f"[dim]Resume anytime with: remote-claude-code client execute {project_name}[/dim]\n")
            
            # Exit the REPL after detaching
            return True
            
        except Exception as e:
            self.repl.console.print(f"[red]Error detaching from session: {e}[/red]")
            return False

    def _confirm_sync(self, message: str) -> bool:
        """Synchronous confirmation dialog."""
        return confirm(message)
    
    async def _confirm_async(self, message: str) -> bool:
        """Async wrapper for confirmation dialog."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self._confirm_sync, message)


class RemoteClaudeREPL:
    """Interactive REPL for continuous conversation with Claude."""

    def __init__(self, config: ClientConfig, project_id: Optional[str] = None):
        self.config = config
        self.console = Console()
        self.client = RemoteClient(config=config)
        self.history = ConversationHistory()
        self.commands = REPLCommands(self)
        self.current_project = project_id  # Always store the actual project ID
        self.current_project_name: Optional[str] = None  # Store name for display
        self.session_id: Optional[str] = None
        
        # Setup command completion - only triggers when line starts with '/'
        commands = ['/exit', '/quit', '/clear', '/help', '/project', '/switch', '/save', '/load', '/detach']
        self.command_completer = CommandCompleter(commands)
        
        # Setup key bindings for shortcuts
        self.key_bindings = self._create_key_bindings()
        
        # Setup prompt session with history
        self.prompt_session = PromptSession(
            completer=self.command_completer,
            history=InMemoryHistory(),
            multiline=False,
            wrap_lines=True,
            key_bindings=self.key_bindings,
        )

    def _create_key_bindings(self) -> KeyBindings:
        """Create custom key bindings for REPL shortcuts."""
        bindings = KeyBindings()
        
        @bindings.add(Keys.ControlD)
        def _(event):
            """Handle Ctrl+D - detach from project session."""
            if self.current_project:
                # Show detach message and trigger detach
                self.console.print("\n[green]Detaching from project session...[/green]")
                
                # Set buffer to detach command - this will be processed by main loop
                event.app.current_buffer.text = '/detach'
                event.app.current_buffer.accept()
            else:
                # No project to detach from, just exit
                event.app.exit()
        
        return bindings

    async def start(self) -> None:
        """Start the REPL session."""
        self.console.print("[bold blue]Remote Claude REPL[/bold blue]")
        self.console.print("Type [bold]/help[/bold] for available commands, [bold]/exit[/bold] to quit, or [bold]Ctrl+D[/bold] to detach\n")
        
        try:
            # Connect to server and create session
            await self.client.connect()
            await self._create_session()
            
            # Show current project if set and check for session resume
            if self.current_project:
                try:
                    project_info = await self._get_current_project()
                    self.current_project_name = project_info.get('name', 'Unknown')
                    
                    # Check if we're resuming a session by looking at session info
                    await self._check_and_show_session_resume_status()
                    
                except:
                    pass
            
            # Start the REPL loop
            await self._repl_loop()
            
        except KeyboardInterrupt:
            self.console.print("\n[yellow]Session interrupted.[/yellow]")
        except Exception as e:
            self.console.print(f"\n[red]Error starting REPL: {e}[/red]")
        finally:
            await self._cleanup()

    async def _repl_loop(self) -> None:
        """Main REPL loop."""
        while True:
            try:
                # Create the prompt text
                project_part = f"project: {self._get_project_name()}" if self.current_project else "no project"
                prompt_text = f"remote-claude-code ({project_part}) > "
                
                # Get user input
                user_input = await self._get_user_input(prompt_text)
                
                if not user_input or not user_input.strip():
                    continue
                
                # Handle special commands
                if user_input.strip().startswith('/'):
                    should_exit = await self._handle_command(user_input.strip())
                    if should_exit:
                        break
                else:
                    # Handle regular Claude conversation
                    await self._handle_conversation(user_input.strip())
                    
            except KeyboardInterrupt:
                self.console.print("\n[dim]Use /exit to quit or Ctrl+D to detach[/dim]")
                continue
            except EOFError:
                break

    async def _get_user_input(self, prompt_text: str) -> str:
        """Get user input with async support."""
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.prompt_session.prompt, prompt_text)

    async def _handle_command(self, command_line: str) -> bool:
        """Handle special REPL commands."""
        parts = shlex.split(command_line[1:])  # Remove leading '/'
        if not parts:
            return False
        
        command_name = parts[0]
        args = parts[1:]
        
        # Map command aliases
        if command_name == 'quit':
            command_name = 'exit'
        
        # Execute command
        if hasattr(self.commands, command_name):
            command_func = getattr(self.commands, command_name)
            return await command_func(args)
        else:
            self.console.print(f"[red]Unknown command: /{command_name}[/red]")
            self.console.print("Type [bold]/help[/bold] for available commands.")
            return False

    async def _handle_conversation(self, user_input: str) -> None:
        """Handle regular conversation with Claude."""
        # Add user message to history
        self.history.add_message("user", user_input)
        
        try:
            # Prepare request with conversation context
            request_data = {
                "command": "claude",
                "args": ["-p", user_input],
                "timeout": 300,
                "conversation_context": self.history.get_context(),
            }
            
            if self.current_project:
                request_data["project_id"] = self.current_project
            
            if self.session_id:
                request_data["session_id"] = self.session_id
            
            # Show progress while executing
            with Progress(
                SpinnerColumn(),
                TextColumn("[progress.description]{task.description}"),
                console=self.console,
                transient=True,
            ) as progress:
                
                task = progress.add_task("Thinking...", total=None)
                start_time = time.time()
                
                # Make the request
                response = await self.client.transport.make_request(
                    method="POST",
                    endpoint="/api/v1/execute",
                    data=request_data
                )
                
                execution_time = time.time() - start_time
                progress.update(task, description="Processing response...")
                
                # Show session resume info if available
                if response.get("session_resumed"):
                    await self._display_session_resume_info(response.get("session_stats", {}))
                
                # Display response
                if "result" in response:
                    result = response["result"]
                    await self._display_claude_response(result, execution_time)
                elif "stdout" in response:
                    await self._display_claude_response(response, execution_time)
                else:
                    self.console.print("[yellow]Unexpected response format[/yellow]")
                    self.console.print(json.dumps(response, indent=2))
        
        except Exception as e:
            self.console.print(f"[red]Error: {e}[/red]")

    async def _display_session_resume_info(self, session_stats: Dict[str, Any]) -> None:
        """Display session resume information."""
        attachments_count = session_stats.get("attachments_count", 1)
        conversation_messages = session_stats.get("conversation_messages", 0)
        last_activity = session_stats.get("last_activity")
        
        if attachments_count > 1:
            self.console.print(f"[green]Resumed session (attachment #{attachments_count})[/green]")
            if conversation_messages > 0:
                self.console.print(f"[dim]{conversation_messages} messages in conversation history[/dim]")
            if last_activity:
                try:
                    from datetime import datetime
                    activity_time = datetime.fromisoformat(last_activity.replace('Z', '+00:00'))
                    self.console.print(f"[dim]Last activity: {activity_time.strftime('%Y-%m-%d %H:%M:%S UTC')}[/dim]")
                except:
                    pass
            self.console.print()

    async def _display_claude_response(self, result: Dict[str, Any], execution_time: float) -> None:
        """Display Claude's response with progressive streaming effect."""
        stdout = result.get("stdout", "")
        stderr = result.get("stderr", "")
        exit_code = result.get("exit_code", 0)
        
        if stdout:
            # Add Claude's response to history
            self.history.add_message("assistant", stdout)
            
            self.console.print()  # Add spacing
            
            # Split into lines for progressive display
            lines = stdout.split('\n')
            
            # Display lines progressively
            for i, line in enumerate(lines):
                if line.strip():  # Skip empty lines for cleaner display
                    # Add slight delay for streaming effect
                    if i > 0 and i % 3 == 0:
                        await asyncio.sleep(0.05)
                    
                    # Try to detect and syntax highlight code
                    if self._should_highlight_as_code(line):
                        try:
                            # Detect language from common patterns
                            language = self._detect_language(line)
                            syntax = Syntax(line, language, theme="monokai", line_numbers=False)
                            self.console.print(syntax)
                        except:
                            self.console.print(line)
                    else:
                        # Escape markup characters for rich
                        escaped_line = escape(line)
                        self.console.print(escaped_line)
                elif i < len(lines) - 1:  # Print empty lines except the last one
                    self.console.print()
        
        if stderr:
            self.console.print("\n[bold red]Errors:[/bold red]")
            self.console.print(f"[red]{stderr}[/red]")
        
        # Display execution info
        self.console.print()
        status_color = "green" if exit_code == 0 else "red"
        self.console.print(f"[dim]Completed in {execution_time:.2f}s[/dim]")

    def _should_highlight_as_code(self, line: str) -> bool:
        """Determine if a line should be syntax highlighted as code."""
        code_indicators = [
            'def ', 'class ', 'import ', 'from ', 'if __name__',
            'async def', 'await ', 'return ', 'yield ',
            '{', '}', '()', '[]', '=>', '->', 
            '```', 'function', 'const ', 'let ', 'var ',
            'public ', 'private ', 'protected ',
        ]
        
        line_lower = line.strip().lower()
        return any(indicator in line_lower for indicator in code_indicators)

    def _detect_language(self, line: str) -> str:
        """Detect programming language from line content."""
        line_lower = line.strip().lower()
        
        # Python indicators
        if any(keyword in line_lower for keyword in ['def ', 'import ', 'from ', 'async def', 'await ', 'yield ']):
            return "python"
        
        # JavaScript indicators  
        if any(keyword in line_lower for keyword in ['function', 'const ', 'let ', 'var ', '=>', 'console.']):
            return "javascript"
        
        # Default to python for most code
        return "python"

    async def _create_session(self) -> None:
        """Create a session on the server."""
        try:
            session_data = {
                "client_id": "repl_client",
                "working_directory": None,
                "metadata": {
                    "repl_session": True,
                    "started_at": datetime.utcnow().isoformat()
                }
            }
            
            if self.current_project:
                session_data["project_id"] = self.current_project
            
            response = await self.client.transport.make_request(
                method="POST",
                endpoint="/api/v1/sessions",
                data=session_data
            )
            
            self.session_id = response["session_id"]
            self.history.session_id = self.session_id
            
        except Exception as e:
            # Session creation is optional - continue without it
            self.console.print(f"[dim]Warning: Could not create session: {e}[/dim]")

    async def _get_current_project(self) -> Dict[str, Any]:
        """Get current project information."""
        response = await self.client.transport.make_request(
            method="GET",
            endpoint="/api/v1/projects/current"
        )
        return response

    async def _switch_project(self, project_identifier: str) -> None:
        """Switch to a different project by ID or name."""
        request_data = {}
        if self.session_id:
            request_data["session_id"] = self.session_id
        
        # The server's switch endpoint now handles both IDs and names
        await self.client.transport.make_request(
            method="POST",
            endpoint=f"/api/v1/projects/{project_identifier}/switch",
            data=request_data
        )

    def _get_project_name(self) -> str:
        """Get display name for current project."""
        if not self.current_project:
            return "none"
        
        # Use the stored project name if available, otherwise truncate ID
        if self.current_project_name:
            return self.current_project_name[:12] + "..." if len(self.current_project_name) > 12 else self.current_project_name
        
        return self.current_project[:8] + "..." if len(self.current_project) > 8 else self.current_project

    async def _check_and_show_session_resume_status(self) -> None:
        """Check if we're resuming a project session and show status."""
        if not self.current_project:
            return
            
        try:
            # Get project session information from server
            response = await self.client.transport.make_request(
                method="GET",
                endpoint=f"/api/v1/projects/{self.current_project}/session"
            )
            
            session_info = response.get("session")
            if session_info:
                attachments_count = session_info.get("attachments_count", 1)
                conversation_count = session_info.get("conversation_messages", 0)
                last_activity = session_info.get("last_activity")
                
                if attachments_count > 1:
                    self.console.print(f"[green]Resuming session for {self.current_project_name}...[/green]")
                    self.console.print(f"[dim]Attachment #{attachments_count} • {conversation_count} messages in history[/dim]")
                    if last_activity:
                        try:
                            from datetime import datetime
                            activity_time = datetime.fromisoformat(last_activity.replace('Z', '+00:00'))
                            self.console.print(f"[dim]Last activity: {activity_time.strftime('%Y-%m-%d %H:%M:%S UTC')}[/dim]")
                        except:
                            self.console.print(f"[dim]Last activity: {last_activity}[/dim]")
                    self.console.print()
                elif conversation_count > 0:
                    self.console.print(f"[green]Continuing session for {self.current_project_name}[/green]")
                    self.console.print(f"[dim]{conversation_count} messages in history • Session active[/dim]\n")
                else:
                    self.console.print(f"[green]Starting new session for {self.current_project_name}[/green]")
                    self.console.print(f"[dim]Fresh session with full project context[/dim]\n")
            else:
                self.console.print(f"[green]Starting new session for {self.current_project_name}[/green]")
                self.console.print(f"[dim]Fresh session with full project context[/dim]\n")
                
        except Exception:
            # If session info fails, just show basic project info
            self.console.print(f"[green]Current project: {self.current_project_name}[/green]")
            self.console.print(f"[dim]Session management ready[/dim]\n")

    async def _cleanup(self) -> None:
        """Clean up resources."""
        try:
            if self.session_id:
                await self.client.transport.make_request(
                    method="DELETE",
                    endpoint=f"/api/v1/sessions/{self.session_id}"
                )
        except:
            pass  # Ignore cleanup errors
        
        try:
            if self.client.connected:
                await self.client.disconnect()
        except:
            pass  # Ignore disconnect errors


async def start_repl(config: ClientConfig, project_id: Optional[str] = None) -> None:
    """Start the interactive REPL."""
    repl = RemoteClaudeREPL(config, project_id)
    await repl.start()