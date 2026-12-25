"""Run one server: python server.py 1 (the leader), 2 or 3 (the followers)."""

import argparse
import os
import socket
from pathlib import Path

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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("node", type=int, choices=[LEADER, *FOLLOWERS])
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--base-port", type=int, default=8000)
    args = parser.parse_args()

    # Claim the port before opening the log, so that starting the same server
    # twice fails here instead of having two programs write to one file.
    sock = socket.socket()
    if os.name != "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((HOST, args.base_port + args.node))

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
