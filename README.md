# Rajai Mode

Never miss the moment that matters when you can't be fully there.

## Local development

Use PowerShell with Python 3.12 or newer, Node.js and npm. Start each terminal in the repository root.

### Set up and run the API

```powershell
Set-Location .\api
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
uvicorn app.main:create_app --factory --reload --port 8000
```

[Check API health](http://localhost:8000/health) to see `{"ok":true}`. By default, the API uses memory storage and logs a warning because authentication is disabled. Set `API_KEY` in `api/.env` to require the `X-API-Key` header on routes other than `GET /health`. See [the settings example](api/.env.example) for all options.

### Run backend checks

In another terminal, activate the same environment.

```powershell
Set-Location .\api
.\.venv\Scripts\Activate.ps1
pytest
ruff check .
```

### Run the web app

```powershell
Set-Location .\web
npm ci
npm run dev
```

Open [Rajai Mode](http://localhost:3000). To check the web app, stop the development server with Ctrl+C and run these commands in `web/`.

```powershell
npm run lint
npm run build
```
