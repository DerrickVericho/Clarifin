   `shared.UploadBodyLimitException` (atau pakai satu kelas saja) supaya kodenya
   hanya satu.
4. **[tanya dulu]** Mapping kode ke status adalah kontrak HTTP. Pastikan status
   per-kode tidak berubah dan `docs/API.md` tetap cocok.

## 4. Satu nilai, ditulis di banyak tempat (poin #6)

**Problem**
- Path `/filings` ada di `main.py:49` (middleware) dan `extraction/router.py:38`. Kalau
  rute di-rename, batas upload hilang tanpa error.
- Batas body sekarang ada di tiga tempat: `UPLOAD_MAX_BYTES` + `MULTIPART_OVERHEAD_BYTES`,
  `client_max_body_size 26m` di `nginx/conf.d/default.conf`, dan default di
  `docker-compose.yml`.

**Plan**
1. Buat konstanta `FILINGS_PATH` di `extraction/router.py`. Pakai di dekorator rute dan
   di `main.py` saat mendaftarkan middleware.
2. Tambahkan tes yang memastikan middleware terpasang pada path rute yang sebenarnya
   (upload berukuran di atas limit ke rute asli harus menghasilkan 413).
3. Beri komentar di nginx bahwa `client_max_body_size` harus ≥ `UPLOAD_MAX_BYTES` +
   64 KiB, atau buat dari template env.

## 5. IP client salah di belakang nginx (temuan baru)

**Problem**
- Uvicorn dijalankan tanpa `--forwarded-allow-ips`. Defaultnya hanya mempercayai
  `127.0.0.1`, padahal nginx berada di container lain. Akibatnya `X-Forwarded-For`
  diabaikan dan `client_ip` di semua log berisi IP container nginx. Log jadi tidak
  berguna untuk audit, dan rate limit per-IP kelak tidak bisa dibuat di atasnya.

**Plan**
1. Tambahkan `--proxy-headers --forwarded-allow-ips=<subnet jaringan clarifin>` ke
   `command` backend di `docker-compose.yml`. Jangan pakai `*` kecuali port backend
   memang tidak terekspos.
2. Verifikasi lewat `docker compose up`: request melalui nginx harus menampilkan IP
   pemanggil di log `request_completed`.

## 6. Hal kecil (poin #7)

| Problem | Plan |
|---|---|
| `StoredFiling.status` default `"duplicate"` lalu di-`replace` (`records.py:34`). Default terbalik mengundang bug. | Hapus default dan wajibkan `status` diisi eksplisit di `find_filing` dan `persist_package`. |
| `/health/db` ada di `main.py` dengan format response sendiri. | Pindahkan `/health` dan `/health/db` ke `shared/health.py` (router), memakai `AppResources`. |
| Docker healthcheck memakai `/health/db`, padahal itu cek readiness, bukan liveness. | Healthcheck container ke `/health`; `/health/db` untuk readiness. |
| Baris `repository = self.repository` di `persist_package` tidak ada gunanya. | Hapus dan pakai `self.repository` langsung. |
| **[tanya dulu]** `pandas` dan `collection` ada di dependency produksi, padahal tidak dipakai di `src/`. `black` dipasang bersamaan dengan `ruff format`. | `pandas` dipindah ke grup `notebook`/dev. `collection` dihapus. `black` dihapus. |
| **[tanya dulu]** Tabel didefinisikan dua kali (`db/schema.sql` dan `shared/models/financial_report.py`) tanpa migrasi. | Jangka pendek: tes yang membandingkan metadata ORM dengan schema hasil `schema.sql`. Jangka panjang: Alembic. |
| `pytest` tidak bisa jalan tanpa Docker; hook pre-push gagal di mesin tanpa daemon. | Dokumentasikan di README, atau beri pesan jelas di `conftest.py` saat DB tidak terjangkau. |

## 7. Keputusan arsitektur yang masih tertunda **[tanya dulu]**

Bukan bug kode, tapi menentukan apakah produk bisa dipakai orang lain.

- **Auth dan rate limit.** `POST /filings` menerima 25 MB dan menjalankan parsing berat
  tanpa autentikasi. Begitu ada URL publik, ini jadi permukaan DoS. Minimal: API key di
  nginx atau dependency FastAPI, plus `limit_req` di nginx.
- **Ingest sinkron di dalam request.** Parsing XBRL makan CPU dan terkena GIL, dan
  berjalan di threadpool yang sama dengan request lain. Untuk ingest massal per kuartal,
  butuh job queue (`POST` → 202 + job id). Service yang sudah bebas HTTP adalah
  prasyaratnya, dan itu sudah selesai.