def test_architecture_documents_boundaries(repo_root):
    text = (repo_root / "docs" / "ARCHITECTURE.md").read_text()
    for phrase in ("127.0.0.1", "sheetId -> rowId -> attachmentId", "raw_value", "display_value", "DownloadTicket.url", "never be persisted", "synthetic"):
        assert phrase in text


def test_contract_semantics_are_documented(repo_root):
    text = (repo_root / "docs" / "CONTRACTS.md").read_text()
    for phrase in ("Placeholder rows are not candidates", "complete", "partial", "failed", "ErrorInfo", "SnapshotSource.fetch_snapshot", "AttachmentSource.get_download_ticket"):
        assert phrase in text


def test_setup_is_local_and_credential_optional(repo_root):
    text = (repo_root / "docs" / "SETUP.md").read_text()
    for phrase in ("env.example", ".env", "SMARTSHEET_API_TOKEN", "no credentials", "python3", "py -3", "127.0.0.1", "no live Smartsheet"):
        assert phrase in text
