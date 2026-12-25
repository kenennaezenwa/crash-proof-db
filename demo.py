"""Run the live demo: python demo.py"""

import argparse
import tempfile
import webbrowser
from pathlib import Path
from threading import Lock

import httpx2
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from cluster import NODES, Cluster
from main import NOT_CONFIRMED
from server import HOST, LEADER, claim_port

PAGE_DIR = Path(__file__).with_name("static")
KEY = "colour"
COLOURS = ["Coral", "Amber", "Green", "Teal", "Blue", "Plum"]
NAMES = {1: "Leader", 2: "Follower A", 3: "Follower B"}
IN_A_SENTENCE = {1: "leader", 2: "follower A", 3: "follower B"}
ENTRIES_SHOWN = 6


class ColourRequest(BaseModel):
    colour: str


class Demo:
    """Talks to the real leader and reports what is really on each disk."""

    def __init__(self, cluster: Cluster) -> None:
        self._cluster = cluster
        self._save_lock = Lock()  # one save at a time, so we know its log index
        self._leader = httpx2.Client(
            base_url=f"http://{HOST}:{cluster.port(LEADER)}",
            timeout=5,  # longer than the leader's own 3-second wait
            trust_env=False,
            limits=httpx2.Limits(max_keepalive_connections=0),
        )

    def state(self) -> dict:
        servers = []
        for node in NODES:
            entries = self._cluster.entries(node)
            servers.append(
                {
                    "node": node,
                    "name": NAMES[node],
                    "status": self._cluster.status(node),
                    "pid": self._cluster.pid(node),
                    "last_index": len(entries),
                    "entries": [
                        {"index": entry.index, "colour": entry.value}
                        for entry in entries[-ENTRIES_SHOWN:]
                    ],
                }
            )
        return {"colours": COLOURS, "servers": servers, "read": self._read()}

    def _read(self) -> dict:
        """Ask the leader for the colour, as any client would."""
        status = self._cluster.status(LEADER)
        if status == "stopped":
            return paused("The leader is down.")
        if status == "starting":
            return paused("The leader is starting.")
        try:
            response = self._leader.get(f"/keys/{KEY}")
        except httpx2.TransportError:
            return paused("The leader did not answer.")
        if response.status_code == 200:
            return {"status": "ok", "colour": response.json()["value"]}
        if response.status_code == 404:
            return {"status": "empty"}
        return paused("The leader has restarted and is waiting for a follower.")

    def save(self, colour: str) -> dict:
        with self._save_lock:
            if self._cluster.status(LEADER) != "running":
                return not_saved("The leader is down, so nothing was saved.")

            index = len(self._cluster.entries(LEADER)) + 1
            try:
                response = self._leader.put(f"/keys/{KEY}", json={"value": colour})
            except httpx2.ConnectError:
                return not_saved("The leader is down, so nothing was saved.")
            except httpx2.TransportError:
                response = None  # the leader died before it could answer

            on_disk = [n for n in NODES if len(self._cluster.entries(n)) >= index]

        if response is None or response.status_code not in (200, 503):
            outcome = "unknown"
            reason = "The leader stopped before it could answer. "
            reason += f"{describe(on_disk)} The save may still be confirmed later."
        elif response.status_code == 200:
            outcome = "confirmed"
            reason = f"{describe(on_disk)} It needed two of the three."
        elif response.json()["detail"] == NOT_CONFIRMED:
            outcome = "not_confirmed"
            reason = "No follower answered within 3 seconds. "
            reason += f"{describe(on_disk)} It needs two of the three, "
            reason += "so it will be confirmed if a follower comes back."
        else:
            return not_saved(
                "The leader has restarted and is waiting for a follower, "
                "so nothing was saved."
            )
        return {
            "outcome": outcome,
            "reason": reason,
            "index": index if on_disk else None,
            "on_disk": on_disk,
        }


def paused(reason: str) -> dict:
    return {"status": "paused", "reason": reason}


def not_saved(reason: str) -> dict:
    return {"outcome": "not_saved", "reason": reason, "index": None, "on_disk": []}


def describe(nodes: list[int]) -> str:
    names = [IN_A_SENTENCE[node] for node in nodes]
    if not names:
        return "No server has it on disk."
    if len(names) == 1:
        return f"Only the {names[0]} has it on disk."
    if len(names) == len(NODES):
        return "All three servers have it on disk."
    return f"The {names[0]} and {names[1]} have it on disk."


def create_demo_app(cluster: Cluster) -> FastAPI:
    app = FastAPI()
    demo = Demo(cluster)

    @app.get("/api/state")
    def state() -> dict:
        return demo.state()

    @app.post("/api/save")
    def save(body: ColourRequest) -> dict:
        if body.colour not in COLOURS:
            raise HTTPException(status_code=422, detail="Pick one of the set colours")
        return demo.save(body.colour)

    @app.post("/api/servers/{node}/kill")
    def kill(node: int) -> dict:
        check_node(node)
        cluster.kill(node)
        return {"status": cluster.status(node)}

    @app.post("/api/servers/{node}/start")
    def start(node: int) -> dict:
        check_node(node)
        cluster.start(node)
        return {"status": cluster.status(node)}

    app.mount("/", StaticFiles(directory=PAGE_DIR, html=True))
    return app


def check_node(node: int) -> None:
    if node not in NODES:
        raise HTTPException(status_code=404, detail="No such server")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8100, help="the page's port")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    # The page uses this port, and the servers use the next three.
    try:
        sock = claim_port(args.port)
    except OSError:
        parser.error(f"Port {args.port} is in use. Is the demo already running?")

    # Each run starts empty, in a temporary folder that is removed at the end.
    with tempfile.TemporaryDirectory(
        prefix="crash-proof-db-", ignore_cleanup_errors=True
    ) as folder:
        cluster = Cluster(Path(folder), base_port=args.port)
        try:
            for node in NODES:
                cluster.start(node)
            cluster.wait_until_running()

            sock.listen()  # so the browser can connect as soon as it opens
            url = f"http://{HOST}:{args.port}"
            print(f"The demo is running at {url}. Press Ctrl+C to stop it.", flush=True)
            if not args.no_browser:
                webbrowser.open(url)
            config = uvicorn.Config(create_demo_app(cluster), log_level="warning")
            uvicorn.Server(config).run(sockets=[sock])
        except KeyboardInterrupt:
            pass
        finally:
            cluster.kill_all()


if __name__ == "__main__":
    main()
