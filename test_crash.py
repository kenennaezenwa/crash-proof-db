"""Starts three real server processes, kills them, and checks nothing is lost."""

import random
import subprocess
import sys
import time
from pathlib import Path
from threading import Thread

import httpx2
import pytest

from log import Log

SERVER = Path(__file__).with_name("server.py")


class Cluster:
    def __init__(self, data_dir):
        self.data_dir = data_dir
        self.base_port = random.randrange(20_000, 40_000)
        self.processes = {}
        self.http = httpx2.Client(
            base_url=f"http://127.0.0.1:{self.base_port + 1}",
            timeout=5,
            trust_env=False,
        )

    def start(self, *nodes):
        for node in nodes:
            command = [sys.executable, str(SERVER), str(node)]
            command += ["--data-dir", str(self.data_dir)]
            command += ["--base-port", str(self.base_port)]
            with open(self.data_dir / f"output{node}.txt", "ab") as output:
                self.processes[node] = subprocess.Popen(
                    command, stdout=output, stderr=output
                )

    def kill(self, *nodes):
        """Stop servers at once, with no chance to clean up."""
        for node in nodes:
            process = self.processes.pop(node)
            process.kill()
            process.wait()

    def save(self, key, value):
        return self.http.put(f"/keys/{key}", json={"value": value}).status_code

    def read(self, key):
        return self.http.get(f"/keys/{key}")

    def wait_until_ready(self):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            try:
                if self.read("any key").status_code != 503:
                    return
            except httpx2.TransportError:
                pass
            time.sleep(0.05)
        output = (self.data_dir / "output1.txt").read_text()
        pytest.fail(f"The leader was not ready within 20 seconds:\n{output}")


@pytest.fixture
def cluster(tmp_path):
    cluster = Cluster(tmp_path)
    cluster.start(1, 2, 3)
    yield cluster
    cluster.kill(*cluster.processes)
    cluster.http.close()


def test_confirmed_saves_survive_killing_every_server(cluster):
    cluster.wait_until_ready()
    confirmed = []

    def keep_saving():
        for number in range(1_000_000):
            try:
                if cluster.save(f"key{number}", str(number)) != 200:
                    return
            except httpx2.TransportError:
                return
            confirmed.append(number)

    writer = Thread(target=keep_saving)
    writer.start()
    time.sleep(1)
    cluster.kill(1, 2, 3)  # while saves are still arriving
    writer.join()
    assert len(confirmed) > 10

    cluster.start(1, 2, 3)
    cluster.wait_until_ready()
    for number in confirmed:
        assert cluster.read(f"key{number}").json()["value"] == str(number)


def test_follower_crash_then_catch_up(cluster):
    cluster.wait_until_ready()
    assert cluster.save("name", "Ada") == 200

    cluster.kill(3)
    assert cluster.save("name", "Grace") == 200  # two servers are enough

    cluster.kill(2)
    assert cluster.save("name", "Alan") == 503  # one is not
    assert cluster.read("name").json()["value"] == "Grace"

    cluster.start(2, 3)
    deadline = time.monotonic() + 20
    while cluster.read("name").json()["value"] != "Alan":
        assert time.monotonic() < deadline
        time.sleep(0.05)

    # Give both followers time to catch up, then compare the three files.
    time.sleep(3)
    cluster.kill(1, 2, 3)
    logs = [Log(cluster.data_dir / f"node{node}.log").entries for node in (1, 2, 3)]
    assert [entry.value for entry in logs[0]] == ["Ada", "Grace", "Alan"]
    assert logs[0] == logs[1] == logs[2]
