"""Run one server: python server.py 1 (the leader), 2 or 3 (the followers)."""

import argparse
import os
import socket
import sys
from pathlib import Path
from threading import Thread

import httpx2
import uvicorn

from follower import Follower
from leader import Leader, Send
from log import Entry, Log
from main import create_follower_app, create_leader_app

HOST = "127.0.0.1"
LEADER = 1
FOLLOWERS = [2, 3]


def http_sender(url: str) -> Send:
    # trust_env=False ignores proxy settings, since these are local servers.
    client = httpx2.Client(base_url=url, timeout=2.0, trust_env=False)

    def send(entries: list[Entry]) -> int:
        body = {"entries": [vars(entry) for entry in entries]}
        response = client.post("/replicate", json=body)
        response.raise_for_status()
        return response.json()["last_index"]

    return send


def claim_port(port: int) -> socket.socket:
    """Reserve a port, or raise OSError if another program is using it."""
    sock = socket.socket()
    try:
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((HOST, port))
    except OSError:
        sock.close()
        raise
    return sock


def stop_with_parent() -> None:
    """Exit when the program that started us does, however it ended."""
    # The parent holds the other end of our stdin, so this read ends when it dies.
    sys.stdin.buffer.read()
    os._exit(1)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=int, choices=[LEADER, *FOLLOWERS])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--base-port", type=int, default=8000)
    parser.add_argument("--stop-with-parent", action="store_true")
    args = parser.parse_args()

    # Claim the port before opening the log, so that starting the same server
    # twice fails here instead of having two programs write to one file.
    sock = claim_port(args.base_port + args.node)

    if args.stop_with_parent:
        Thread(target=stop_with_parent, daemon=True).start()

    log = Log(args.data_dir / f"node{args.node}.log")
    if args.node == LEADER:
        followers = {
            f"server {node}": http_sender(f"http://{HOST}:{args.base_port + node}")
            for node in FOLLOWERS
        }
        app = create_leader_app(Leader(log, followers))
    else:
        app = create_follower_app(Follower(log))

    config = uvicorn.Config(app, access_log=False)
    uvicorn.Server(config).run(sockets=[sock])


if __name__ == "__main__":
    main()
