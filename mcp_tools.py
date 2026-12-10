"""
MCP (Model Context Protocol) Tools for Agent Integration.

Provides a mock MCP server with FileEditor tool for Obsidian note management.
Integrates with the autonomous agent event loop.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Callable
import re


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# =============================================================================
# Mock MCP Framework
# =============================================================================

class ToolResultStatus(Enum):
    SUCCESS = "success"
    ERROR = "error"


@dataclass
class ToolResult:
    """Result from an MCP tool execution."""
    status: ToolResultStatus
    data: Any = None
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "data": self.data,
            "error": self.error,
            "metadata": self.metadata
        }

    @property
    def ok(self) -> bool:
        return self.status == ToolResultStatus.SUCCESS


@dataclass
class ToolParameter:
    """Definition of a tool parameter."""
    name: str
    type: str
    description: str
    required: bool = True
    default: Any = None


@dataclass
class ToolDefinition:
    """MCP tool definition schema."""
    name: str
    description: str
    parameters: list[ToolParameter]

    def to_schema(self) -> dict:
        """Convert to JSON schema format."""
        properties = {}
        required = []
        
        for param in self.parameters:
            properties[param.name] = {
                "type": param.type,
                "description": param.description
            }
            if param.default is not None:
                properties[param.name]["default"] = param.default
            if param.required:
                required.append(param.name)

        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": {
                "type": "object",
                "properties": properties,
                "required": required
            }
        }


class MCPTool(ABC):
    """Abstract base class for MCP tools."""

    @property
    @abstractmethod
    def definition(self) -> ToolDefinition:
        """Return the tool definition."""
        pass

    @abstractmethod
    def execute(self, **kwargs) -> ToolResult:
        """Execute the tool with given parameters."""
        pass

    def validate_params(self, params: dict) -> tuple[bool, str | None]:
        """Validate parameters against definition."""
        for param in self.definition.parameters:
            if param.required and param.name not in params:
                return False, f"Missing required parameter: {param.name}"
        return True, None


class MCPServer:
    """
    Mock MCP Server for tool management.
    
    In production, this would be a proper MCP server implementation.
    For now, it provides a simple registry and execution interface.
    """

    def __init__(self, name: str = "MockMCPServer"):
        self.name = name
        self._tools: dict[str, MCPTool] = {}
        self._middleware: list[Callable] = []

    def register_tool(self, tool: MCPTool) -> None:
        """Register a tool with the server."""
        self._tools[tool.definition.name] = tool

    def add_middleware(self, fn: Callable[[str, dict, ToolResult], ToolResult]) -> None:
        """Add middleware to process tool results."""
        self._middleware.append(fn)

    def list_tools(self) -> list[dict]:
        """List all registered tools with their schemas."""
        return [tool.definition.to_schema() for tool in self._tools.values()]

    def call_tool(self, name: str, params: dict) -> ToolResult:
        """Call a tool by name with parameters."""
        if name not in self._tools:
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Unknown tool: {name}"
            )

        tool = self._tools[name]
        
        # Validate parameters
        valid, error = tool.validate_params(params)
        if not valid:
            return ToolResult(status=ToolResultStatus.ERROR, error=error)

        # Execute tool
        try:
            result = tool.execute(**params)
        except Exception as e:
            result = ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Tool execution failed: {str(e)}"
            )

        # Apply middleware
        for middleware in self._middleware:
            result = middleware(name, params, result)

        return result

    def get_tool(self, name: str) -> MCPTool | None:
        """Get a tool by name."""
        return self._tools.get(name)


# =============================================================================
# FileEditor Tool
# =============================================================================

class FileEditorOperation(Enum):
    READ = "read"
    APPEND = "append"
    CREATE = "create"


@dataclass
class NoteTemplate:
    """Template for creating new notes."""
    name: str
    frontmatter: dict[str, Any]
    content: str

    def render(self, **kwargs) -> str:
        """Render template with variables."""
        def substitute(obj, variables):
            """Recursively substitute variables in strings, lists, and dicts."""
            if isinstance(obj, str):
                for key, value in variables.items():
                    obj = obj.replace(f"{{{{{key}}}}}", str(value))
                return obj
            elif isinstance(obj, list):
                return [substitute(item, variables) for item in obj]
            elif isinstance(obj, dict):
                return {k: substitute(v, variables) for k, v in obj.items()}
            return obj

        # Build frontmatter with substitution
        fm = substitute(dict(self.frontmatter), kwargs)
        fm["created"] = utcnow().isoformat()
        fm["updated"] = utcnow().isoformat()
        
        # Substitute in content
        content = substitute(self.content, kwargs)

        import yaml
        yaml_str = yaml.dump(fm, default_flow_style=False, allow_unicode=True)
        
        return f"---\n{yaml_str}---\n\n{content}"


class FileEditor(MCPTool):
    """
    MCP Tool for editing Obsidian notes.
    
    Operations:
    - read: Read content of a note
    - append: Append content with timestamp
    - create: Create new note from template
    """

    # Built-in templates
    DEFAULT_TEMPLATES = {
        "memory": NoteTemplate(
            name="memory",
            frontmatter={
                "title": "{{title}}",
                "tags": ["memory", "{{category}}"],
                "memory_type": "{{category}}"
            },
            content="# {{title}}\n\n{{content}}\n"
        ),
        "task": NoteTemplate(
            name="task",
            frontmatter={
                "title": "{{title}}",
                "tags": ["task", "planned"],
                "status": "planned",
                "priority": 0
            },
            content="# {{title}}\n\n{{description}}\n\n## Goals\n\n{{goals}}\n\n## Progress\n\n"
        ),
        "log": NoteTemplate(
            name="log",
            frontmatter={
                "title": "Log - {{date}}",
                "tags": ["log", "daily"],
                "date": "{{date}}"
            },
            content="# Log: {{date}}\n\n---\n\n"
        ),
        "blank": NoteTemplate(
            name="blank",
            frontmatter={
                "title": "{{title}}",
                "tags": []
            },
            content="# {{title}}\n\n{{content}}\n"
        )
    }

    def __init__(self, vault_path: str | Path):
        self.vault_path = Path(vault_path).resolve()
        self.vault_path.mkdir(parents=True, exist_ok=True)
        self._templates = dict(self.DEFAULT_TEMPLATES)

    @property
    def definition(self) -> ToolDefinition:
        return ToolDefinition(
            name="FileEditor",
            description="Read, append, or create Obsidian markdown notes with YAML frontmatter",
            parameters=[
                ToolParameter(
                    name="operation",
                    type="string",
                    description="Operation to perform: 'read', 'append', or 'create'",
                    required=True
                ),
                ToolParameter(
                    name="path",
                    type="string",
                    description="Relative path to the note within the vault",
                    required=True
                ),
                ToolParameter(
                    name="content",
                    type="string",
                    description="Content to append or use in creation (required for append/create)",
                    required=False,
                    default=""
                ),
                ToolParameter(
                    name="template",
                    type="string",
                    description="Template name for create operation: 'memory', 'task', 'log', 'blank'",
                    required=False,
                    default="blank"
                ),
                ToolParameter(
                    name="variables",
                    type="object",
                    description="Variables to substitute in template",
                    required=False,
                    default={}
                )
            ]
        )

    def register_template(self, template: NoteTemplate) -> None:
        """Register a custom template."""
        self._templates[template.name] = template

    def execute(
        self,
        operation: str,
        path: str,
        content: str = "",
        template: str = "blank",
        variables: dict | None = None
    ) -> ToolResult:
        """Execute a file operation."""
        try:
            op = FileEditorOperation(operation.lower())
        except ValueError:
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Invalid operation: {operation}. Must be 'read', 'append', or 'create'"
            )

        # Keep every operation inside the vault: reject absolute paths and
        # traversal (../, ..\, drive letters) after resolving symlinks.
        vault_root = self.vault_path
        full_path = (vault_root / path).resolve()
        if Path(path).is_absolute() or not full_path.is_relative_to(vault_root):
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Path escapes the vault: {path}"
            )
        variables = variables or {}

        if op == FileEditorOperation.READ:
            return self._read(full_path)
        elif op == FileEditorOperation.APPEND:
            return self._append(full_path, content)
        elif op == FileEditorOperation.CREATE:
            return self._create(full_path, content, template, variables)

    def _read(self, path: Path) -> ToolResult:
        """Read a note's content."""
        if not path.exists():
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"File not found: {path}"
            )

        try:
            content = path.read_text(encoding="utf-8")
            
            # Parse frontmatter
            frontmatter = {}
            body = content
            match = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)$', content, re.DOTALL)
            if match:
                import yaml
                frontmatter = yaml.safe_load(match.group(1)) or {}
                body = match.group(2)

            return ToolResult(
                status=ToolResultStatus.SUCCESS,
                data={
                    "path": str(path.relative_to(self.vault_path)),
                    "frontmatter": frontmatter,
                    "content": body,
                    "raw": content
                },
                metadata={"operation": "read", "size": len(content)}
            )
        except Exception as e:
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Failed to read file: {str(e)}"
            )

    def _append(self, path: Path, content: str) -> ToolResult:
        """Append content to a note with timestamp."""
        if not path.exists():
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"File not found: {path}. Use 'create' operation first."
            )

        try:
            timestamp = utcnow().strftime("%Y-%m-%d %H:%M:%S")
            timestamped_content = f"\n\n---\n**[{timestamp}]**\n\n{content}"

            # Read existing content
            existing = path.read_text(encoding="utf-8")
            
            # Update the 'updated' field in frontmatter
            updated_content = self._update_frontmatter_timestamp(existing)
            
            # Append new content
            updated_content += timestamped_content
            
            path.write_text(updated_content, encoding="utf-8")

            return ToolResult(
                status=ToolResultStatus.SUCCESS,
                data={
                    "path": str(path.relative_to(self.vault_path)),
                    "appended_at": timestamp,
                    "content_length": len(content)
                },
                metadata={"operation": "append"}
            )
        except Exception as e:
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Failed to append to file: {str(e)}"
            )

    def _create(self, path: Path, content: str, template_name: str, variables: dict) -> ToolResult:
        """Create a new note from template."""
        if path.exists():
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"File already exists: {path}. Use 'append' to modify."
            )

        template = self._templates.get(template_name)
        if not template:
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Unknown template: {template_name}. Available: {list(self._templates.keys())}"
            )

        try:
            # Ensure parent directory exists
            path.parent.mkdir(parents=True, exist_ok=True)

            # Add content to variables if not already there
            if "content" not in variables:
                variables["content"] = content
            if "title" not in variables:
                variables["title"] = path.stem
            if "date" not in variables:
                variables["date"] = utcnow().strftime("%Y-%m-%d")

            # Render template
            rendered = template.render(**variables)
            
            path.write_text(rendered, encoding="utf-8")

            return ToolResult(
                status=ToolResultStatus.SUCCESS,
                data={
                    "path": str(path.relative_to(self.vault_path)),
                    "template": template_name,
                    "created_at": utcnow().isoformat()
                },
                metadata={"operation": "create"}
            )
        except Exception as e:
            return ToolResult(
                status=ToolResultStatus.ERROR,
                error=f"Failed to create file: {str(e)}"
            )

    def _update_frontmatter_timestamp(self, content: str) -> str:
        """Update the 'updated' timestamp in frontmatter."""
        import yaml
        
        match = re.match(r'^---\s*\n(.*?)\n---\s*\n(.*)$', content, re.DOTALL)
        if not match:
            return content

        try:
            frontmatter = yaml.safe_load(match.group(1)) or {}
            frontmatter["updated"] = utcnow().isoformat()
            body = match.group(2)
            
            yaml_str = yaml.dump(frontmatter, default_flow_style=False, allow_unicode=True)
            return f"---\n{yaml_str}---\n{body}"
        except Exception:
            return content


