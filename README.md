# Clarifin - Clarify Your Financial Statement

---

Upload IDX XBRL filings with `POST /filings`; parsing and persistence are deterministic.
See [API setup and usage](docs/API.md) and [product scope](docs/PRODUCT.md).

Run the backend and PostgreSQL without a local Python process:

```powershell
Copy-Item .env.example .env
docker compose up -d --build
```

Open `http://127.0.0.1:8000/docs` after both containers become healthy.
