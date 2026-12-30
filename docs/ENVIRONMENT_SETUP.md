# RoadSync — Cross-Platform Environment Setup

This guide documents the reproducible Python and PostgreSQL 16 development environment for **RoadSync** across macOS (Apple Silicon) and Windows x64.

---

## A. Approved Versions & Dependencies

| Component | Approved Version | Notes |
|---|---|---|
| Python | `3.14.11` | Standard **GIL-enabled** CPython (`python.org` official installer). Approved deviation from baseline `3.13.18` for cross-platform installer and dependency compatibility (the frozen baseline file remains unchanged). |
| Django | `6.1.4` | Web framework (`requirements.txt`) |
| PostgreSQL | Major `16` (`16.16` verified on Mac) | Database server (`POSTGRES_PORT` is configurable per machine) |
| `psycopg[binary]` | `3.3.11` | PostgreSQL adapter (`requirements.txt`) |
| NumPy | `2.6.0` | Numerical computation (`requirements.txt`) |
| Matplotlib | `3.11.2` | Visualization (`requirements.txt`) |

Expected pinned transitive dependencies in `requirements.lock.txt` include:
- `asgiref==3.14.0`
- `sqlparse==0.6.1`
- `tzdata==2026.6`
- `pillow==13.0.0` (installed as a Matplotlib dependency; does not authorize image-upload features)

All team members install from the shared `requirements.lock.txt` generated on macOS.

---

## B. macOS (Apple Silicon) Setup

### 1. Install Official Python 3.14.11
Install the official `python.org` macOS package (`python-3.14.11-macos11.pkg`). Do **not** use the free-threaded `python3.14t` build or Anaconda Python.

Verify the interpreter version is **exact** (`3.14.11`), native `arm64`, and GIL-enabled:

```bash
uname -m
sysctl -n sysctl.proc_translated
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14 -c \
  "import sys, platform; assert platform.python_version() == '3.14.11', sys.version; print(platform.python_version(), platform.machine(), sys._is_gil_enabled())"
```

Expected: `arm64`, `0` (not Rosetta), and `3.14.11 arm64 True`.

### 2. Create `.venv` and Install from `requirements.lock.txt`
Run commands using the explicit virtual-environment interpreter (shell activation is optional):

```bash
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.lock.txt
```

*(Note: `pip install --upgrade pip` is optional/acceptable; the resulting `pip` version may differ between machines.)*

### 3. Verify Python Packages
```bash
.venv/bin/python --version
.venv/bin/python -m pip check
.venv/bin/python -c "import django, psycopg, numpy, matplotlib, PIL; matplotlib.use('Agg'); print(django.__version__, psycopg.__version__, numpy.__version__, matplotlib.__version__, PIL.__version__)"
```

### 4. Verify PostgreSQL 16
PostgreSQL major version **16** is required. Each developer's port may differ depending on local installations—`5434` is **not** a universal requirement.

On Bhavya's Mac, Homebrew PostgreSQL `16.16` runs on `127.0.0.1:5434` because ports `5432` and `5433` are occupied by separate PostgreSQL 18 installations. Use explicit binary paths and your configured port (`POSTGRES_PORT`, e.g. `5434`):

```bash
/opt/homebrew/opt/postgresql@16/bin/pg_isready -h 127.0.0.1 -p "${POSTGRES_PORT:-5434}"
/opt/homebrew/opt/postgresql@16/bin/psql -h 127.0.0.1 -p "${POSTGRES_PORT:-5434}" -d postgres -c "SELECT version(); SHOW port;"
```

*(Note: Local PostgreSQL authentication differs between installations. Homebrew PostgreSQL 16 uses local `trust` authentication by default, whereas other installations may require a password. Do not modify PostgreSQL server configuration or authentication settings.)*

---

## C. Windows x64 Setup (PowerShell)

> **Note:** These Windows x64 instructions are documentation for teammates (Hetav and Hetvi). Windows x64 wheel compatibility has been verified, but actual Windows execution has **not yet been tested** on teammates' machines.

Use `.venv\Scripts\python.exe` for all virtual-environment commands. You do **not** need to activate `.venv`, change PowerShell execution policies, or modify system-wide `PATH`.

### 1. Install Official Python 3.14.11 (Windows x64)
Download and run the official `python.org` 64-bit Windows installer: **`python-3.14.11-amd64.exe`** (standard GIL-enabled CPython, not free-threaded `3.14t`).

Verify the exact interpreter version (`3.14.11`—do not rely on `py -3.14` alone without checking the patch version):

```powershell
py -3.14 -c "import sys, platform; assert platform.python_version() == '3.14.11', sys.version; print(platform.python_version(), platform.machine(), sys._is_gil_enabled())"
```

