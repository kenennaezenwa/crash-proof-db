from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from follower import Follower, MissingEntriesError
from leader import Leader, NotConfirmedError, NotReadyError
from log import Entry

NOT_CONFIRMED = "Not confirmed. It may still be saved later."


class SaveRequest(BaseModel):
    # The limit keeps a batch of entries small enough to send in one request.
    value: str = Field(max_length=65_536)


class ReplicateRequest(BaseModel):
    entries: list[Entry]


def create_leader_app(leader: Leader) -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        leader.start()
        yield
        leader.stop()

    app = FastAPI(lifespan=lifespan)

    @app.put("/keys/{key}")
    def save_value(key: str, body: SaveRequest) -> dict[str, str]:
        try:
            leader.save(key, body.value)
        except NotReadyError as error:
            raise HTTPException(status_code=503, detail=str(error))
        except NotConfirmedError:
            raise HTTPException(status_code=503, detail=NOT_CONFIRMED)
        return {"key": key, "value": body.value}

    @app.get("/keys/{key}")
    def read_value(key: str) -> dict[str, str]:
        try:
            value = leader.read(key)
        except NotReadyError as error:
            raise HTTPException(status_code=503, detail=str(error))
        except KeyError:
            raise HTTPException(status_code=404, detail="Key not found")
        return {"key": key, "value": value}

    return app


def create_follower_app(follower: Follower) -> FastAPI:
    app = FastAPI()

    @app.post("/replicate")
    def replicate(body: ReplicateRequest) -> dict[str, int]:
        try:
            return {"last_index": follower.receive(body.entries)}
        except MissingEntriesError:
            raise HTTPException(status_code=409, detail="Entries are missing")

    return app
