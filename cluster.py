"""Starts, kills and inspects the three real server processes for the demo."""

import socket
import subprocess
import sys
import time
from pathlib import Path
from threading import Lock

from log import Entry, decode
from server import FOLLOWERS, HOST, LEADER, claim_port

SERVER_FILE = Path(__file__).with_name("server.py")
NODES = [LEADER, *FOLLOWERS]


class Cluster:
    def __init__(self, data_dir: Path, base_port: int) -> None:
        self._data_dir = data_dir
        self._base_port = base_port
        self._processes: dict[int, subprocess.Popen] = {}
        self._answering: set[int] = set()  # servers that have finished starting
        self._lock = Lock()  # one start or kill at a time

    def port(self, node: int) -> int:
        return self._base_port + node

    def pid(self, node: int) -> int | None:
        return self._processes[node].pid if self._is_alive(node) else None

    def start(self, node: int) -> None:
        with self._lock:
            if self._is_alive(node):
                return
            command = [sys.executable, str(SERVER_FILE), str(node)]
            command += ["--data-dir", str(self._data_dir)]
            command += ["--base-port", str(self._base_port), "--stop-with-parent"]
            with open(self._output_file(node), "wb") as output:
                self._processes[node] = subprocess.Popen(
                    command, stdin=subprocess.PIPE, stdout=output, stderr=output
                )

    def kill(self, node: int) -> None:
        """End the process at once, with no chance to clean up."""
        with self._lock:
            process = self._processes.pop(node, None)
            self._answering.discard(node)
            if process is None:
                return
            process.kill()
            process.wait()
            process.stdin.close()
            self._wait_until_port_is_free(node)

    def kill_all(self) -> None:
        for node in NODES:
            self.kill(node)

    def status(self, node: int) -> str:
        if not self._is_alive(node):
            return "stopped"
        if node not in self._answering:
            try:
                socket.create_connection((HOST, self.port(node)), timeout=0.2).close()
            except OSError:
                return "starting"
            self._answering.add(node)
        return "running"

    def entries(self, node: int) -> list[Entry]:
        """Read a server's log file without changing it, even if it is stopped."""
        try:
            lines = self._log_file(node).read_bytes().splitlines(keepends=True)
        except FileNotFoundError:
            return []
        # A last line with no newline is still being written, or was cut off.
        return [decode(line) for line in lines if line.endswith(b"\n")]

    def wait_until_running(self, timeout: float = 20) -> None:
        deadline = time.monotonic() + timeout
        for node in NODES:
            while (status := self.status(node)) != "running":
                if status == "stopped" or time.monotonic() > deadline:
                    output = self._output_file(node).read_text(errors="replace")
                    raise RuntimeError(f"Server {node} did not start:\n{output}")
                time.sleep(0.05)

    def _is_alive(self, node: int) -> bool:
        process = self._processes.get(node)
        return process is not None and process.poll() is None

    def _wait_until_port_is_free(self, node: int) -> None:
        # In a Windows virtual environment, python.exe starts the real Python as
        # a second process. A free port shows that the server itself has gone.
        deadline = time.monotonic() + 5
        while True:
            try:
                claim_port(self.port(node)).close()
                return
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.02)

    def _log_file(self, node: int) -> Path:
        return self._data_dir / f"node{node}.log"

    def _output_file(self, node: int) -> Path:
        return self._data_dir / f"output{node}.txt"
