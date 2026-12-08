from trustkit.cli import main


def test_catalog_validate(capsys):
    assert main(["catalog", "validate"]) == 0
    out = capsys.readouterr().out
    assert ", 0 errors" in out and "frameworks" in out and "controls" in out   # totals grow as streams add catalog files


def test_end_to_end_manual(trust_home, capsys):
    assert main(["--no-git", "client", "init", "acme", "--name", "Acme",
                 "--frameworks", "soc2-2017,iso27001-2022"]) == 0
    f = trust_home / "policy.pdf"
    f.write_bytes(b"%PDF fake")
    assert main(["--no-git", "evidence", "add", "acme", str(f), "--spec", "POL-01.M1"]) == 0
    assert main(["evidence", "verify", "acme"]) == 0
    assert main(["status", "acme"]) == 0
    out = capsys.readouterr().out
    assert "soc2-2017: readiness" in out and "1 entries checked, 0 problems" in out
    assert main(["--no-git", "report", "acme", "--framework", "iso27001-2022"]) == 0
    reports = list((trust_home / "clients" / "acme" / "reports").glob("iso27001-2022-*.md"))
    assert len(reports) == 1 and "A.5.1" in reports[0].read_text(encoding="utf-8")


def test_rejects_unknown_and_automated_specs(trust_home):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    f = trust_home / "x.txt"
    f.write_text("x")
    assert main(["--no-git", "evidence", "add", "acme", str(f), "--spec", "NOPE.M1"]) == 2
    assert main(["--no-git", "evidence", "add", "acme", str(f), "--spec", "LOG-01.A1"]) == 2


def test_check_run_skips_unconfigured(trust_home, capsys):
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    assert main(["--no-git", "check", "run", "acme"]) == 0
    assert "SKIP  aws.iam.root_mfa (no aws system in program.yaml)" in capsys.readouterr().out


def test_check_run_reports_sql_errors_instead_of_crashing(trust_home, capsys, monkeypatch):
    import trustkit.sqlchecks as sq
    import duckdb
    main(["--no-git", "client", "init", "acme", "--name", "Acme", "--frameworks", "soc2-2017"])
    f = trust_home / "acc.csv"
    f.write_text("email,system,status\nalice@example.com,okta,active\n", encoding="utf-8")
    assert main(["--no-git", "dataset", "import", "acme", "accounts", str(f), "--map", "email=email",
                 "--map", "system=system", "--map", "status=status", "--source", "csv"]) == 0
    def boom(*a, **k):
        raise duckdb.BinderException("simulated binder error")
    monkeypatch.setattr(sq, "run_sql_check", boom)
    rc = main(["--no-git", "check", "run", "acme"])
    out = capsys.readouterr().out
    assert rc == 1 and "CHECK-ERROR sql." in out
