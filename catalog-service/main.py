from fastapi import FastAPI

app = FastAPI(title="catalog-service")

@app.get("/health")
async def health():
    return {"status": "success", "data": {"service": "catalog"}, "error": None, "content": None}