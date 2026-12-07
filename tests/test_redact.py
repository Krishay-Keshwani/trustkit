from trustkit.redact import redact


def test_aws_key():
    assert "AKIAABCDEFGHIJKLMNOP" not in redact('{"k": "AKIAABCDEFGHIJKLMNOP"}')


def test_secret_field():
    out = redact('{"SecretAccessKey": "abc123"}')
    assert "abc123" not in out and '"SecretAccessKey": "REDACTED"' in out


def test_github_token():
    tok = "ghp_" + "a" * 36
    assert tok not in redact(f"token {tok}")


def test_private_key():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIabc\n-----END RSA PRIVATE KEY-----"
    assert "MIIabc" not in redact(pem)


def test_emails_kept_by_default():
    assert "bob@acme.com" in redact("bob@acme.com")


def test_emails_masked_on_request():
    assert redact("bob@acme.com", mask_emails=True) == "b***@acme.com"
