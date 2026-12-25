from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from store import Store

app = FastAPI()
store = Store()


class SaveRequest(BaseModel):
    value: str


@app.put("/keys/{key}")
def save_value(key: str, body: SaveRequest) -> dict[str, str]:
    store.set(key, body.value)
    return {"key": key, "value": body.value}


@app.get("/keys/{key}")
def read_value(key: str) -> dict[str, str]:
    try:
        value = store.get(key)
    except KeyError:
        raise HTTPException(status_code=404, detail="Key not found")
    return {"key": key, "value": value}
