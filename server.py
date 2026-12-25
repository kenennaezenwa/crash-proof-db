from pathlib import Path

import uvicorn

from main import create_app

if __name__ == "__main__":
    uvicorn.run(create_app(Path("data/server.log")), host="127.0.0.1", port=8001)
