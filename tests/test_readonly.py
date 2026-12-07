import pytest

from trustkit.readonly import WriteAttempt, assert_read_only

OK = [
    ("aws", ["aws", "iam", "get-account-summary", "--profile", "x", "--output", "json"]),
    ("aws", ["aws", "cloudtrail", "describe-trails"]),
    ("aws", ["aws", "iam", "generate-credential-report"]),
    ("github", ["gh", "api", "orgs/acme"]),
    ("github", ["gh", "api", "-X", "GET", "orgs/acme/members"]),
    ("github", ["gh", "pr", "list", "-R", "acme/api"]),
    ("gcp", ["gcloud", "projects", "get-iam-policy", "p1", "--format=json"]),
    ("azure", ["az", "role", "assignment", "list", "--all"]),
]
BAD = [
    ("aws", ["aws", "s3", "rm", "s3://b/k"]),
    ("aws", ["aws", "iam", "delete-user", "--user-name", "bob"]),
    ("aws", ["aws", "--profile", "x", "iam", "get-account-summary"]),
    ("github", ["gh", "api", "-X", "DELETE", "repos/acme/api"]),
    ("github", ["gh", "api", "--method=PATCH", "orgs/acme"]),
    ("github", ["gh", "api", "repos/acme/api/issues", "-f", "title=x"]),
    ("github", ["gh", "repo", "delete", "acme/api"]),
    ("gcp", ["gcloud", "projects", "add-iam-policy-binding", "p1"]),
    ("gcp", ["gcloud", "compute", "instances", "delete", "vm1"]),
    ("azure", ["az", "group", "delete", "-n", "rg"]),
    ("aws", ["gh", "api", "orgs/acme"]),
]


@pytest.mark.parametrize("conn,argv", OK)
def test_allows_reads(conn, argv):
    assert_read_only(conn, argv)


@pytest.mark.parametrize("conn,argv", BAD)
def test_blocks_writes(conn, argv):
    with pytest.raises(WriteAttempt):
        assert_read_only(conn, argv)
