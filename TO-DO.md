# TO-DO

Sisa perbaikan backend setelah refactor service layer, sinyal `OSError`, dan
`pydantic-settings`. Urutan = prioritas. Item bertanda **[tanya dulu]** butuh keputusan
pemilik karena menyentuh dependency, schema, atau kontrak (lihat `AGENTS.md`).

---

## ~~1. Settings: bocor password dan tidak hermetik~~ ✅

**Problem**
- `postgres_password` dan `database_url` bertipe `str`. Ketika diuji,
  `repr(DatabaseSettings())` mencetak `postgres_password='...'` apa adanya. Satu baris
  log atau traceback yang memuat objek ini sudah cukup untuk membocorkan kredensial.
- Default `clarifin/clarifin@127.0.0.1` tetap berlaku di `APP_ENV=PROD`. Kalau env var
  lupa di-set, app tetap start dan diam-diam memakai kredensial default.
- `env_file=".env"` relatif terhadap CWD. Menjalankan app dari folder lain membuat
  `.env` diabaikan tanpa error.
- Getter `get_*_settings()` sudah di-`lru_cache`, jadi env dibaca sekali per proses. Tapi
  konfigurasi masih tiga objek terpisah, bukan satu objek yang diteruskan ke bawah.
- Tes memanggil `UploadSettings()` tanpa argumen (`tests/test_ingest.py`,
  `tests/test_exception_handlers.py`, `tests/test_validation.py`). Kalau shell developer
  berisi `UPLOAD_MAX_*`, hasil tes berubah. Tes jadi tidak hermetik.

**Plan**
1. Ganti ke `SecretStr` untuk `postgres_password` dan `database_url`. Panggil
   `.get_secret_value()` hanya di `database_dsn`.
2. Tambahkan `model_validator` untuk PROD: tolak start bila `database_url` dan
   `postgres_password` sama-sama masih default.
3. Buat satu root `Settings` (field `app`, `database`, `upload`) dengan satu getter
   ber-`lru_cache`, dibaca sekali di lifespan lalu diteruskan ke bawah.
4. Di tes, bangun settings dengan `_env_file=None` dan nilai eksplisit. Tambahkan tes
   bahwa `repr` tidak memuat password. ✅ (fixture `autouse` di `conftest.py`: hapus
   `APP_ENV`/`UPLOAD_MAX_*` dan matikan `.env` untuk `AppSettings`/`UploadSettings`;
   `_env_file=None` saja tidak cukup karena `os.environ` tetap terbaca)
5. Perbarui `.env.example` dan `docs/API.md` bila ada perubahan perilaku PROD.

## ~~2. `app.state` tanpa tipe, ditambal dengan `cast` (poin #3)~~ ✅

**Problem**
- `cast(...)` masih ada di `main.py:67`, `extraction/router.py:21,28`, dan
  `shared/middleware/upload_body_limit.py:33`. `cast` mematikan pengecekan mypy tepat di
  titik wiring.
- `get_extraction_service` mengembalikan `ExtractionService | None`. Jadi `Optional`
  hanya pindah dari service ke DI. Padahal lifespan sudah gagal start bila DB mati,
  sehingga cabang `None` hanya muncul di tes atau setelah shutdown.
- Router masih diam-diam fallback ke `get_upload_settings()`, sedangkan middleware crash
  pada kondisi yang sama. Dua perilaku berbeda untuk satu masalah.
- `tests/test_ingest.py:208-211` menyalin rumus `upload_body_max_bytes` dari lifespan.
  Kalau rumus di `main.py` berubah, tes tetap hijau.

**Plan**
1. ~~Buat `@dataclass(frozen=True) AppResources` (engine, sessions, settings,
   body_max_bytes) dan simpan sebagai satu atribut `app.state.resources`.~~ ✅
   (`shared/resources.py`: engine, sessions, upload_limits; batas body diberikan ke
   middleware lewat konstruktor, jadi tidak perlu ada di `AppResources`)
2. ~~Buat satu fungsi `get_resources(request) -> AppResources` yang melempar
   `IngestUnavailableException` bila resource tidak ada. Semua `cast` hanya ada di sana.~~ ✅
   (mengembalikan `AppResources | None` dengan `isinstance`, tanpa `cast`; `shared` tidak
   boleh mengimpor error milik `extraction`, dan `/health/db` menjawab 503 dengan format
   sendiri)
3. ~~Ganti `main.app` dengan `create_app(settings) -> FastAPI`. Tes memanggil factory yang
   sama, tanpa menyalin isi lifespan.~~ ✅ (uvicorn `--factory` di Dockerfile dan compose)
