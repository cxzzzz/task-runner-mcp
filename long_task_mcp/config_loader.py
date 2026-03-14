# config_loader.py - Configuration loader

import json
import os
from pathlib import Path
from typing import Optional

from .models import Settings, TaskTemplate


# Fixed Linux paths
CONFIG_DIR = Path.home() / ".config" / "long-task-mcp"
DATA_DIR = Path.home() / ".local" / "share" / "long-task-mcp"
LOG_DIR = DATA_DIR / "logs"


def get_default_settings_path() -> Path:
    """Get default settings.json path"""
    return CONFIG_DIR / "settings.json"


def get_default_tasks_path() -> Path:
    """Get default tasks.json path"""
    return CONFIG_DIR / "tasks.json"


def ensure_config_exists() -> None:
    """Create default config files if they don't exist"""
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    settings_file = get_default_settings_path()
    if not settings_file.exists():
        default_settings = {
            "server": {
                "transport": "stdio",
                "host": "localhost",
                "port": 3000,
            },
            "limits": {
                "concurrent_tasks": 5,
                "max_task_timeout": 86400,
                "max_sleep_seconds": 3600,
            },
            "paths": {
                "log_dir": str(LOG_DIR),
            },
            "security": {
                "allow_template_modification": False,
            },
        }
        settings_file.write_text(json.dumps(default_settings, indent=2))

    tasks_file = get_default_tasks_path()
    if not tasks_file.exists():
        default_tasks = {"tasks": {}}
        tasks_file.write_text(json.dumps(default_tasks, indent=2))


class ConfigLoader:
    """Configuration loader"""

    def __init__(
        self,
        settings_path: Optional[str] = None,
        tasks_path: Optional[str] = None,
    ):
        """
        Initialize configuration loader.

        Args:
            settings_path: Path to settings.json (default: ~/.config/long-task-mcp/settings.json)
            tasks_path: Path to tasks.json (default: ~/.config/long-task-mcp/tasks.json)
        """
        self.settings_path = settings_path or str(get_default_settings_path())
        self.tasks_path = tasks_path or str(get_default_tasks_path())

        self._settings: Optional[Settings] = None
        self._templates: dict[str, TaskTemplate] = {}

    def load_settings(self) -> Settings:
        """Load global settings"""
        if os.path.exists(self.settings_path):
            with open(self.settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._settings = Settings.from_dict(data)
        else:
            self._settings = Settings()

        return self._settings

    def load_tasks(self) -> dict[str, TaskTemplate]:
        """Load task templates"""
        if os.path.exists(self.tasks_path):
            with open(self.tasks_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            tasks_data = data.get("tasks", {})
            for name, task_data in tasks_data.items():
                self._templates[name] = TaskTemplate.from_dict(task_data, name)

        return self._templates

    def load_all(self) -> tuple[Settings, dict[str, TaskTemplate]]:
        """Load all configurations"""
        settings = self.load_settings()
        templates = self.load_tasks()
        return settings, templates

    @property
    def settings(self) -> Settings:
        """Get loaded settings"""
        if self._settings is None:
            self.load_settings()
        return self._settings

    @property
    def templates(self) -> dict[str, TaskTemplate]:
        """Get loaded task templates"""
        if not self._templates:
            self.load_tasks()
        return self._templates

    def get_template(self, name: str) -> Optional[TaskTemplate]:
        """Get a specific task template"""
        return self._templates.get(name)

    def add_template(self, template: TaskTemplate) -> None:
        """Add a task template (in memory)"""
        self._templates[template.name] = template

    def remove_template(self, name: str) -> bool:
        """Remove a task template (in memory)"""
        if name in self._templates:
            del self._templates[name]
            return True
        return False

    def save_tasks(self) -> None:
        """Save task templates to file"""
        # Ensure directory exists
        Path(self.tasks_path).parent.mkdir(parents=True, exist_ok=True)

        # Only save non-dynamic templates
        tasks_data = {}
        for name, template in self._templates.items():
            if not template.is_dynamic:
                tasks_data[name] = template.to_dict()

        with open(self.tasks_path, "w", encoding="utf-8") as f:
            json.dump({"tasks": tasks_data}, f, indent=2, ensure_ascii=False)

    def save_settings(self) -> None:
        """Save settings to file"""
        Path(self.settings_path).parent.mkdir(parents=True, exist_ok=True)

        with open(self.settings_path, "w", encoding="utf-8") as f:
            json.dump(self._settings.to_dict(), f, indent=2, ensure_ascii=False)
