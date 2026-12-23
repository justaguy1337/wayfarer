import logging
import sqlite3

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

import auth
import database
from config import BASE_DIR, settings
from routers import chat, trips

# The API's own documentation pages stay hidden on an online copy.
app = FastAPI(title="AI Travel Planner", openapi_url=None if settings.require_login else "/openapi.json")

app.add_middleware(
    CORSMiddleware,
    # Only for development, where the page has its own port. Online, the page and the API share one address.
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
def on_startup():
    auth.check_config()
    database.init_db()


@app.exception_handler(sqlite3.Error)
def database_unavailable(_request: Request, exc: sqlite3.Error):
    logging.error("Database request failed", exc_info=exc)
    return JSONResponse(status_code=503, content={"detail": database.UNAVAILABLE_MESSAGE})


@app.get("/api/health")
def health():
    return {"status": "ok", "public": settings.public_access}


app.include_router(auth.router)
app.include_router(chat.router, dependencies=[Depends(auth.require_login)])
app.include_router(trips.router, dependencies=[Depends(auth.require_login)])

# The built web page, if there is one. Last, so it never hides an API address.
PAGE = BASE_DIR.parent / "frontend" / "dist"
if PAGE.is_dir():
    app.mount("/", StaticFiles(directory=PAGE, html=True))


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host=settings.host, port=settings.port, reload=True)