4. ~~Hapus fallback settings di router.~~ ✅ (sekarang 503 bila `upload_limits` tidak ada)
5. ~~Putuskan ulang aturan 422-sebelum-503. Kalau tetap dipertahankan, cukup cek
   ketersediaan di satu tempat (`get_resources`), bukan lewat `service is None`.~~ ✅
   (dipertahankan; router cek `resources is None` setelah cek multipart)

## ~~3. Batas body ditulis di banyak tempat (poin #6)~~ ✅

**Problem**
- Batas body ada di tiga tempat: `UPLOAD_MAX_BYTES` + `MULTIPART_OVERHEAD_BYTES`,
  `client_max_body_size 26m` di `nginx/conf.d/default.conf`, dan default di
  `docker-compose.yml`. Kalau `UPLOAD_MAX_BYTES` dinaikkan, nginx menolak dengan 413
  versinya sendiri, di luar envelope error aplikasi.

**Plan**
1. ~~Beri komentar di nginx bahwa `client_max_body_size` harus ≥ `UPLOAD_MAX_BYTES` +
   64 KiB, atau buat dari template env.~~ ✅ (komentar)

## 4. IP client salah di belakang nginx (temuan baru)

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

## 5. Hal kecil (poin #7)

| Problem | Plan |
|---|---|
| ~~`StoredFiling.status` default `"duplicate"` lalu di-`replace` (`records.py:34`). Default terbalik mengundang bug.~~ | ~~Hapus default dan wajibkan `status` diisi eksplisit di `find_filing` dan `persist_package`.~~ ✅ |
| ~~`/health/db` ada di `main.py` dengan format response sendiri.~~ | ~~Pindahkan `/health` dan `/health/db` ke `shared/health.py` (router), memakai `AppResources`.~~ ✅ |
| ~~Docker healthcheck memakai `/health/db`, padahal itu cek readiness, bukan liveness.~~ | ~~Healthcheck container ke `/health`; `/health/db` untuk readiness.~~ ✅ |
| ~~Baris `repository = self.repository` di `persist_package` tidak ada gunanya.~~ | ~~Hapus dan pakai `self.repository` langsung.~~ ✅ |
| ~~`src/shared/exceptions/` tidak punya `__init__.py`, beda dengan `config/`, `middleware/`, `models/`. Jalan karena `explicit_package_bases`, tapi tidak konsisten.~~ | ~~Tambah `__init__.py` kosong.~~ ✅ |
| `except OSError` di `ExtractionService.ingest_package` memetakan semua `OSError` ke 503. Bug path di parser (mis. `read_text` di `extract.py`) muncul sebagai "temporarily unavailable" dan klien terus retry. | Batasi 503 ke error koneksi/penyimpanan (`ConnectionError`, `TimeoutError`, `ENOSPC`); `OSError` lain jadi 500. Perbarui `docs/API.md`. |
| **[tanya dulu]** `pandas` dan `collection` ada di dependency produksi, padahal tidak dipakai di `src/`. `black` dipasang bersamaan dengan `ruff format`. | `pandas` dipindah ke grup `notebook`/dev. `collection` dihapus. `black` dihapus. |
| **[tanya dulu]** Tabel didefinisikan dua kali (`db/schema.sql` dan `shared/models/financial_report.py`) tanpa migrasi. | Jangka pendek: tes yang membandingkan metadata ORM dengan schema hasil `schema.sql`. Jangka panjang: Alembic. |
| ~~`pytest` tidak bisa jalan tanpa Docker; hook pre-push gagal di mesin tanpa daemon.~~ | ~~Dokumentasikan di README, atau beri pesan jelas di `conftest.py` saat DB tidak terjangkau.~~ ✅ |

## 6. Keputusan arsitektur yang masih tertunda **[tanya dulu]**

Bukan bug kode, tapi menentukan apakah produk bisa dipakai orang lain.

- **Auth dan rate limit.** `POST /v1/filings` menerima 25 MB dan menjalankan parsing berat
  tanpa autentikasi. Begitu ada URL publik, ini jadi permukaan DoS. Minimal: API key di
  nginx atau dependency FastAPI, plus `limit_req` di nginx.
- **Ingest sinkron di dalam request.** Parsing XBRL makan CPU dan terkena GIL, dan
  berjalan di threadpool yang sama dengan request lain. Untuk ingest massal per kuartal,
  butuh job queue (`POST` → 202 + job id). Service yang sudah bebas HTTP adalah
  prasyaratnya, dan itu sudah selesai.
