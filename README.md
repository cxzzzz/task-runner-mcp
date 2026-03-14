# Task-Runner-MCP

An MCP server for running predefined task templates asynchronously.

## Installation

```bash
# Install from PyPI (when published)
pip install task-runner-mcp

# Or install from source
pip install -e .
```

## Quick Start

```bash
# stdio mode (default)
task-runner-mcp

# SSE mode
task-runner-mcp --transport sse --port 3000

# Custom config files
task-runner-mcp --settings /path/to/settings.toml --tasks /path/to/tasks.toml
```

## Configuration

Configuration files are stored in `~/.config/task-runner-mcp/`:

| File | Description |
|------|-------------|
| `settings.toml` | Server settings |
| `tasks.toml` | Task templates |

Default config files are auto-created on first run.

### settings.toml

```toml
[server]
transport = "stdio"
host = "localhost"
port = 3000

[limits]
concurrent_tasks = 5
max_task_timeout = 86400
max_sleep_seconds = 3600

[paths]
log_dir = "~/.local/share/task-runner-mcp/logs"

[security]
allow_template_modification = false
```

- `allow_template_modification`: Whether to allow AI to dynamically register/delete templates (default: `false`)

### tasks.toml

Defines executable task templates:

```toml
[tasks.build]
description = "Build the project"
command = "npm run build"
timeout = 300

[tasks.test]
description = "Run tests"
command = "npm test -- {{file}}"
timeout = 600

[tasks.deploy]
description = "Deploy"
command = "DEPLOY_ENV={{env}} deploy.sh"
timeout = 1800
success_message = "Deployed to {{env}}"
```

Parameter placeholder: `{{param}}`, extracted automatically from command.

## Tools

| Tool | Description |
|------|-------------|
| `submit_task` | Submit a task |
| `get_task` | Query status/logs/results |
| `cancel_task` | Cancel a task |
| `list_tasks` | List task instances |
| `register_template` | Register a new template |
| `delete_template` | Delete a template |
| `wait_any_task` | Wait for any task to complete |
| `wait_all_tasks` | Wait for all tasks to complete |

## Resource

- `task://templates` - Task template list (dynamic data source)

## Example Flow

```
1. Read task://templates to get available tasks
2. Call submit_task("build") to submit a task
3. Call wait_any_task(60, ["task_id"]) to wait for completion
4. Call get_task("task_id") to check results
```

## Wait Tools Return Values

### wait_any_task

```python
{
    "reason": "task_finished",  # or "timeout" or "cancelled"
    "task_status": "completed",  # completed/cancelled/failed/timeout
    "waited_seconds": 2.5,
    "completed_task": {...}
}
```

### wait_all_tasks

```python
{
    "reason": "all_finished",  # or "timeout" or "cancelled"
    "task_statuses": ["completed", "failed", "completed"],
    "waited_seconds": 5.0,
    "completed_tasks": [...]
}
```

## Task Status

| Status | Condition |
|--------|-----------|
| `completed` | Exit code = 0 |
| `failed` | Exit code != 0 |
| `timeout` | Execution timed out |
| `cancelled` | Cancelled by cancel_task |

## Logs

Task logs are stored in `~/.local/share/task-runner-mcp/logs/{task_id}.log`:

```
[2024-03-13 10:00:01.123] [STDOUT] Build started...
[2024-03-13 10:00:02.456] [STDERR] Warning: ...
[2024-03-13 10:00:05.012] [STDOUT] Build completed
```
