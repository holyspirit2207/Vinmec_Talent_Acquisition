# Local export API

> **NO AUTHENTICATION. Bind to 127.0.0.1 only. It is unsafe to expose this service on a LAN or the internet without authentication and TLS.**

The API is process-local: jobs are lost on restart, only one runs at a time, and the oldest finished job is evicted after 20 jobs. Screen sharing can reveal candidate codes and aggregate export status; do not run real-data exports while sharing your screen.

Routes are `GET /api/ui/sources`, `POST /api/ui/jobs`, `GET /api/ui/jobs/{job_id}`, `GET /api/ui/jobs/{job_id}/candidates`, `POST /api/ui/jobs/{job_id}/retry`, and `GET /api/ui/jobs/{job_id}/download`. The built-in `demo` source is synthetic. Enable local real data only with `UI_REAL_DATA_ENABLED=1`, `SOURCE_XLSX_PATH`, and `ATTACHMENTS_DIR`.

Errors use `{"error":{"code":"..."}}`: `unknown_source`, `forbidden_client`, `forbidden_host`, `forbidden_origin`, `unsupported_media_type`, `job_not_found`, `job_running`, `source_unavailable`, `job_not_finished`, `nothing_to_retry`, `download_unavailable`, and `internal_error`. Invalid JSON bodies use FastAPI's 422 response.

The peer address is checked directly; proxy headers such as `X-Forwarded-For` are not trusted. Host and Origin must also be loopback/same-origin. The download route accepts only an in-memory job ID, never a path or filename.
