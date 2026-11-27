from fastapi import FastAPI

app = FastAPI(title="Clipsmith")


@app.get("/")
def read_root():
    return {"status": "ok", "service": "Clipsmith"}
