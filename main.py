from fastapi import FastAPI

app = FastAPI()

@app.get("/hello")
def hello():
    return {"message": "Hello World"}

@app.get("/health")
def health():
    return {"status": "I amOK"}

@app.get("/add")
def add(a: int, b: int):
    return {"result": a + b}
