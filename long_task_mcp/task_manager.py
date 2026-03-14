# task_manager.py - Task manager

import asyncio
import time
import uuid
from datetime import datetime
from typing import Optional

from .models import TaskInstance, TaskStatus, TaskTemplate, Settings
from .task_runner import TaskRunner


class TaskManager:
    """Task manager - manages task instances and concurrency control"""

    def __init__(self, settings: Settings, task_runner: TaskRunner):
        """
        Initialize task manager.

        Args:
            settings: Global settings
            task_runner: Task runner
        """
        self.settings = settings
        self.runner = task_runner

        # Task storage
        self._tasks: dict[str, TaskInstance] = {}

        # Template storage (populated after config load)
        self._templates: dict[str, TaskTemplate] = {}

    @property
    def templates(self) -> dict[str, TaskTemplate]:
        """Get all task templates"""
        return self._templates

    def set_templates(self, templates: dict[str, TaskTemplate]) -> None:
        """Set task templates"""
        self._templates = templates

    def get_template(self, name: str) -> Optional[TaskTemplate]:
        """Get a specific task template"""
        return self._templates.get(name)

    def add_template(self, template: TaskTemplate) -> None:
        """Add a task template"""
        self._templates[template.name] = template

    def remove_template(self, name: str) -> bool:
        """Remove a task template"""
        if name in self._templates:
            del self._templates[name]
            return True
        return False

    def _generate_task_id(self) -> str:
        """Generate a task ID"""
        return uuid.uuid4().hex[:12]

    def _count_running_tasks(self) -> int:
        """Count running tasks"""
        return sum(
            1 for t in self._tasks.values()
            if t.status in (TaskStatus.PENDING, TaskStatus.RUNNING)
        )

    def submit_task(
        self,
        template_name: str,
        params: Optional[dict] = None,
        timeout: Optional[int] = None,
    ) -> tuple[Optional[TaskInstance], Optional[str]]:
        """
        Submit a task.

        Args:
            template_name: Task template name
            params: Task parameters
            timeout: Timeout in seconds (optional)

        Returns:
            (TaskInstance, None) on success
            (None, error_message) on failure
        """
        # Check if template exists
        template = self._templates.get(template_name)
        if not template:
            return None, f"template_not_found: Template '{template_name}' not found"

        params = params or {}

        # Check required params
        required_params = set(template.extract_params())
        provided_params = set(params.keys())
        missing = required_params - provided_params
        if missing:
            return None, f"missing_params: Missing params: {', '.join(missing)}"

        # Check concurrency limit
        if self._count_running_tasks() >= self.settings.concurrent_tasks:
            return None, f"concurrency_limit: Max {self.settings.concurrent_tasks} concurrent tasks"

        # Determine timeout
        task_timeout = timeout if timeout is not None else template.timeout
        if task_timeout > self.settings.max_task_timeout:
            return None, f"timeout_exceeded_limit: Requested timeout {task_timeout}s exceeds maximum {self.settings.max_task_timeout}s"

        # Create task instance
        task_id = self._generate_task_id()
        instance = TaskInstance(
            id=task_id,
            template_name=template_name,
            params=params,
            timeout=task_timeout,
            status=TaskStatus.PENDING,
        )

        # Store task
        self._tasks[task_id] = instance

        # Start task
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self.runner.run(instance, template))
        except RuntimeError:
            # No running event loop
            pass

        return instance, None

    def get_task(self, task_id: str) -> Optional[TaskInstance]:
        """Get a task instance"""
        return self._tasks.get(task_id)

    def cancel_task(self, task_id: str) -> tuple[bool, str]:
        """
        Cancel a task.

        Args:
            task_id: Task ID

        Returns:
            (True, message) on success
            (False, error_message) on failure
        """
        instance = self._tasks.get(task_id)
        if not instance:
            return False, f"task_not_found: Task '{task_id}' not found"

        if instance.status not in (TaskStatus.PENDING, TaskStatus.RUNNING):
            return False, f"task_not_running: Task '{task_id}' is not running"

        if self.runner.terminate_task(instance):
            instance.status = TaskStatus.CANCELLED
            instance.end_time = datetime.now()
            return True, f"Task '{task_id}' terminated with SIGTERM"
        else:
            return False, f"Failed to terminate task '{task_id}'"

    def list_tasks(
        self,
        status: Optional[str] = None,
        limit: int = 20,
        order: str = "newest",
    ) -> list[TaskInstance]:
        """
        List tasks.

        Args:
            status: Filter by status
            limit: Max number of tasks to return
            order: Sort order (newest/oldest)

        Returns:
            List of task instances
        """
        tasks = list(self._tasks.values())

        # Filter by status
        if status and status != "all":
            tasks = [t for t in tasks if t.status.value == status]

        # Sort
        if order == "newest":
            tasks.sort(key=lambda t: t.start_time or datetime.min, reverse=True)
        else:
            tasks.sort(key=lambda t: t.start_time or datetime.min)

        # Limit
        return tasks[:limit]

    async def wait_any_task(
        self,
        timeout: float,
        tasks: Optional[list[str]] = None,
    ) -> dict:
        """
        Wait for any task to complete, or timeout.

        Args:
            timeout: Max wait time in seconds
            tasks: List of task IDs to wait for

        Returns:
            Result dict with 'reason', 'waited_seconds', and optionally 'completed_task'
        """
        # Cap timeout
        if timeout > self.settings.max_sleep_seconds:
            timeout = self.settings.max_sleep_seconds

        start_time = time.time()

        if not tasks:
            # Just wait
            await asyncio.sleep(timeout)
            return {
                "reason": "timeout",
                "waited_seconds": timeout,
                "note": "No tasks to wait for",
            }

        # Filter valid tasks
        valid_task_ids = [tid for tid in tasks if tid in self._tasks]

        if not valid_task_ids:
            await asyncio.sleep(timeout)
            return {
                "reason": "timeout",
                "waited_seconds": timeout,
                "note": "No valid tasks to wait for",
            }

        async def wait_for_task(task_id: str) -> TaskInstance:
            """Wait for a single task to complete"""
            instance = self._tasks[task_id]
            while instance.status in (TaskStatus.PENDING, TaskStatus.RUNNING):
                await asyncio.sleep(0.5)
            return instance

        # Create wait tasks
        waits = [asyncio.create_task(wait_for_task(tid)) for tid in valid_task_ids]

        try:
            done, pending = await asyncio.wait(
                waits,
                timeout=timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )

            # Cancel pending waits
            for p in pending:
                p.cancel()

            elapsed = time.time() - start_time

            if done:
                # A task finished
                completed = await done.pop()
                return {
                    "reason": "task_finished",
                    "task_status": completed.status.value,
                    "waited_seconds": round(elapsed, 2),
                    "completed_task": completed.to_summary(),
                }

            # Timeout
            return {
                "reason": "timeout",
                "waited_seconds": round(elapsed, 2),
                "note": "Tasks are still running in background",
            }

        except asyncio.CancelledError:
            elapsed = time.time() - start_time
            return {
                "reason": "cancelled",
                "waited_seconds": round(elapsed, 2),
                "note": "Tasks are still running in background",
            }

    async def wait_all_tasks(
        self,
        timeout: float,
        tasks: Optional[list[str]] = None,
    ) -> dict:
        """
        Wait for all tasks to complete, or timeout.

        Args:
            timeout: Max wait time in seconds
            tasks: List of task IDs to wait for

        Returns:
            Result dict with 'reason', 'waited_seconds', and optionally 'completed_tasks'
        """
        # Cap timeout
        if timeout > self.settings.max_sleep_seconds:
            timeout = self.settings.max_sleep_seconds

        start_time = time.time()

        if not tasks:
            await asyncio.sleep(timeout)
            return {
                "reason": "timeout",
                "waited_seconds": timeout,
                "note": "No tasks to wait for",
            }

        # Filter valid tasks
        valid_task_ids = [tid for tid in tasks if tid in self._tasks]

        if not valid_task_ids:
            await asyncio.sleep(timeout)
            return {
                "reason": "timeout",
                "waited_seconds": timeout,
                "note": "No valid tasks to wait for",
            }

        async def wait_for_task(task_id: str) -> TaskInstance:
            """Wait for a single task to complete"""
            instance = self._tasks[task_id]
            while instance.status in (TaskStatus.PENDING, TaskStatus.RUNNING):
                await asyncio.sleep(0.5)
            return instance

        # Create wait tasks
        waits = [asyncio.create_task(wait_for_task(tid)) for tid in valid_task_ids]

        try:
            done, pending = await asyncio.wait(
                waits,
                timeout=timeout,
                return_when=asyncio.ALL_COMPLETED,
            )

            # Cancel pending waits
            for p in pending:
                p.cancel()

            elapsed = time.time() - start_time

            if not pending:
                # All tasks finished
                completed_tasks = [t.result() for t in done]
                return {
                    "reason": "all_finished",
                    "task_statuses": [t.status.value for t in completed_tasks],
                    "waited_seconds": round(elapsed, 2),
                    "completed_tasks": [t.to_summary() for t in completed_tasks],
                }

            # Timeout - some tasks still running
            completed_tasks = [t.result() for t in done if t.done()]
            return {
                "reason": "timeout",
                "task_statuses": [t.status.value for t in completed_tasks],
                "waited_seconds": round(elapsed, 2),
                "completed_tasks": [t.to_summary() for t in completed_tasks],
                "note": "Some tasks are still running in background",
            }

        except asyncio.CancelledError:
            elapsed = time.time() - start_time
            return {
                "reason": "cancelled",
                "waited_seconds": round(elapsed, 2),
                "note": "Tasks are still running in background",
            }
