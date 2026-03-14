# server.py - FastMCP server entry point

import argparse
import json
from typing import Optional

from fastmcp import FastMCP

from .config_loader import ConfigLoader, ensure_config_exists, CONFIG_DIR, get_default_settings_path, get_default_tasks_path
from .models import Settings, TaskTemplate
from .task_manager import TaskManager
from .task_runner import TaskRunner


# Global variables
config_loader: Optional[ConfigLoader] = None
task_manager: Optional[TaskManager] = None


def initialize(
    settings_path: Optional[str] = None,
    tasks_path: Optional[str] = None,
) -> None:
    """
    Initialize the server.

    Args:
        settings_path: Path to settings.json (optional, uses default if not specified)
        tasks_path: Path to tasks.json (optional, uses default if not specified)
    """
    global config_loader, task_manager

    # Ensure default config exists
    ensure_config_exists()

    # Create config loader
    config_loader = ConfigLoader(
        settings_path=settings_path,
        tasks_path=tasks_path,
    )

    # Load config
    settings, templates = config_loader.load_all()

    # Create task runner
    runner = TaskRunner(log_dir=settings.log_dir)

    # Create task manager
    task_manager = TaskManager(settings, runner)
    task_manager.set_templates(templates)


# Create FastMCP instance
mcp = FastMCP(
    "long-task-mcp",
    instructions="""
    Long-running task execution MCP server.

    Execute predefined task templates with async support and status queries.
    Read task://templates for available tasks.
    """,
)


# ============== Resources ==============

@mcp.resource("task://templates")
async def get_templates() -> str:
    """
    Task templates list (dynamic data source).

    Can be modified via register_template / delete_template tools.
    Each read returns the latest state.
    """
    if not task_manager:
        return json.dumps({"error": "Server not initialized"})

    templates = task_manager.templates
    result = {
        "tasks": [
            {
                "name": name,
                "description": t.description,
                "command": t.command,
                "timeout": t.timeout,
                "params": t.extract_params(),
            }
            for name, t in templates.items()
        ]
    }
    return json.dumps(result, indent=2, ensure_ascii=False)


# ============== Tools ==============

@mcp.tool()
async def submit_task(
    task_name: str,
    params: Optional[dict] = None,
    timeout: Optional[int] = None,
) -> dict:
    """
    Submit a predefined task.

    Args:
        task_name: Task template name
        params: Task parameters (optional)
        timeout: Timeout in seconds (optional, must not exceed max_task_timeout)

    Returns:
        On success: {"task_id": "xxx", "status": "pending", "message": "..."}
        On failure: {"error": "xxx", "message": "..."}
    """
    if not task_manager:
        return {"error": "server_error", "message": "Server not initialized"}

    instance, error = task_manager.submit_task(task_name, params, timeout)

    if error:
        error_type, message = error.split(": ", 1)
        return {"error": error_type, "message": message}

    return {
        "task_id": instance.id,
        "status": instance.status.value,
        "message": "Task submitted successfully",
    }


@mcp.tool()
async def get_task(
    task_id: str,
    include_logs: bool = True,
) -> dict:
    """
    Query task status, logs, and results.

    Args:
        task_id: Task ID
        include_logs: Whether to include logs (default: True)

    Returns:
        Task status info
    """
    if not task_manager:
        return {"error": "server_error", "message": "Server not initialized"}

    instance = task_manager.get_task(task_id)
    if not instance:
        return {"error": "task_not_found", "message": f"Task '{task_id}' not found"}

    result = {
        "task_id": instance.id,
        "name": instance.template_name,
        "status": instance.status.value,
        "exit_code": instance.exit_code,
        "start_time": instance.start_time.isoformat() if instance.start_time else None,
        "end_time": instance.end_time.isoformat() if instance.end_time else None,
        "duration_seconds": instance.duration_seconds,
    }

    # Add logs
    if include_logs:
        logs, total = task_manager.runner.read_logs(task_id, lines=20)
        result["logs"] = {
            "preview": logs,
            "total_lines": total,
            "log_file": instance.log_file,
        }

    # Add result (only for completed states)
    if instance.status.value in ("completed", "failed", "timeout", "cancelled"):
        result["result"] = {
            "exit_code": instance.exit_code,
        }

        # Get success message from template
        template = task_manager.get_template(instance.template_name)
        if template:
            result["result"]["success_message"] = template.render_success_message(instance.params)

        # Log preview
        if instance.log_file:
            try:
                with open(instance.log_file, "r", encoding="utf-8") as f:
                    content = f.read()
                    lines = content.split("\n")
                    stdout_lines = [l for l in lines if "[STDOUT]" in l]
                    stderr_lines = [l for l in lines if "[STDERR]" in l]

                    result["result"]["stdout_preview"] = "\n".join(stdout_lines[-10:])[:500]
                    result["result"]["stderr_preview"] = "\n".join(stderr_lines[-10:])[:500]
            except:
                pass

    return result


@mcp.tool()
async def cancel_task(task_id: str) -> dict:
    """
    Cancel a running task.

    Args:
        task_id: Task ID

    Returns:
        {"cancelled": true/false, "message": "..."}
    """
    if not task_manager:
        return {"error": "server_error", "message": "Server not initialized"}

    success, message = task_manager.cancel_task(task_id)
    return {
        "cancelled": success,
        "message": message,
    }


@mcp.tool()
async def list_tasks(
    status: str = "all",
    limit: int = 20,
    order: str = "newest",
) -> dict:
    """
    List task instances.

    Args:
        status: Filter by status (all/pending/running/completed/failed/timeout/cancelled)
        limit: Max number to return (default: 20)
        order: Sort order (newest/oldest)

    Returns:
        {"tasks": [...], "total": N}
    """
    if not task_manager:
        return {"error": "server_error", "message": "Server not initialized"}

    tasks = task_manager.list_tasks(status=status, limit=limit, order=order)
    return {
        "tasks": [t.to_summary() for t in tasks],
        "total": len(tasks),
    }


