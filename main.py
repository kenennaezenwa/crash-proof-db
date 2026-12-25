from pathlib import Path
from threading import Lock

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from log import Entry, Log
from store import Store


class SaveRequest(BaseModel):
    value: str


def create_app(log_path: Path) -> FastAPI:
    app = FastAPI()
    log = Log(log_path)
    store = Store()
    lock = Lock()  # keeps the log and the store in the same order

    # Rebuild memory by repeating every save in the log.
    for entry in log.entries:
        store.set(entry.key, entry.value)

    @app.put("/keys/{key}")
    def save_value(key: str, body: SaveRequest) -> dict[str, str]:
        with lock:
            log.append([Entry(log.last_index + 1, key, body.value)])  # disk first
            store.set(key, body.value)  # then memory
        return {"key": key, "value": body.value}

    @app.get("/keys/{key}")
    def read_value(key: str) -> dict[str, str]:
        try:
            value = store.get(key)
        except KeyError:
            raise HTTPException(status_code=404, detail="Key not found")
        return {"key": key, "value": value}

    return app
