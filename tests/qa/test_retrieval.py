from trustkit.retrieval import Index, tokenize


def test_synonyms_normalise_security_terms():
    assert "mfa" in tokenize("Do you require multi-factor authentication?")
    assert tokenize("two factor") == tokenize("MFA") == ["mfa"]
    assert tokenize("encrypted data at rest")[0] == "encrypt"
    assert "bgv" in tokenize("background checks on employees")


def test_ranking_is_deterministic_and_relevant():
    docs = [[("Backups and restore testing", 2.0)], [("Multi-factor authentication enforced", 2.0)],
            [("Security awareness training for employees", 2.0)]]
    idx = Index(docs)
    first = idx.search("Is 2FA required for logins?")
    assert first[0][0] == 1
    assert first == Index(docs).search("Is 2FA required for logins?")


def test_unrelated_query_has_no_shared_terms():
    idx = Index([[("Backups and restore testing", 2.0)]])
    assert idx.search("quantum cryptography roadmap") == [] or idx.search("quantum cryptography roadmap")[0][2] == set()
