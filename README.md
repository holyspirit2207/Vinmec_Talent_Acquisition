# Vinmec Talent Acquisition — Smartsheet Recruitment Dossier App

Local web app that retrieves candidate records from Smartsheet, keeps each row linked to its attachments,
and exports a complete candidate dossier. The product brief is in [docs/PRODUCT_BRIEF.md](docs/PRODUCT_BRIEF.md).

Status: the T0 backend skeleton and frozen data contracts are available. See [setup](docs/SETUP.md),
[architecture](docs/ARCHITECTURE.md), and [contracts](docs/CONTRACTS.md).

Never commit credentials, candidate documents, exports or local databases (see `.gitignore`).

## Tests

Run the test suite locally:

```bash
cd backend && APP_ENV_FILE=/nonexistent python -m pytest tests -q -p no:cacheprovider
```

CI runs this test suite on every pull request and push to `main`.
