# Installation – Linux (and macOS)

Tested on: macOS 26 (Apple M5, Python 3.12.16, PostgreSQL 18 + PostGIS from Homebrew).
The Linux commands below follow the same steps; the GitHub Actions workflow (`.github/workflows/tests.yml`)
defines an Ubuntu run but **has not been executed** (the repository has not been pushed).

## 1. Requirements (measured on the Mount Isa region)

| Resource | Minimum | Measured |
|---|---|---|
| Python | 3.11 or newer | 3.12.16 |
| RAM | 4 GB | peak process memory 1.34 GB during a full run |
| Disk | 2 GB free | virtual environment 1.0 GB (with test/notebook tools), data 141 MB, outputs 12 MB |
| Network | for the first download only | ~150 MB downloaded; first run including download ≈ 6 min on the test connection |
| PostgreSQL + PostGIS | 14+ / 3.x (optional: everything except steps 08–09 works without) | PostgreSQL 18.7, PostGIS 3.7.0 |

No system GDAL is needed: the rasterio, pyogrio and pyproj wheels include GDAL and PROJ.

## 2. Install

```bash
cd GeoData-Pipeline
./setup_linux.sh          # creates .venv, installs requirements.txt, copies .env.example -> .env
./setup_linux.sh --dev    # optional: tests, linting, notebooks
```

Manual equivalent:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt        # or requirements-lock.txt for the exact tested versions
cp .env.example .env
.venv/bin/python scripts/verify_installation.py
```

## 3. Database (optional but recommended)

Ubuntu/Debian:

```bash
sudo apt install postgresql postgis
sudo -u postgres createuser --createdb geodata
sudo -u postgres psql -c "ALTER USER geodata PASSWORD 'choose-a-password';"
```

macOS (Homebrew):

```bash
brew install postgresql@18 postgis
brew services start postgresql@18
```

Put the connection in `.env` (`PGHOST`, `PGPORT`, `PGUSER`, `PGPASSWORD`, `PGDATABASE`, or
`GEODATA_DATABASE_URL`), then:

```bash
./run_linux.sh init-db     # creates database 'geodata', enables PostGIS, applies migrations
```

Creating the PostGIS extension needs a superuser or a user allowed to create extensions; if
`init-db` reports a permission error, run once as a superuser: `psql -d geodata -c "CREATE EXTENSION postgis;"`.

## 4. Run

```bash
./run_linux.sh download            # optional: fetch data now (the pipeline also does this)
./run_linux.sh pipeline            # full 12-step run; add --no-db if you have no database
./run_linux.sh dashboard           # http://localhost:8501
./run_linux.sh test                # test suite
```

## 5. Docker (alternative)

```bash
cp .env.example .env               # set POSTGRES_PASSWORD and PGPASSWORD to the same value
docker compose up -d --build
docker compose run --rm app python scripts/initialize_database.py
docker compose run --rm app python scripts/run_pipeline.py
```

The Docker files were written to the specification in this repository but **could not be built or run
on the development machine (Docker is not installed there)** – treat them as untested.

## 6. Offline use

After one successful run, `./run_linux.sh pipeline --offline` uses only the cached raw files and the
dashboard needs no network (map background tiles are fetched from OpenStreetMap when online; layers
still draw without them). See the completion report for what was tested offline.
