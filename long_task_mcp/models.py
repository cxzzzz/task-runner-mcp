# models.py - Data models

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Any
from enum import Enum
import re
import asyncio


class TaskStatus(Enum):
    """Task status"""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


@dataclass
class TaskTemplate:
    """Task template (definition in config)"""
    name: str
    description: str
    command: str
    timeout: int = 300
    cwd: Optional[str] = None
    success_message: Optional[str] = None
    is_dynamic: bool = False  # Whether dynamically registered

    def extract_params(self) -> list[str]:
        """Extract {{param}} placeholders from command"""
        return re.findall(r'\{\{(\w+)\}\}', self.command)

    def render_command(self, params: dict) -> str:
        """
        Render command by replacing parameter placeholders.

        Args:
            params: Parameter dictionary

        Returns:
            Rendered command string
        """
        result = self.command

        # Handle escape \{{ -> temporary placeholder
        ESCAPE_PLACEHOLDER = "\x00LBRACE\x00"
        result = result.replace("\\{{", ESCAPE_PLACEHOLDER)

        # Replace parameters
        for key, value in params.items():
            result = result.replace(f"{{{{{key}}}}}", str(value))

        # Restore escaped braces
        result = result.replace(ESCAPE_PLACEHOLDER, "{{")

        return result

    def render_success_message(self, params: dict) -> Optional[str]:
        """Render success message"""
        if not self.success_message:
            return None

        result = self.success_message
        for key, value in params.items():
            result = result.replace(f"{{{{{key}}}}}", str(value))

        return result

    def to_dict(self) -> dict:
        """Convert to dictionary (for serialization)"""
        return {
            "name": self.name,
            "description": self.description,
            "command": self.command,
            "timeout": self.timeout,
            "cwd": self.cwd,
            "success_message": self.success_message,
        }

    @classmethod
    def from_dict(cls, data: dict, name: str) -> "TaskTemplate":
        """Create instance from dictionary"""
        return cls(
            name=name,
            description=data.get("description", ""),
            command=data["command"],
            timeout=data.get("timeout", 300),
            cwd=data.get("cwd"),
            success_message=data.get("success_message"),
            is_dynamic=False,
        )


@dataclass
class TaskInstance:
    """Task instance (running instance)"""
    id: str
    template_name: str
    params: dict
    status: TaskStatus = TaskStatus.PENDING
    timeout: int = 300
    start_time: Optional[datetime] = None
    end_time: Optional[datetime] = None
    exit_code: Optional[int] = None
    log_file: str = ""
    stdout: str = ""
    stderr: str = ""
    process: Optional[asyncio.subprocess.Process] = None

    @property
    def duration_seconds(self) -> Optional[float]:
        """Calculate task duration"""
        if self.start_time:
            end = self.end_time or datetime.now()
            return (end - self.start_time).total_seconds()
        return None

    def to_summary(self) -> dict:
        """Convert to summary (for returning to AI)"""
        return {
            "id": self.id,
            "name": self.template_name,
            "status": self.status.value,
            "start_time": self.start_time.isoformat() if self.start_time else None,
            "end_time": self.end_time.isoformat() if self.end_time else None,
            "duration_seconds": self.duration_seconds,
            "exit_code": self.exit_code,
        }


@dataclass
class Settings:
    """Global settings"""
    # Server config
    transport: str = "stdio"
    host: str = "localhost"
    port: int = 3000

    # Limits
    concurrent_tasks: int = 5
    max_task_timeout: int = 86400  # 24 hours
    max_sleep_seconds: int = 3600  # 1 hour

    # Paths
    log_dir: str = "./logs"

    # Security
    allow_template_modification: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        """Create instance from dictionary"""
        server = data.get("server", {})
        limits = data.get("limits", {})
        paths = data.get("paths", {})
        security = data.get("security", {})

        return cls(
            transport=server.get("transport", "stdio"),
            host=server.get("host", "localhost"),
            port=server.get("port", 3000),
            concurrent_tasks=limits.get("concurrent_tasks", 5),
            max_task_timeout=limits.get("max_task_timeout", 86400),
            max_sleep_seconds=limits.get("max_sleep_seconds", 3600),
            log_dir=paths.get("log_dir", "./logs"),
            allow_template_modification=security.get("allow_template_modification", False),
        )

    def to_dict(self) -> dict:
        """Convert to dictionary"""
        return {
            "server": {
                "transport": self.transport,
                "host": self.host,
                "port": self.port,
            },
            "limits": {
                "concurrent_tasks": self.concurrent_tasks,
                "max_task_timeout": self.max_task_timeout,
                "max_sleep_seconds": self.max_sleep_seconds,
            },
            "paths": {
                "log_dir": self.log_dir,
            },
            "security": {
                "allow_template_modification": self.allow_template_modification,
            },
        }
