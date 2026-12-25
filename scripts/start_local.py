"""Set up and run KnowFlow AI on one computer. On Windows, double-click ``start-knowflow.cmd``.

Safe to run again at any time. It never changes an existing ``.env`` file and never deletes data:

1. Uses the database from ``apps/api/.env`` if it answers. Otherwise it starts its own PostgreSQL
   in Docker (container ``knowflow-local-db``) on a free port.
2. Applies the migrations.
3. Checks the Gemini key. Without a working key the app runs in its labelled demo mode.
4. Starts the API, the worker and the web app, and opens the browser. Ctrl+C stops all three.

Values that differ from the ``.env`` files are passed to the processes as environment variables.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import IO
from urllib.parse import urlsplit

import psycopg
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
API, WORKER, WEB = ROOT / "apps" / "api", ROOT / "apps" / "worker", ROOT / "apps" / "web"
LOGS = ROOT / ".local-logs"
OUTBOX = ROOT / ".outbox"
WINDOWS = os.name == "nt"

CONTAINER = "knowflow-local-db"
VOLUME = "knowflow-local-data"
IMAGE = "pgvector/pgvector:pg16"
README_CONTAINER = "knowflow-db"  # the container from the manual steps in the README
DOCKER_DESKTOP = Path(r"C:\Program Files\Docker\Docker\Docker Desktop.exe")

# The worker must use the same AI settings as the API.
SHARED_AI_SETTINGS = ("AI_PROVIDER", "GEMINI_API_KEY", "GEMINI_EMBEDDING_MODEL", "EMBEDDING_DIMENSIONS")


class StartError(Exception):
    """Something the person has to fix. The message says what."""


def say(message: str) -> None:
    print(message, flush=True)


# -------------------------------------------------------------------- database
def connection_error(url: str) -> str | None:
    """Why the database cannot be used, or None if it works."""
    try:
        with psycopg.connect(url, connect_timeout=4) as connection:
            found = connection.execute(
                "SELECT 1 FROM pg_available_extensions WHERE name = 'vector'"
            ).fetchone()
        return None if found else "pgvector is not installed there"
    except psycopg.Error as exc:
        if "password authentication failed" in str(exc):
            return "it refused the user name or password"
        if "does not exist" in str(exc):
            return "the database does not exist"
        return "it did not answer"


def wait_for_database(url: str, seconds: int) -> bool:
    deadline = time.monotonic() + seconds
    while connection_error(url) is not None:
        if time.monotonic() > deadline:
            return False
        time.sleep(1)
    return True


def docker(*arguments: str, timeout: int = 60) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603
            ["docker", *arguments],  # noqa: S607
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(arguments, 1, "", "Docker did not answer in time.")


def ensure_docker() -> None:
    if shutil.which("docker") is None:
        raise StartError("Docker is not installed. Install Docker Desktop, start it, and run this again.")
    if docker("info").returncode == 0:
        return
    if DOCKER_DESKTOP.exists():
        say("  Starting Docker Desktop. This can take a minute or two...")
        subprocess.Popen([str(DOCKER_DESKTOP)])  # noqa: S603
        deadline = time.monotonic() + 180
        while time.monotonic() < deadline:
            if docker("info").returncode == 0:
                return
            time.sleep(3)
    raise StartError(
        "Docker is not running. Start Docker Desktop, wait until it is ready, and run this again."
    )


def container_exists(name: str) -> bool:
    return docker("container", "inspect", name).returncode == 0


def own_database() -> str:
    """The URL of this script's own container, which is created on first use."""
    if container_exists(CONTAINER):
        started = docker("start", CONTAINER)
    else:
        port = free_port(5440)
        say("  Creating a database in Docker (the first time can include a download)...")
        started = docker(
            "run", "-d", "--name", CONTAINER, "-p", f"127.0.0.1:{port}:5432",
            "-e", "POSTGRES_PASSWORD=postgres", "-e", "POSTGRES_DB=knowflow",
            "-v", f"{VOLUME}:/var/lib/postgresql/data", IMAGE,
            timeout=900,
        )  # fmt: skip
    if started.returncode != 0:
        raise StartError(f"Docker could not start the database:\n{started.stderr.strip()}")
    address = docker("port", CONTAINER, "5432/tcp").stdout.split()
    if not address:
        raise StartError(f"The database container has no port. See: docker logs {CONTAINER}")
    url = f"postgresql://postgres:postgres@127.0.0.1:{address[0].rpartition(':')[2]}/knowflow"
    if not wait_for_database(url, 90):
        raise StartError(f"The database did not become ready. See: docker logs {CONTAINER}")
    return url


