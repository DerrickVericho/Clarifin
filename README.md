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

## Filing data for local tests

Sample filings are not distributed with this repository. Download issuer filings from
IDX's [Financial and Annual Reports page](https://www.idx.co.id/id/perusahaan-tercatat/laporan-keuangan-dan-tahunan/).
For local regression tests, extract each `inlineXBRL.zip` into
`data-sample/<TICKER>XBRL/`, with `1000000.html` and the other role files directly
inside that folder. `data-sample/` is ignored by Git. The tests assert results from
specific filing versions, so other issuers, periods, or revisions will not match
their recorded digests and counts.