# =============================================================================
# Agent Integration
# =============================================================================

# Import from autonomous_agent module
from autonomous_agent import Event, EventProcessor, StateManager, AutonomousAgent


class MemoryUpdateProcessor(EventProcessor):
    """
    Event processor that handles 'memory_update' events using FileEditor.
    
    Expected event data format:
    {
        "action": "read" | "append" | "create",
        "path": "memory/long_term/facts/example.md",
        "content": "Content to write",
        "template": "memory",  # optional, for create
        "variables": {"title": "Example", "category": "fact"}  # optional
    }
    """

    def __init__(self, file_editor: FileEditor):
        self.file_editor = file_editor

    def can_process(self, event: Event) -> bool:
        return event.type.lower() in ("memory_update", "memoryupdate", "memory-update")

    def process(self, event: Event, state: StateManager) -> dict[str, Any]:
        data = event.data
        
        # Extract operation parameters
        action = data.get("action", "append")
        path = data.get("path")
        content = data.get("content", "")
        template = data.get("template", "memory")
        variables = data.get("variables", {})

        if not path:
            return {
                "action": "memory_update_failed",
                "error": "Missing 'path' in event data"
            }

        # Execute FileEditor operation
        result = self.file_editor.execute(
            operation=action,
            path=path,
            content=content,
            template=template,
            variables=variables
        )

        # Store result in agent state
        state.remember(
            f"file_op_{event.id}",
            {
                "event_id": event.id,
                "operation": action,
                "path": path,
                "success": result.ok,
                "result": result.to_dict()
            },
            category="file_operations"
        )

        if result.ok:
            return {
                "action": "memory_updated",
                "operation": action,
                "path": path,
                "details": result.data
            }
        else:
            return {
                "action": "memory_update_failed",
                "operation": action,
                "path": path,
                "error": result.error
            }


