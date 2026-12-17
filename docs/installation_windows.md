# Installation – Windows 10/11

> The Windows scripts (`setup_windows.ps1`, `run_windows.bat`) are provided and reviewed but were **not
> executed on Windows** during development (the development machine is macOS). The Python code uses
> `pathlib` throughout and has no POSIX-only dependencies.

## 1. Requirements
Same as Linux (see `installation_linux.md`): Python 3.11+, 4 GB RAM (1.34 GB measured peak), 2 GB disk,
optional PostgreSQL 14+ with PostGIS 3.

## 2. Python
Install Python 3.12 from <https://www.python.org/downloads/windows/> and tick **Add python.exe to PATH**
(the `py` launcher is also supported).

## 3. Install the project
In PowerShell, in the project folder:

```powershell
powershell -ExecutionPolicy Bypass -File setup_windows.ps1
# with test and notebook tools:
powershell -ExecutionPolicy Bypass -File setup_windows.ps1 -Dev
```

Manual equivalent:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\.venv\Scripts\python.exe scripts\verify_installation.py
```

## 4. PostgreSQL + PostGIS
1. Install PostgreSQL from <https://www.postgresql.org/download/windows/> (EDB installer).
2. At the end of the installer, open **Stack Builder** → *Spatial Extensions* → **PostGIS** bundle.
3. Create a user/database (pgAdmin or `psql`), put the connection in `.env`.
4. `run_windows.bat init-db`

## 5. Run

```bat
run_windows.bat pipeline           REM add --no-db without a database
run_windows.bat dashboard          REM http://localhost:8501
run_windows.bat test
```

## 6. Notes
- Long paths: keep the project in a short path (e.g. `C:\GeoData-Pipeline`) to stay below the 260-character
  limit in some tools.
- If PowerShell blocks scripts, use `-ExecutionPolicy Bypass` as shown (applies to that command only).
- Antivirus scanning can slow the first `pip install` considerably.
