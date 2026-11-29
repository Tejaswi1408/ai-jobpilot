import os
from tempfile import TemporaryDirectory
from pathlib import Path

_workspace = TemporaryDirectory()
os.environ["DATABASE_URL"] = "sqlite:///" + (Path(_workspace.name) / "test.db").as_posix()


def pytest_sessionfinish():
    from backend.db import engine
    engine.dispose()
    _workspace.cleanup()