def find_database(configured: str | None) -> str:
    if configured:
        problem = connection_error(configured)
        if problem is None:
            return configured
        host = urlsplit(configured).hostname
        if host not in ("localhost", "127.0.0.1", "::1"):
            raise StartError(f"The database in apps/api/.env ({host}) cannot be used: {problem}.")
        say(f"  The database in apps/api/.env cannot be used: {problem}.")
    ensure_docker()
    # After a restart of the computer the container from the README is stopped, and may hold data.
    if (
        configured
        and not container_exists(CONTAINER)
        and docker("start", README_CONTAINER).returncode == 0
        and wait_for_database(configured, 15)
    ):
        return configured
    say("  Using a separate database in Docker instead.")
    return own_database()


# -------------------------------------------------------------------- settings
def ensure_env_file(folder: Path) -> dict[str, str]:
    target = folder / ".env"
    if not target.exists():
        shutil.copyfile(folder / ".env.example", target)
        say(f"  Created {target.relative_to(ROOT)}")
    return {key: value for key, value in dotenv_values(target).items() if value is not None}


def in_use(port: int) -> bool:
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=0.5):
                return True
        except OSError:
            continue
    return False


def free_port(first: int) -> int:
    for port in range(first, first + 20):
        if not in_use(port):
            return port
    raise StartError(f"No free port was found between {first} and {first + 19}.")