def create_agent_with_file_editor(
    agent_name: str = "MemoryAgent",
    vault_path: str = "agent_vault",
    db_path: str = "agent_state.db",
    poll_interval: float = 5.0
) -> tuple[AutonomousAgent, MCPServer, FileEditor]:
    """
    Create an autonomous agent with FileEditor MCP tool integration.
    
    Returns:
        Tuple of (agent, mcp_server, file_editor)
    """
    # Create MCP server and FileEditor tool
    mcp_server = MCPServer(name=f"{agent_name}MCPServer")
    file_editor = FileEditor(vault_path)
    mcp_server.register_tool(file_editor)

    # Add logging middleware
    def log_middleware(tool_name: str, params: dict, result: ToolResult) -> ToolResult:
        result.metadata["tool"] = tool_name
        result.metadata["timestamp"] = utcnow().isoformat()
        return result
    
    mcp_server.add_middleware(log_middleware)

    # Create agent
    agent = AutonomousAgent(
        name=agent_name,
        db_path=db_path,
        log_dir=f"{vault_path}/logs",
        poll_interval=poll_interval
    )

    # Register memory update processor
    memory_processor = MemoryUpdateProcessor(file_editor)
    agent.register_processor(memory_processor, priority=0)

    return agent, mcp_server, file_editor


