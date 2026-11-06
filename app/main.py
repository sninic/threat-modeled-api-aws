# app/main.py

from fastapi import FastAPI, status
from app.db import init_db
from app.auth.routes import router as auth_router
from app.admin.routes import router as admin_router
from app.proxy.routes import router as proxy_router

app = FastAPI()

@app.on_event("startup")
def startup():
    init_db()

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(proxy_router)

@app.get("/health", status_code=status.HTTP_200_OK)
async def health_check():
    return {"status": "healthy"}