def choose_ai_provider(environment: dict[str, str]) -> str:
    """The configured provider, or ``mock`` when Gemini has no usable key."""
    if environment.get("AI_PROVIDER", "gemini") == "mock":
        say("  Demo mode is set in apps/api/.env.")
        return "mock"
    if not environment.get("GEMINI_API_KEY"):
        say("  No GEMINI_API_KEY in apps/api/.env, so the app starts in demo mode.")
        return "mock"
    check = subprocess.run(  # noqa: S603
        [sys.executable, str(Path(__file__).with_name("check_ai.py"))],
        cwd=API,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    reason = check.stdout.strip() or "the check could not run"
    if check.returncode == 0:
        say("  Gemini answered. Your key works.")
        return "gemini"
    if check.returncode == 3:
        say(f"  Gemini refused the request: {reason}.")
        say("  Check GEMINI_API_KEY in both .env files. The app starts in demo mode for now.")
        return "mock"
    say(f"  Gemini could not be checked: {reason}. The app uses it anyway.")
    return "gemini"


# -------------------------------------------------------------------- processes
def fetch(url: str) -> str | None:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:  # noqa: S310
            return str(response.read().decode("utf-8", "replace"))
    except (urllib.error.URLError, OSError):
        return None


class Services:
    def __init__(self) -> None:
        self.running: dict[str, tuple[subprocess.Popen[bytes], IO[bytes]]] = {}

    def start(self, name: str, command: list[str], cwd: Path, environment: dict[str, str]) -> None:
        log = (LOGS / f"{name}.log").open("wb")
        process = subprocess.Popen(  # noqa: S603
            command, cwd=cwd, env=environment, stdin=subprocess.DEVNULL, stdout=log, stderr=log
        )
        self.running[name] = (process, log)

    def check(self) -> None:
        for name, (process, _) in self.running.items():
            if process.poll() is not None:
                lines = (LOGS / f"{name}.log").read_text("utf-8", "replace").splitlines()[-15:]
                raise StartError(
                    f"The {name} stopped. Last lines of .local-logs/{name}.log:\n" + "\n".join(lines)
                )

    def wait_for(self, url: str, name: str) -> None:
        deadline = time.monotonic() + 90
        while fetch(url) is None:
            self.check()
            if time.monotonic() > deadline:
                raise StartError(f"The {name} did not start in time. See .local-logs/{name}.log")
            time.sleep(0.5)

    def stop(self) -> None:
        for process, _ in self.running.values():
            if process.poll() is None:
                if WINDOWS:  # also ends the child processes of the virtual environment's launcher
                    subprocess.run(  # noqa: S603
                        ["taskkill", "/PID", str(process.pid), "/T", "/F"],  # noqa: S607
                        capture_output=True,
                    )
                else:
                    process.terminate()
        for process, log in self.running.values():
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
            log.close()


def show_new_emails(seen: set[Path]) -> None:
    """Local emails are files. Show their links, so that nobody has to open the files."""
    for path in sorted(set(OUTBOX.glob("*.json")) - seen):
        seen.add(path)
        try:
            message = json.loads(path.read_text("utf-8"))
        except (OSError, ValueError):
            continue
        say(f"\nEmail to {message.get('to')}: {message.get('subject')}")
        for word in str(message.get("text", "")).split():
            if word.startswith("http"):
                say(f"  {word}")


def run() -> None:
    LOGS.mkdir(exist_ok=True)
    say("[1/5] Settings")
    api_file = ensure_env_file(API)
    ensure_env_file(WORKER)
    if "<title>KnowFlow" in (fetch("http://localhost:5173") or ""):
        say("KnowFlow AI is already running at http://localhost:5173")
        webbrowser.open("http://localhost:5173")
        return

    say("[2/5] Database")
    database = find_database(api_file.get("DATABASE_URL"))
    say(f"  Connected on port {urlsplit(database).port or 5432}.")

    api_port, web_port = free_port(8000), free_port(5173)
    web_url = f"http://localhost:{web_port}"
    environment = {
        **os.environ,
        **{key: api_file[key] for key in SHARED_AI_SETTINGS if api_file.get(key)},
        "DATABASE_URL": database,
        "WEB_APP_URL": web_url,
        "CORS_ORIGINS": web_url,
        "VITE_API_PROXY": f"http://127.0.0.1:{api_port}",
        "PYTHONUNBUFFERED": "1",
        "PYTHONUTF8": "1",
    }

    say("[3/5] Database tables")
    migration = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if migration.returncode != 0:
        lines = (migration.stdout + migration.stderr).strip().splitlines()[-12:]
        raise StartError("The database tables could not be created:\n" + "\n".join(lines))

    say("[4/5] AI provider")
    environment["AI_PROVIDER"] = choose_ai_provider(environment)

    say("[5/5] Starting the app")
    node = shutil.which("node")
    if node is None:
        raise StartError("Node.js is not installed. Install version 22 from https://nodejs.org")
    emails = set(OUTBOX.glob("*.json"))
    services = Services()
    try:
        api_command = ["-m", "uvicorn", "knowflow_api.main:create_app", "--factory", "--port", str(api_port)]
        services.start("api", [sys.executable, *api_command], API, environment)
        services.wait_for(f"http://127.0.0.1:{api_port}/api/health/ready", "api")
        services.start("worker", [sys.executable, "-m", "knowflow_worker"], WORKER, environment)
        vite = ROOT / "node_modules" / "vite" / "bin" / "vite.js"
        services.start("web", [node, str(vite), "--port", str(web_port)], WEB, environment)
        services.wait_for(web_url, "web")
        services.check()
        say(f"\nKnowFlow AI is running: {web_url}")
        say("Create an account there, then choose 'Open the demo workspace'.")
        say("Links from emails appear in this window. Keep it open. Press Ctrl+C to stop the app.")
        webbrowser.open(web_url)
        while True:
            services.check()
            show_new_emails(emails)
            time.sleep(2)
    finally:
        services.stop()


def main() -> int:
    try:
        run()
    except StartError as exc:
        say(f"\nPROBLEM: {exc}")
        return 1
    except KeyboardInterrupt:
        say("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
