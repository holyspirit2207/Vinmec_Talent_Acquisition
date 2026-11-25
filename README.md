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

## AI batch concurrency

`AI_BATCH_CONCURRENCY` controls simultaneous AI analyses for batch and list scan jobs. It defaults
to `2` and accepts `1` through `10`. Raise it only after checking the provider's rate limits.

## Tests

Run the test suite locally:

```bash
cd backend && APP_ENV_FILE=/nonexistent python -m pytest tests -q -p no:cacheprovider
```

CI runs this test suite on every pull request and push to `main`.
