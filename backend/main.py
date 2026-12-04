from contextlib import asynccontextmanager
from fastapi import FastAPI
from app.api.v1.router import api_router
from app.core.config import settings
from app.db.mongodb import(
    connect_to_mongodb,
    close_mongodb_connection,
)

@asynccontextmanager
async def lifespan(app: FastAPI):
    #Establish MongoDB Connection during startup
    await connect_to_mongodb()
    yield
    await close_mongodb_connection()
    
app = FastAPI(
    title=settings.APP_NAME,
    description="An original knowledge and =documentation respository API",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(api_router)

@app.get("/")
def root():
    return {
        "message": "Knowledge Mangement System API",
        "database": "MongoDB Atlas",
        "status": "running",
    }