### 2. Create `.venv` and Install from `requirements.lock.txt`
From the repository root in PowerShell:

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
```

*(The resulting `pip` version after upgrading may differ between machines.)*

### 3. Verify Packages and `pip check`
```powershell
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -c "import django, psycopg, numpy, matplotlib, PIL; matplotlib.use('Agg'); print(django.__version__, psycopg.__version__, numpy.__version__, matplotlib.__version__, PIL.__version__)"
```

### 4. PostgreSQL 16 Prerequisite and Verification
Install **PostgreSQL 16** using the official PostgreSQL 16 Windows installer. Choose a free port (commonly `5432` if no other PostgreSQL version is installed, or another port such as `5434` if needed) and set `POSTGRES_PORT` to match.

Check the service and TCP connection in PowerShell (set `$PostgresPort` to your configured port and adjust the `psql.exe` path if installed elsewhere):

```powershell
$PostgresPort = 5432 # Replace with your configured PostgreSQL 16 port
Test-NetConnection -ComputerName 127.0.0.1 -Port $PostgresPort
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -h 127.0.0.1 -p $PostgresPort -U postgres -d postgres -c "SELECT version(); SHOW port;"
```

*(Windows installations typically prompt for the `postgres` password configured during installation; do not assume an empty password works.)*

---

## D. Database and Role Setup (Documentation Only — For Skeleton Phase)

The SQL below is for a **fresh** local PostgreSQL 16 database setup: create a dedicated non-superuser role with `CREATEDB` permission (required so Django's test runner can create temporary test databases) and a database owned by that role.

Connect to PostgreSQL 16 as a superuser (do not assume every installation has identical roles):
- **macOS (Homebrew):** Homebrew creates the initial superuser using your macOS username (e.g., `$USER`), not `postgres`:
  `/opt/homebrew/opt/postgresql@16/bin/psql -h 127.0.0.1 -p 5434 -d postgres`
- **Windows:** Use `-U postgres` if that role exists:
  `& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -h 127.0.0.1 -p 5432 -U postgres -d postgres`

Then run:

```sql
CREATE ROLE roadsync_user WITH LOGIN PASSWORD 'replace-with-local-password' CREATEDB;
CREATE DATABASE roadsync OWNER roadsync_user;
```

- Replace `'replace-with-local-password'` with a local password of your choice.
- Do **not** grant `SUPERUSER` to `roadsync_user`.
- If `roadsync_user` or `roadsync` already exists on your machine, inspect the existing role/database (for example, check ownership and `CREATEDB` privileges) and adjust the setup appropriately rather than blindly rerunning `CREATE ROLE` or `CREATE DATABASE`.

---

## E. Environment Variables & Configuration Behavior

- Copy `.env.example` to `.env` for local development and replace the invalid `DJANGO_SECRET_KEY` placeholder (`INVALID-CHANGE-ME-GENERATE-LOCAL-SECRET-KEY`) before running Django.
- `config/settings.py` automatically loads `.env` using a standard-library UTF-8 (with optional BOM) loader without overriding already-exported shell variables.
- Generate a local `DJANGO_SECRET_KEY`:
  - **macOS:**
    ```bash
    .venv/bin/python -c "import secrets; print(secrets.token_urlsafe(50))"
    ```
  - **Windows:**
    ```powershell
    .venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(50))"
    ```
- Export the required variables in your shell before running commands:
  - **macOS (`zsh`/`bash`):**
    ```bash
    export DJANGO_SECRET_KEY="INVALID-CHANGE-ME-GENERATE-LOCAL-SECRET-KEY"
    export DJANGO_DEBUG="True"
    export DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1"
    export DJANGO_TIME_ZONE="Asia/Kolkata"
    export POSTGRES_DB="roadsync"
    export POSTGRES_USER="roadsync_user"
    export POSTGRES_PASSWORD="replace-with-local-password"
    export POSTGRES_HOST="127.0.0.1"
    # Replace 5434 if your PostgreSQL 16 server uses a different port.
    export POSTGRES_PORT="5434"
    ```
  - **Windows (PowerShell):**
    ```powershell
    $env:DJANGO_SECRET_KEY = "INVALID-CHANGE-ME-GENERATE-LOCAL-SECRET-KEY"
    $env:DJANGO_DEBUG = "True"
    $env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1"
    $env:DJANGO_TIME_ZONE = "Asia/Kolkata"
    $env:POSTGRES_DB = "roadsync"
    $env:POSTGRES_USER = "roadsync_user"
    $env:POSTGRES_PASSWORD = "replace-with-local-password"
    $env:POSTGRES_HOST = "127.0.0.1"
    # Replace 5432 if your PostgreSQL 16 server uses a different port.
    $env:POSTGRES_PORT = "5432"
    ```
- **Enforced in `config/settings.py`:**
  - `DEBUG` defaults to `False`.
  - Empty or placeholder `SECRET_KEY` values (such as `INVALID-CHANGE-ME-GENERATE-LOCAL-SECRET-KEY` or `replace-with-local-secret-key`) are rejected with `ImproperlyConfigured`.
  - `POSTGRES_*` variables are consumed consistently for the PostgreSQL backend (defaulting `POSTGRES_PORT` to `5432` when unset).

---

## F. Shared Lock-File Policy

- `requirements.txt` lists **direct dependencies only** (`Django`, `psycopg[binary]`, `numpy`, `matplotlib`).
- `requirements.lock.txt` captures the **complete resolved environment** (including transitive dependencies) generated from the verified macOS `.venv`.
- All developers must install from `requirements.lock.txt`.
- Teammates must **not** independently regenerate or edit `requirements.lock.txt`.
- Any dependency addition or version change requires team agreement and a reviewed lock-file regeneration by the designated maintainer (Bhavya).

---

## G. Security & Maintenance Notes

- **Never commit `.env`**, `media/` uploads, or real credentials, passwords, or secret keys.
- `.env.example` must contain **safe placeholder values only**.
- Keep Python and dependencies updated only through reviewed, team-coordinated changes—do not run unapproved package upgrades.

---

## H. Django Project Skeleton (Phase 3 — PR A)

### 1. Project Layout
- `config/` — Django project package (`settings.py`, `urls.py`, `wsgi.py`, `asgi.py`) and root `manage.py`.
- Nine root-level Django apps (no `apps/` parent directory): `audit`, `accounts`, `roads`, `works`, `coordination`, `notifications`, `complaints_public`, `protection`, `reports`.
- `django.contrib.admin` is excluded; `core/` remains framework-independent pure Python.

### 2. Environment Loading & System Checks
- `config/settings.py` includes a standard-library `.env` loader that reads `.env` (if present) without overriding already-exported shell variables.
- Export a valid non-placeholder `DJANGO_SECRET_KEY` (or set it in `.env`) before running Django commands; `settings.py` rejects empty or placeholder keys and defaults `DEBUG` to `False`.
- Run Django system checks and start the development server using the explicit `.venv` interpreter:
  - **macOS:**
    ```bash
    .venv/bin/python manage.py check
    .venv/bin/python manage.py runserver
    ```
  - **Windows (PowerShell):**
    ```powershell
    .venv\Scripts\python.exe manage.py check
    .venv\Scripts\python.exe manage.py runserver
    ```

### 3. Custom User Model, Migrations & Cross-App Notification Rule
- The custom user model (`AUTH_USER_MODEL = "accounts.User"`), `Department` model, and initial `accounts` migration (`accounts.0001_initial`) are implemented in **Phase 3B** (the old PR A restriction against running `migrate` no longer applies).
- Refer to **Section I** below for migration inspection, migration execution, and initial administrator setup instructions.
- **Notification dependency rule:** `works` and `coordination` must avoid circular imports when calling `notifications.notify`—use lazy imports inside service functions or dependency injection.

---

## I. Custom User Model, Migrations & Initial Admin (Phase 3B)

- **Custom user model:** `AUTH_USER_MODEL = "accounts.User"` (`accounts.0001_initial`).
- **Check migration history before migrating:**
  - macOS: `.venv/bin/python manage.py showmigrations`
  - Windows: `.venv\Scripts\python.exe manage.py showmigrations`
  - *(Note: If built-in Django migrations were previously applied on a database, they may leave unused `auth_user` tables, which does not automatically require a database reset because `django.contrib.admin` is not installed. Do not run destructive database resets.)*
- **Apply migrations:**
  - macOS: `.venv/bin/python manage.py migrate`
  - Windows: `.venv\Scripts\python.exe manage.py migrate`
- **Create the initial administrator (`bootstrap_admin`):**
  - macOS: `.venv/bin/python manage.py bootstrap_admin --username <admin_username>`
  - Windows: `.venv\Scripts\python.exe manage.py bootstrap_admin --username <admin_username>`
  - Username may also be set via `ROADSYNC_BOOTSTRAP_ADMIN_USERNAME`.
  - Password is entered via the interactive double prompt or `ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD`. **Never** pass the password as a command-line argument.
  - Remove `ROADSYNC_BOOTSTRAP_ADMIN_PASSWORD` from your shell/environment immediately after the initial administrator is created.
- **Recover administrator access (`recover_admin`):**
  - Permitted **only** when no active `ADMIN` user exists (refuses if any active `ADMIN` exists; never modifies or deletes existing inactive `ADMIN` accounts).
  - macOS: `.venv/bin/python manage.py recover_admin --username <admin_username>`
  - Windows: `.venv\Scripts\python.exe manage.py recover_admin --username <admin_username>`
  - Username may also be set via `ROADSYNC_RECOVER_ADMIN_USERNAME`; password uses `ROADSYNC_RECOVER_ADMIN_PASSWORD` or the interactive double prompt (never pass password as a CLI argument, and remove `ROADSYNC_RECOVER_ADMIN_PASSWORD` afterward).
