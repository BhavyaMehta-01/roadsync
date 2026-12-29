# RoadSync — Cross-Platform Environment Setup

This guide documents the reproducible Python and PostgreSQL 16 development environment for **RoadSync** across macOS (Apple Silicon) and Windows x64.

---

## A. Approved Versions & Dependencies

| Component | Approved Version | Notes |
|---|---|---|
| Python | `3.14.11` | Standard **GIL-enabled** CPython (`python.org` official installer). Approved deviation from baseline `3.13.18` (baseline file remains unchanged). |
| Django | `6.1.4` | Web framework (`requirements.txt`) |
| PostgreSQL | Major `16` (`16.16` verified on Mac) | Database server on `127.0.0.1:5434` |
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

Verify the interpreter, native ARM64 architecture, and GIL status:

```bash
uname -m
sysctl -n sysctl.proc_translated
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14 -c \
  "import sys, platform; print(sys.version); print(platform.machine(), sys._is_gil_enabled())"
```

Expected: `arm64`, `0` (not Rosetta), `3.14.11`, `arm64 True`.

### 2. Create `.venv` and Install from `requirements.lock.txt`
Run commands using the explicit virtual-environment interpreter (shell activation is optional):

```bash
/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.lock.txt
```

If you prefer activating the shell environment: `source .venv/bin/activate`, though explicit `.venv/bin/python` commands are preferred.

### 3. Verify Python Packages
```bash
.venv/bin/python --version
.venv/bin/python -m pip check
.venv/bin/python -c "import django, psycopg, numpy, matplotlib, PIL; matplotlib.use('Agg'); print(django.__version__, psycopg.__version__, numpy.__version__, matplotlib.__version__, PIL.__version__)"
```

### 4. Verify PostgreSQL 16 on `127.0.0.1:5434`
RoadSync uses **Homebrew PostgreSQL 16.16 on `127.0.0.1:5434`** (not port `5432` or `5433`, which may be used by PostgreSQL 18 installations). Use explicit binary paths to avoid invoking PostgreSQL 18:

```bash
/opt/homebrew/opt/postgresql@16/bin/pg_isready -h 127.0.0.1 -p 5434
/opt/homebrew/opt/postgresql@16/bin/psql -h 127.0.0.1 -p 5434 -d postgres -c "SELECT version(); SHOW port;"
```

*(Note: Homebrew initializes local PostgreSQL 16 with `trust` authentication by default. Do not change authentication settings or modify PostgreSQL 18 installations.)*

### 5. Environment Variables
Copy `.env.example` to `.env` for local reference. Django does not automatically load `.env`; use shell environment variables during this phase (application-level `.env` loading will be added in the Django skeleton phase).

---

## C. Windows x64 Setup (PowerShell)

> **Note:** These Windows x64 instructions are documentation for teammates (Hetav and Hetvi). Windows x64 wheel compatibility has been verified, but actual Windows execution has **not** been tested on this Mac.

Use `.venv\Scripts\python.exe` for all virtual-environment commands. You do **not** need to activate `.venv` or change PowerShell execution policies, and you do **not** need to modify system-wide `PATH`.

### 1. Install Official Python 3.14.11 (Windows x64)
Download and run the official `python.org` Windows x64 installer for **Python 3.14.11** (standard GIL-enabled CPython, not free-threaded `3.14t`).

Verify the installation in PowerShell:

```powershell
py -3.14 -c "import sys, platform; print(sys.version); print(platform.machine(), sys._is_gil_enabled())"
```

### 2. Create `.venv` and Install from `requirements.lock.txt`
From the repository root in PowerShell:

```powershell
py -3.14 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.lock.txt
```

### 3. Verify Packages and `pip check`
```powershell
.venv\Scripts\python.exe --version
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -c "import django, psycopg, numpy, matplotlib, PIL; matplotlib.use('Agg'); print(django.__version__, psycopg.__version__, numpy.__version__, matplotlib.__version__, PIL.__version__)"
```

### 4. PostgreSQL 16 Prerequisite and Verification
Install **PostgreSQL 16** using the official PostgreSQL 16 Windows installer, configured on port **`5434`** to match the shared project convention (unless a documented local conflict requires an alternative).

Check the service and TCP connection on `127.0.0.1:5434` in PowerShell (adjust the PostgreSQL 16 `bin` path if installed elsewhere):

```powershell
Test-NetConnection -ComputerName 127.0.0.1 -Port 5434
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -h 127.0.0.1 -p 5434 -U postgres -d postgres -c "SELECT version(); SHOW port;"
```

### 5. Environment Variables
Copy `.env.example` to `.env` for local reference and set shell environment variables in PowerShell as needed during this phase. Never commit `.env`.

---

## D. Shared Lock-File Policy

- `requirements.txt` lists **direct dependencies only** (`Django`, `psycopg[binary]`, `numpy`, `matplotlib`).
- `requirements.lock.txt` captures the **complete resolved environment** (including transitive dependencies) generated from the verified macOS `.venv`.
- All developers must install from `requirements.lock.txt`.
- Teammates must **not** independently regenerate or edit `requirements.lock.txt`.
- Any dependency addition or version change requires team agreement and a reviewed lock-file regeneration by the designated maintainer (Bhavya).

---

## E. Security & Maintenance Notes

- **Never commit `.env`** or real credentials, passwords, or secret keys.
- `.env.example` must contain **safe placeholder values only**.
- Keep Python and dependencies updated only through reviewed, team-coordinated changes—do not run unapproved package upgrades.
- **Python 3.14 maintenance/security context:**
  - The official Python 3.14.9 changelog documents the Windows `mimetypes` security update and Expat `2.9.0` update.
  - Python 3.14.11 updates bundled Expat to `2.11.0`.
  - These notes document why `3.14.11` is the team's approved environment version; package updates alone do not guarantee complete security.
