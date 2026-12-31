"""Serve the built console with SPA deep links on the API's origin."""
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles


class ConsoleFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            normalized = path.replace("\\", "/")
            if error.status_code != 404 or normalized.startswith(("v1/", "api/", "assets/")) or Path(path).suffix:
                raise
            return await super().get_response("index.html", scope)


def mount_console(app: FastAPI, directory: Path) -> None:
    if not (directory / "index.html").is_file():
        raise ValueError("CONSOLE_DIST must contain the built console index.html")
    app.mount("/", ConsoleFiles(directory=directory, html=True), name="console")
