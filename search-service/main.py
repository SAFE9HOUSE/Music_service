from fastapi import FastAPI

app = FastAPI(title="search-service")

@app.get("/health")
async def health():
    return {"status": "success", "data": {"service": "search"}, "error": None, "content": None}