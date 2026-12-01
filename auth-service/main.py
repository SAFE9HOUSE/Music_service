from fastapi import FastAPI

app = FastAPI(title="auth-service")

@app.get("/health")
async def health():
    return {"status": "success", "data": {"service": "auth"}, "error": None, "content": None}