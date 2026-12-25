"""Tests the demo against three real server processes."""

import random
import re
import subprocess
import sys
import time
from pathlib import Path
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from cluster import NODES, Cluster
from demo import create_demo_app
from log import Entry, encode
from server import claim_port

DEMO_FILE = Path(__file__).with_name("demo.py")


def eventually(check):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.05)
    pytest.fail("Condition was not met within 20 seconds")


def port_is_free(port):
    try:
        claim_port(port).close()
        return True
    except OSError:
        return False


@pytest.fixture
def cluster(tmp_path):
    cluster = Cluster(tmp_path, base_port=random.randrange(20_000, 40_000))
    yield cluster
    cluster.kill_all()


@pytest.fixture
def page(cluster):
    for node in NODES:
        cluster.start(node)
    cluster.wait_until_running()
    client = TestClient(create_demo_app(cluster))
    eventually(lambda: read(client)["status"] == "empty")
    return client


def read(page):
    return page.get("/api/state").json()["read"]


def server(page, node):
    return page.get("/api/state").json()["servers"][node - 1]


def save(page, colour):
    return page.post("/api/save", json={"colour": colour}).json()


def test_confirmed_save_is_on_at_least_two_disks(page):
    result = save(page, "Teal")
    assert result["outcome"] == "confirmed"
    assert result["index"] == 1
    assert 1 in result["on_disk"] and len(result["on_disk"]) >= 2
    assert read(page) == {"status": "ok", "colour": "Teal"}
    for node in NODES:
        eventually(
            lambda: server(page, node)["entries"] == [{"index": 1, "colour": "Teal"}]
        )


def test_shut_down_kills_the_process_and_restart_catches_up(page, cluster):
    old_pid = server(page, 3)["pid"]
    page.post("/api/servers/3/kill")
    assert server(page, 3)["status"] == "stopped"
    assert server(page, 3)["pid"] is None
    assert port_is_free(cluster.port(3))

    assert save(page, "Blue")["outcome"] == "confirmed"
    assert server(page, 3)["last_index"] == 0

    page.post("/api/servers/3/start")
    eventually(lambda: server(page, 3)["last_index"] == 1)
    assert server(page, 3)["pid"] != old_pid


def test_save_with_no_followers_is_confirmed_later(page):
    page.post("/api/servers/2/kill")
    page.post("/api/servers/3/kill")
    result = save(page, "Plum")
    assert result["outcome"] == "not_confirmed"
    assert result["on_disk"] == [1]
    assert read(page)["status"] == "empty"

    page.post("/api/servers/2/start")
    eventually(lambda: read(page) == {"status": "ok", "colour": "Plum"})


def test_saving_and_reading_pause_while_the_leader_is_down(page):
    save(page, "Green")
    page.post("/api/servers/1/kill")
    assert read(page) == {"status": "paused", "reason": "The leader is down."}
    assert save(page, "Coral")["outcome"] == "not_saved"
    assert server(page, 1)["last_index"] == 1  # its log is still on disk

    page.post("/api/servers/1/start")
    eventually(lambda: read(page) == {"status": "ok", "colour": "Green"})


def test_leader_killed_during_a_save_gives_an_unknown_result(page):
    page.post("/api/servers/2/kill")
    page.post("/api/servers/3/kill")
    results = []
    saver = Thread(target=lambda: results.append(save(page, "Amber")))
    saver.start()
    eventually(lambda: server(page, 1)["last_index"] == 1)
    page.post("/api/servers/1/kill")
    saver.join()
    assert results[0]["outcome"] == "unknown"
    assert results[0]["on_disk"] == [1]


def test_only_set_colours_and_known_servers_are_accepted(cluster):
    client = TestClient(create_demo_app(cluster))
    assert client.post("/api/save", json={"colour": "Beige"}).status_code == 422
    assert client.post("/api/servers/4/kill").status_code == 404


def test_page_loads_with_its_files(cluster):
    client = TestClient(create_demo_app(cluster))
    html = client.get("/").text
    files = re.findall(r'(?:src|href)="(/[^"]+)"', html)
    assert len(files) >= 2
    for file in files:
        assert client.get(file).status_code == 200


def test_reading_a_log_ignores_a_half_written_line(cluster, tmp_path):
    first = Entry(1, "colour", "Teal")
    data = encode(first) + encode(Entry(2, "colour", "Blue"))[:-5]
    (tmp_path / "node1.log").write_bytes(data)
    assert cluster.entries(1) == [first]
    assert (tmp_path / "node1.log").read_bytes() == data  # left unchanged


def test_servers_stop_if_the_demo_itself_is_killed():
    port = random.randrange(20_000, 40_000)
    demo = subprocess.Popen(
        [sys.executable, str(DEMO_FILE), "--port", str(port), "--no-browser"],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert "The demo is running" in demo.stdout.readline()
        assert not any(port_is_free(port + node) for node in NODES)
    finally:
        demo.kill()
        demo.wait()
        demo.stdout.close()
    eventually(lambda: all(port_is_free(port + node) for node in NODES))