# =============================================================================
# Demo
# =============================================================================

if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import uuid
    import time

    print("=" * 60)
    print("MCP FileEditor Integration Demo")
    print("=" * 60)

    # Create integrated agent
    agent, mcp_server, file_editor = create_agent_with_file_editor(
        agent_name="DemoAgent",
        vault_path="demo_vault",
        db_path="demo_mcp_agent.db",
        poll_interval=2.0
    )

    print(f"\n✓ Agent created: {agent.name}")
    print(f"✓ MCP Server: {mcp_server.name}")
    print(f"✓ Tools available: {[t['name'] for t in mcp_server.list_tools()]}")

    # Show FileEditor schema
    print("\n--- FileEditor Tool Schema ---")
    schema = mcp_server.list_tools()[0]
    print(f"Name: {schema['name']}")
    print(f"Description: {schema['description']}")
    print("Parameters:")
    for name, prop in schema['inputSchema']['properties'].items():
        req = "required" if name in schema['inputSchema']['required'] else "optional"
        print(f"  • {name} ({prop['type']}, {req}): {prop['description']}")

    # Test direct FileEditor operations
    print("\n--- Direct FileEditor Tests ---")

    # Create a note
    result = file_editor.execute(
        operation="create",
        path="memory/facts/python_tips.md",
        template="memory",
        variables={
            "title": "Python Tips",
            "category": "fact",
            "content": "Use list comprehensions for cleaner code."
        }
    )
    print(f"Create: {result.status.value} - {result.data}")

    # Read the note
    result = file_editor.execute(operation="read", path="memory/facts/python_tips.md")
    print(f"Read: {result.status.value} - title: {result.data['frontmatter'].get('title')}")

    # Append to the note
    result = file_editor.execute(
        operation="append",
        path="memory/facts/python_tips.md",
        content="Also use f-strings for formatting."
    )
    print(f"Append: {result.status.value} - appended at: {result.data['appended_at']}")

    # Test via MCP server
    print("\n--- MCP Server Call Test ---")
    result = mcp_server.call_tool("FileEditor", {
        "operation": "read",
        "path": "memory/facts/python_tips.md"
    })
    print(f"MCP call result: {result.status.value}")

    # Test agent integration with memory_update events
    print("\n--- Agent Event Processing Test ---")

    # Queue memory update events
    agent.enqueue_event(Event(
        id=f"evt-{uuid.uuid4().hex[:8]}",
        source="test",
        type="memory_update",
        data={
            "action": "create",
            "path": "memory/facts/agent_learning.md",
            "template": "memory",
            "variables": {
                "title": "Agent Learning",
                "category": "fact",
                "content": "The agent can now update Obsidian notes via MCP tools."
            }
        }
    ))

    agent.enqueue_event(Event(
        id=f"evt-{uuid.uuid4().hex[:8]}",
        source="test",
        type="memory_update",
        data={
            "action": "append",
            "path": "memory/facts/agent_learning.md",
            "content": "Memory updates are processed through the event loop."
        }
    ))

    # Also add a regular event to show both processors work
    agent.enqueue_event(Event(
        id=f"evt-{uuid.uuid4().hex[:8]}",
        source="test",
        type="HEARTBEAT",
        data={"status": "alive"}
    ))

    print("Queued 3 events (2 memory_update, 1 heartbeat)")

    # Run agent briefly
    thread = agent.run_async()
    time.sleep(5)  # Let it process events

    # Show results
    print("\n--- Results ---")
    
    # Read the created note
    result = file_editor.execute(operation="read", path="memory/facts/agent_learning.md")
    if result.ok:
        print("\nCreated note content:")
        print("-" * 40)
        print(result.data['raw'])
        print("-" * 40)

    # Show agent stats
    print(f"\nAgent stats: {agent.get_stats()}")

    # Cleanup
    agent.shutdown()

    # Show vault structure
    print("\n--- Vault Structure ---")
    from pathlib import Path
    for f in sorted(Path("demo_vault").rglob("*.md")):
        print(f"  📄 {f.relative_to('demo_vault')}")

    # Cleanup demo files
    import shutil
    shutil.rmtree("demo_vault", ignore_errors=True)
    Path("demo_mcp_agent.db").unlink(missing_ok=True)

    print("\n" + "=" * 60)
    print("Demo complete!")
    print("=" * 60)