@mcp.tool()
async def register_template(
    name: str,
    command: str,
    description: str = "",
    timeout: int = 300,
    cwd: Optional[str] = None,
    success_message: Optional[str] = None,
    persist: bool = False,
) -> dict:
    """
    Register a new task template.

    Args:
        name: Template name
        command: Command with {{param}} placeholders
        description: Description
        timeout: Default timeout in seconds
        cwd: Working directory (optional)
        success_message: Success message template (optional)
        persist: Whether to persist to tasks.json

    Returns:
        On success: {"registered": true, "name": "xxx", "persisted": false}
        On failure: {"error": "template_exists", "message": "..."}
    """
    if not task_manager or not config_loader:
        return {"error": "server_error", "message": "Server not initialized"}

    # Check permission
    if not task_manager.settings.allow_template_modification:
        return {"error": "permission_denied", "message": "Template modification is disabled"}

    # Check if already exists
    if name in task_manager.templates:
        return {"error": "template_exists", "message": f"Template '{name}' already exists"}

    # Create template
    template = TaskTemplate(
        name=name,
        description=description,
        command=command,
        timeout=timeout,
        cwd=cwd,
        success_message=success_message,
        is_dynamic=True,
    )

    # Add to manager
    task_manager.add_template(template)

    # Persist
    if persist:
        template.is_dynamic = False
        config_loader.add_template(template)
        config_loader.save_tasks()
        return {
            "registered": True,
            "name": name,
            "persisted": True,
        }

    return {
        "registered": True,
        "name": name,
        "persisted": False,
    }


@mcp.tool()
async def delete_template(
    name: str,
    persist: bool = False,
) -> dict:
    """
    Delete a task template.

    Args:
        name: Template name
        persist: Whether to delete from tasks.json

    Returns:
        On success: {"deleted": true, "name": "xxx"}
        On failure: {"error": "template_not_found", "message": "..."}
    """
    if not task_manager or not config_loader:
        return {"error": "server_error", "message": "Server not initialized"}

    # Check permission
    if not task_manager.settings.allow_template_modification:
        return {"error": "permission_denied", "message": "Template modification is disabled"}

    # Check if exists
    if name not in task_manager.templates:
        return {"error": "template_not_found", "message": f"Template '{name}' not found"}

    # Remove from manager
    task_manager.remove_template(name)

    # Remove from config file
    if persist:
        config_loader.remove_template(name)
        config_loader.save_tasks()
        return {
            "deleted": True,
            "name": name,
            "persisted": True,
        }

    return {
        "deleted": True,
        "name": name,
        "persisted": False,
    }


@mcp.tool()
async def wait_any_task(
    timeout: float,
    tasks: Optional[list[str]] = None,
) -> dict:
    """
    Wait for any task to complete, or timeout.

    Args:
        timeout: Max wait time in seconds
        tasks: List of task IDs to wait for (optional)

    Returns:
        {
            "reason": "task_completed" | "timeout" | "cancelled",
            "waited_seconds": N,
            "completed_task": {...},  # only when reason=task_completed
            "note": "..."
        }
    """
    if not task_manager:
        return {"error": "server_error", "message": "Server not initialized"}

    return await task_manager.wait_any_task(timeout, tasks)


@mcp.tool()
async def wait_all_tasks(
    timeout: float,
    tasks: Optional[list[str]] = None,
) -> dict:
    """
    Wait for all tasks to complete, or timeout.

    Args:
        timeout: Max wait time in seconds
        tasks: List of task IDs to wait for (optional)

    Returns:
        {
            "reason": "all_completed" | "timeout" | "cancelled",
            "waited_seconds": N,
            "completed_tasks": [...],  # completed task summaries
            "note": "..."
        }
    """
    if not task_manager:
        return {"error": "server_error", "message": "Server not initialized"}

    return await task_manager.wait_all_tasks(timeout, tasks)


# ============== Entry Point ==============

def main():
    """Main entry point"""
    parser = argparse.ArgumentParser(description="Long-Task MCP Server")
    parser.add_argument(
        "--settings",
        default=None,
        help="Path to settings.json (default: ~/.config/long-task-mcp/settings.json)",
    )
    parser.add_argument(
        "--tasks",
        default=None,
        help="Path to tasks.json (default: ~/.config/long-task-mcp/tasks.json)",
    )
    parser.add_argument(
        "--show-config-path",
        action="store_true",
        help="Show configuration path and exit",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "sse"],
        default=None,
        help="Transport protocol (default: from config or stdio)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Host for SSE mode (default: from config or localhost)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Port for SSE mode (default: from config or 3000)",
    )

    args = parser.parse_args()

    # Show config path and exit
    if args.show_config_path:
        print(f"Config directory: {CONFIG_DIR}")
        print(f"Settings file: {get_default_settings_path()}")
        print(f"Tasks file: {get_default_tasks_path()}")
        return

    # Initialize
    initialize(settings_path=args.settings, tasks_path=args.tasks)

    # Get settings
    settings = config_loader.settings

    # Determine transport
    transport = args.transport or settings.transport
    host = args.host or settings.host
    port = args.port or settings.port

    # Run
    if transport == "sse":
        print(f"Starting Long-Task MCP Server on {host}:{port}")
        mcp.run(transport="sse", host=host, port=port)
    else:
        mcp.run()


if __name__ == "__main__":
    main()
