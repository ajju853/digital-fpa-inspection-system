"""Production-hardening guards (infra items 2/4/6):

- Item 2: docker-compose.yml publishes ONLY web on loopback
  127.0.0.1:8080 (SEC-FPA-008; public HTTPS via docker-compose.tls.yml);
  api/db publish no host ports (api via the nginx /api/ reverse proxy). The local-debug
  override binds api to loopback only and is not auto-loaded by Compose.
- Item 6: backend/Dockerfile installs the pinned runtime-only lockfile;
  every requirements.txt package has an exact pin in it, all entries are
  exact pins, and dev deps (pytest/httpx) never ship in the image.
- Item 4: CI workflow triggers and installs the pinned lockfile.

Parsed with regex/text (no PyYAML in the backend env) — structural checks on
the exact files that ship.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins(path: pathlib.Path) -> dict:
    pins = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        assert "==" in line, f"{path.name}: not an exact pin: {line!r}"
        name, version = line.split("==", 1)
        assert version and not re.search(r"[<>~!*,\s]", version), line
        pins[_norm(name)] = version
    return pins


def _service_block(compose_text: str, service: str) -> str:
    """Return the indented block of one service from a compose file."""
    lines = compose_text.splitlines()
    start = None
    for i, line in enumerate(lines):
        if re.match(rf"^  {re.escape(service)}:\s*$", line):
            start = i
            break
    assert start is not None, f"service {service!r} not found in compose file"
    block = []
    for line in lines[start + 1:]:
        if line.strip() and not line.startswith("    "):
            break
        block.append(line)
    return "\n".join(block)


# ============================================================ Item 6: lockfile
def test_dockerfile_installs_pinned_runtime_lockfile_only():
    dockerfile = (BACKEND / "Dockerfile").read_text()
    assert "COPY requirements.runtime.lock.txt ." in dockerfile
    assert "pip install --no-cache-dir -r requirements.runtime.lock.txt" in dockerfile
    # Loose requirements must never be installed into the production image.
    assert "-r requirements.txt" not in dockerfile
    assert "-r requirements-dev.txt" not in dockerfile
    assert "-r requirements.lock.txt" not in dockerfile  # full lock has dev deps


def test_every_runtime_requirement_has_exact_pin_in_docker_lockfile():
    runtime_lock = _pins(BACKEND / "requirements.runtime.lock.txt")
    for line in (BACKEND / "requirements.txt").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name = re.match(r"([A-Za-z0-9_.-]+)", line).group(1)
        assert _norm(name) in runtime_lock, (
            f"{name} from requirements.txt has no exact pin in "
            "requirements.runtime.lock.txt (Dockerfile would miss/drift it)"
        )


def test_runtime_lockfile_has_no_dev_deps_and_matches_full_lock():
    runtime_lock = _pins(BACKEND / "requirements.runtime.lock.txt")
    full_lock = _pins(BACKEND / "requirements.lock.txt")
    for dev_dep in ("pytest", "httpx", "iniconfig", "pluggy", "pygments"):
        assert dev_dep not in runtime_lock, f"dev dep {dev_dep} in runtime image lockfile"
    # Runtime pins are a strict subset of the tested full lock, same versions.
    for name, version in runtime_lock.items():
        assert full_lock.get(name) == version, (
            f"{name}=={version} in runtime lock but {full_lock.get(name)} in full lock"
        )
    # psycopg[binary] extra must resolve to the binary wheel pin.
    assert "psycopg-binary" in runtime_lock


# ============================================================ Item 2: ports
def test_compose_publishes_only_web_loopback_8080():
    compose = (ROOT / "docker-compose.yml").read_text()
    api = _service_block(compose, "api")
    db = _service_block(compose, "db")
    web = _service_block(compose, "web")
    assert not re.search(r"^\s+ports:", api, re.M), "api must not publish host ports"
    assert not re.search(r"^\s+ports:", db, re.M), "db must not publish host ports"
    assert re.search(r'^\s+expose:\s*\n\s+- "8000"', api, re.M), "api expose: 8000 missing"
    # SEC-FPA-008: plain HTTP is loopback-only by default, behind a host
    # TLS proxy; the tls override is the only public 80/443 entry.
    assert '"127.0.0.1:${WEB_HTTP_PORT:-8080}:8080"' in web, \
        "web must publish loopback 127.0.0.1:8080 as sole entry"
    assert '"80:80"' not in compose and '"0.0.0.0' not in compose
    assert '"8000:8000"' not in compose and '"5173:80"' not in compose
    # Required production env is wired (fail-fast secrets + APP_ENV).
    assert "${POSTGRES_PASSWORD:?" in compose
    assert "${JWT_SECRET:?" in compose
    assert "APP_ENV: ${APP_ENV:-production}" in compose


def test_local_override_is_loopback_only_and_not_autoloaded():
    override = ROOT / "docker-compose.local.yml"
    assert override.exists()
    # Compose auto-loads docker-compose.override.yml — that name must not exist.
    assert not (ROOT / "docker-compose.override.yml").exists()
    text = override.read_text()
    assert '"127.0.0.1:8000:8000"' in text
    assert '"0.0.0.0' not in text  # no all-interfaces bind (mentions in comments aside)
    assert '"8000:8000"' not in text  # bare mapping would bind all interfaces


def test_nginx_proxies_api_internally():
    nginx = (ROOT / "web" / "nginx.conf").read_text()
    assert "location /api/" in nginx
    assert "proxy_pass http://api:8000;" in nginx


# ============================================================ Item 4: CI
def test_ci_workflow_triggers_and_lockfile_install():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text()
    assert "branches: [main, \"feat/**\"]" in ci
    assert re.search(r"^\s+pull_request:\s*$", ci, re.M)
    # Backend CI installs the pinned full lockfile (runtime + test deps).
    assert "pip install -r requirements.lock.txt" in ci
    assert "pip install -r requirements-dev.txt" not in ci
    # Docker job builds both images, validates compose, gates published ports.
    assert "docker build -t fpa-api:ci ./backend" in ci
    assert "docker build -t fpa-web:ci ./web" in ci
    assert "docker compose config -q" in ci
    assert "docker-compose.local.yml" in ci
    assert "Assert only web publishes a host port" in ci
