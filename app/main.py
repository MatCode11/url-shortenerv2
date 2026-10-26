from fastapi import FastAPI

app = FastAPI(title="PyApi URL Shortener")


@app.get("/health")
def health():
    return {"status": "ok"}
