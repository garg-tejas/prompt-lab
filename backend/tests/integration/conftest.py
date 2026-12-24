"""Real PostgreSQL and Redis. Skipped unless both URLs are set; CI always sets them.

    TEST_DATABASE_URL=postgresql+asyncpg://user:pass@localhost:5432/promptlab_test
    TEST_REDIS_URL=redis://localhost:6379/15

The database is dropped and rebuilt through the migrations, so point it at a throwaway one.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

BACKEND = Path(__file__).parents[2]
DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
REDIS_URL = os.environ.get("TEST_REDIS_URL")
LEASE_SECONDS = 3


def pytest_collection_modifyitems(items):
    if DATABASE_URL and REDIS_URL:
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL and TEST_REDIS_URL are not set")
    for item in items:
        if "tests/integration" in item.path.as_posix():
            item.add_marker(skip)


@pytest.fixture(scope="session")
def service_env():
    return {
        **os.environ, "DATABASE_URL": DATABASE_URL or "", "REDIS_URL": REDIS_URL or "",
        "ENVIRONMENT": "development", "EVAL_LEASE_SECONDS": str(LEASE_SECONDS),
    }


@pytest.fixture
def alembic(service_env):
    def run(*args):
        return subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=BACKEND, env=service_env, capture_output=True, text=True,
        )

    return run


@pytest_asyncio.fixture
async def engine(alembic):
    engine = create_async_engine(DATABASE_URL)
    async with engine.begin() as conn:
        await conn.execute(text("DROP SCHEMA public CASCADE"))
        await conn.execute(text("CREATE SCHEMA public"))
    result = alembic("upgrade", "head")
    assert result.returncode == 0, result.stderr
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def sessions(engine):
    return async_sessionmaker(engine, expire_on_commit=False, autoflush=False)


@pytest.fixture
def stub_llm():
    """An OpenAI-compatible server whose target model takes half a second per answer."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if body["model"] == "judge":
                content = json.dumps({"verdicts": [{"statement": "s", "pass": True}], "explanation": ""})
            else:
                time.sleep(0.5)
                content = "an answer"
            reply = json.dumps({
                "id": "x", "object": "chat.completion", "created": 0, "model": body["model"],
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": content}}],
                "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            }).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *_):
            return None

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1"
    server.shutdown()


class Worker:
    def __init__(self, env, log):
        self.log = log
        self.process = subprocess.Popen(
            [sys.executable, "-m", "celery", "-A", "app.tasks.celery_app", "worker",
             "--concurrency", "2", "--loglevel", "info"],
            cwd=BACKEND, env=env, stdout=log.open("w"), stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        deadline = time.time() + 30
        while "ready." not in log.read_text():
            assert time.time() < deadline, log.read_text()
            time.sleep(0.2)

    def kill_children(self):
        """SIGKILL every pool process, as the kernel's OOM killer would."""
        found = subprocess.run(
            ["pgrep", "-P", str(self.process.pid)], capture_output=True, text=True
        ).stdout.split()
        assert found
        for pid in found:
            os.kill(int(pid), signal.SIGKILL)

    def stop(self):
        os.killpg(self.process.pid, signal.SIGKILL)
        self.process.wait()


@pytest.fixture
def worker(service_env, engine, tmp_path):
    import redis

    client = redis.from_url(REDIS_URL)
    client.flushdb()
    client.close()
    worker = Worker(service_env, tmp_path / "worker.log")
    yield worker
    worker.stop()
