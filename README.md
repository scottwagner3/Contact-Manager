# Contact Manager

Private project for a privacy-focused cross-platform contact cleanup, migration and spreadsheet editing application. Initial target: local web app for Windows and macOS, with future public web and iOS options. Commercial distribution is a future objective; no product name or pricing is finalized.

## Documentation
- AGENTS.md: development instructions
- CLEANUP_RULES.md: 155 selected cleanup rules
- PRODUCT_REQUIREMENTS.md: backup, spreadsheet, workflow and settings requirements
- ARCHITECTURE.md: technical decisions and security
- TESTING.md: acceptance criteria
- ROADMAP.md: development sequencing and dependency candidates

## Status
The milestone 1 foundation provides a local connection status page and a read-only API. The VCF and encrypted SQLite experiments run separately against synthetic fixtures. Use synthetic data only. No proprietary code licence is granted. See [dependency audit](DEPENDENCY_AUDIT.md) and [progress](PROGRESS.md) for findings and platform limits.

## Run the foundation

Use Python 3.12 and Node.js 24. From the repository root:

```sh
cd frontend
npm ci --ignore-scripts
npm run build
cd ..
python -m contact_manager.server
```

Open the address printed by the server in a browser on the same machine. Use the numeric loopback address exactly as printed. The page displays “Local server connected” when the browser successfully calls the authenticated status API. Use `--port 0` to pick a free port or pass a specific port with `--port`.

## Run milestone 1 tests

Build the frontend first. From the repository root, create a Python virtual environment and activate it (`source .venv/bin/activate` on macOS/Linux or `.venv\Scripts\Activate.ps1` in Windows PowerShell).

```sh
python -m venv .venv
# Activate .venv before the next commands.
python -m pip install --only-binary=:all: --require-hashes -r requirements-spikes.txt
python -m unittest discover -s tests -v
```

The GitHub Actions workflow runs the same build and suite on Linux, Windows and macOS, with package advisory checks on Linux. The SQLCipher negative tests can print expected authentication errors when deliberately opening a file with the wrong key.

## Initial release scope
[INITIAL_RELEASE_SCOPE.md](INITIAL_RELEASE_SCOPE.md) records the approved 21 deferrals and one included feature. It overrides conflicting baseline requirements for the first release; the full 309 requirements remain as the long-term baseline.
