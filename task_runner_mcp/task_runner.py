# task_runner.py - Task runner

import asyncio
import os
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from .models import TaskInstance, TaskStatus, TaskTemplate


class TaskRunner:
    """Task runner - executes subprocesses using asyncio"""

    def __init__(self, log_dir: str):
        """
        Initialize task runner.

        Args:
            log_dir: Log directory path
        """
        self.log_dir = Path(log_dir).resolve()
        self.log_dir.mkdir(parents=True, exist_ok=True)

    def _get_log_file(self, task_id: str) -> Path:
        """Get log file path"""
        return self.log_dir / f"{task_id}.log"

    def _format_timestamp(self) -> str:
        """Format timestamp"""
        return datetime.now().isoformat().replace("T", " ")[:23]

    def _write_log(self, log_file: Path, stream: str, content: str) -> None:
        """
        Write to log file.

        Args:
            log_file: Log file path
            stream: Stream type (stdout/stderr)
            content: Log content
        """
        timestamp = self._format_timestamp()
        line = f"[{timestamp}] [{stream.upper()}] {content}\n"
        with open(log_file, "a", encoding="utf-8") as f:
            f.write(line)

    async def run(
        self,
        instance: TaskInstance,
        template: TaskTemplate,
        on_complete: Optional[Callable[[TaskInstance], None]] = None,
    ) -> None:
        """
        Execute a task.

        Args:
            instance: Task instance
            template: Task template
            on_complete: Completion callback
        """
        log_file = self._get_log_file(instance.id)
        instance.log_file = str(log_file)

        # Render command
        command = template.render_command(instance.params)

        # Determine working directory
        cwd = template.cwd
        if cwd:
            # Render parameters in cwd
            for key, value in instance.params.items():
                cwd = cwd.replace(f"{{{{{key}}}}}", str(value))
            cwd = os.path.expanduser(cwd)

        # Write start log
        self._write_log(log_file, "stdout", f"Starting task: {template.name}")
        self._write_log(log_file, "stdout", f"Command: {command}")
        if cwd:
            self._write_log(log_file, "stdout", f"Working directory: {cwd}")

        try:
            # Create subprocess
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
            )

            instance.process = proc
            instance.status = TaskStatus.RUNNING
            instance.start_time = datetime.now()

            # Read stdout and stderr concurrently
            async def read_stream(stream, stream_name: str):
                """Read stream and write to log"""
                buffer = ""
                while True:
                    try:
                        chunk = await stream.read(1024)
                        if not chunk:
                            break
                        text = chunk.decode("utf-8", errors="replace")
                        buffer += text

                        # Split by line and write to log
                        while "\n" in buffer:
                            line, buffer = buffer.split("\n", 1)
                            if line:
                                self._write_log(log_file, stream_name, line)

                    except asyncio.CancelledError:
                        # Write remaining content when cancelled
                        break

                # Write remaining content
                if buffer:
                    self._write_log(log_file, stream_name, buffer)

            # Create tasks for reading both streams
            stdout_task = asyncio.create_task(read_stream(proc.stdout, "stdout"))
            stderr_task = asyncio.create_task(read_stream(proc.stderr, "stderr"))

            # Wait for process to complete with timeout
            try:
                done, pending = await asyncio.wait(
                    [asyncio.create_task(proc.wait())],
                    timeout=instance.timeout,
                )

                if not done:
                    # Timeout, terminate process
                    self._write_log(log_file, "stderr", f"Task timeout after {instance.timeout} seconds")
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), timeout=5)
                    except asyncio.TimeoutError:
                        proc.kill()
                        await proc.wait()

                    instance.status = TaskStatus.TIMEOUT
                    instance.exit_code = -1
                else:
                    # Process completed, wait for stream readers
                    await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

                    # Set status
                    instance.exit_code = proc.returncode
                    if proc.returncode == 0:
                        instance.status = TaskStatus.COMPLETED
                        success_msg = template.render_success_message(instance.params)
                        if success_msg:
                            self._write_log(log_file, "stdout", success_msg)
                        self._write_log(log_file, "stdout", f"Task completed with exit code: {proc.returncode}")
                    else:
                        instance.status = TaskStatus.FAILED
                        self._write_log(log_file, "stderr", f"Task failed with exit code: {proc.returncode}")

            except asyncio.CancelledError:
                # Task cancelled
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=5)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()

                instance.status = TaskStatus.CANCELLED
                instance.exit_code = -1
                self._write_log(log_file, "stdout", "Task cancelled")

            finally:
                # Ensure stream reading tasks complete
                for task in [stdout_task, stderr_task]:
                    if not task.done():
                        task.cancel()
                try:
                    await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
                except:
                    pass

        except Exception as e:
            instance.status = TaskStatus.FAILED
            instance.exit_code = -1
            self._write_log(log_file, "stderr", f"Task error: {str(e)}")

        finally:
            instance.end_time = datetime.now()
            instance.process = None

            if on_complete:
                on_complete(instance)

    def read_logs(self, task_id: str, lines: int = 20) -> tuple[list[dict], int]:
        """
        Read task logs.

        Args:
            task_id: Task ID
            lines: Number of lines to return

        Returns:
            (list of log lines, total line count)
        """
        log_file = self._get_log_file(task_id)

        if not log_file.exists():
            return [], 0

        all_lines = log_file.read_text(encoding="utf-8").strip().split("\n")
        total = len(all_lines)

        # Get last N lines
        selected = all_lines[-lines:] if lines > 0 else all_lines

        # Parse log format
        result = []
        for line in selected:
            parsed = self._parse_log_line(line)
            if parsed:
                result.append(parsed)

        return result, total

    def _parse_log_line(self, line: str) -> Optional[dict]:
        """
        Parse log line.

        Format: [timestamp] [STREAM] content
        """
        import re
        match = re.match(r"\[([^\]]+)\] \[(STDOUT|STDERR)\] (.*)", line)
        if match:
            return {
                "timestamp": match.group(1),
                "stream": match.group(2).lower(),
                "content": match.group(3),
            }
        return {
            "timestamp": "",
            "stream": "stdout",
            "content": line,
        }

    def terminate_task(self, instance: TaskInstance) -> bool:
        """
        Terminate a task.

        Args:
            instance: Task instance

        Returns:
            Whether successfully terminated
        """
        if instance.process and instance.status == TaskStatus.RUNNING:
            try:
                instance.process.terminate()
                return True
            except:
                return False
        return False
