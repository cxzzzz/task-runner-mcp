# config_loader.py - Configuration loader

from pathlib import Path
from typing import Optional

import tomli
import tomli_w

from .models import Settings, TaskTemplate


# Fixed Linux paths
CONFIG_DIR = Path.home() / ".config" / "task-runner-mcp"
DATA_DIR = Path.home() / ".local" / "share" / "task-runner-mcp"
LOG_DIR = DATA_DIR / "logs"


def get_default_settings_path() -> Path:
    """Get default settings.toml path"""
    return CONFIG_DIR / "settings.toml"


def get_default_tasks_path() -> Path:
    """Get default tasks.toml path"""
    return CONFIG_DIR / "tasks.toml"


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
        settings_file.write_text(tomli_w.dumps(default_settings))

    tasks_file = get_default_tasks_path()
    if not tasks_file.exists():
        default_tasks = {"tasks": {}}
        tasks_file.write_text(tomli_w.dumps(default_tasks))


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
            settings_path: Path to settings.toml (default: ~/.config/task-runner-mcp/settings.toml)
            tasks_path: Path to tasks.toml (default: ~/.config/task-runner-mcp/tasks.toml)
        """
        self.settings_path = settings_path or str(get_default_settings_path())
        self.tasks_path = tasks_path or str(get_default_tasks_path())

        self._settings: Optional[Settings] = None
        self._templates: dict[str, TaskTemplate] = {}

    def load_settings(self) -> Settings:
        """Load global settings"""
        if Path(self.settings_path).exists():
            with open(self.settings_path, "rb") as f:
                data = tomli.load(f)
            self._settings = Settings.from_dict(data)
        else:
            self._settings = Settings()

        return self._settings

    def load_tasks(self) -> dict[str, TaskTemplate]:
        """Load task templates"""
        if Path(self.tasks_path).exists():
            with open(self.tasks_path, "rb") as f:
                data = tomli.load(f)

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

        with open(self.tasks_path, "wb") as f:
            tomli_w.dump({"tasks": tasks_data}, f)

    def save_settings(self) -> None:
        """Save settings to file"""
        Path(self.settings_path).parent.mkdir(parents=True, exist_ok=True)

        with open(self.settings_path, "wb") as f:
            tomli_w.dump(self._settings.to_dict(), f)
