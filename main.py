from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI()

web = Path(__file__).parent / "front-demo" / "dist"
if (web / "index.html").is_file():
    app.mount("/assets", StaticFiles(directory=web / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def homepage():
        return FileResponse(web / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/hello")
def hello():
    return {"message": "Hello World"}

@app.get("/health")
def health():
    return {"status": "I amOK"}

@app.get("/add")
def add(a: int, b: int):
    return {"result": a + b}
