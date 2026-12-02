# Vinmec Talent Acquisition — Smartsheet Recruitment Dossier App

Local web app that retrieves candidate records from Smartsheet, keeps each row linked to its attachments,
and exports a complete candidate dossier. The product brief is in [docs/PRODUCT_BRIEF.md](docs/PRODUCT_BRIEF.md).

Status: the T0 backend skeleton and frozen data contracts are available. See [setup](docs/SETUP.md),
[architecture](docs/ARCHITECTURE.md), and [contracts](docs/CONTRACTS.md).

Never commit credentials, candidate documents, exports or local databases (see `.gitignore`).

## Đăng nhập nhân sự

The local app can require one shared staff password. Set both values in the local environment file;
leave both unset to keep the existing loopback-only behavior:

```text
STAFF_PASSWORD=<a-shared-password-with-at-least-12-characters>
STAFF_SECRET=<a-random-secret-with-at-least-32-characters>
```

Generate a signing secret locally with:

```bash
python3 -c 'import secrets;print(secrets.token_urlsafe(48))'
```

Do not commit either value. Staff sessions last eight hours. The app must still remain bound to
`127.0.0.1`; staff sign-in does not replace the loopback network guard.

## Tests

Run the test suite locally:

```bash
cd backend && APP_ENV_FILE=/nonexistent python -m pytest tests -q -p no:cacheprovider
```

CI runs this test suite on every pull request and push to `main`.

## Mức phù hợp ứng viên (fit score)

The list scores every applicant **in code, without AI**, per position:

- **Must-haves** (unchanged rule fields): required documents, minimum experience, minimum education,
  practising licence. A failed must-have gives the level *Chưa đạt điều kiện bắt buộc*; nobody is hidden.
- **Weighted bonus criteria** (`fit_criteria`, weights total 100) now take a `kind` computed in code:
  `experience_years` (`target_years`), `education` (`target_level`), `licence`, `major_keywords`
  (`keywords`), `document` (`document`). Criteria without a kind stay AI-rated and never enter the list score.
- Score = round(100 × Σ credit × weight / known weight), shown only when at least 60% of the weight is
  known. Levels: *Phù hợp cao* ≥ 75, *Trung bình* ≥ 50, *Thấp*, *Chưa đủ dữ liệu*, *Chưa đạt*.
- Shipped defaults per block (`backend/app/upload/completeness_defaults.json`) are marked
  *chờ HR xác nhận* until HR saves a position rule on the positions page.
- Protected traits (gender, age, address/distance, health, marital status, photo) are never read.
  `verify/check_fit.py` checks this and the score formula over 14,400 input combinations.

Typed requests ("điều dưỡng có CCHN trên 3 năm") become the same list filters through a local
keyword provider (`backend/app/ai/filter_intent.py`); no AI key is used, nothing leaves the machine.

Speed check on invented applicants shaped like the count profile:

```bash
cd backend && APP_ENV_FILE=/nonexistent python3 ../scripts/bench_list.py <profile.json> <throwaway-data-dir-outside-the-repo>
```
