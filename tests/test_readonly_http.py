import pytest

from trustkit.readonly import WriteAttempt, assert_http_read_only

OK = [
    (".okta.com", "GET", "https://acme.okta.com/api/v1/users", None),
    ("api.linear.app", "POST", "https://api.linear.app/graphql", "query { users { nodes { id } } }"),
    ("api.linear.app", "POST", "https://api.linear.app/graphql", "{ viewer { id } }"),
]
BAD = [
    (".okta.com", "GET", "http://acme.okta.com/api/v1/users", None),            # not https
    (".okta.com", "GET", "https://evil.com/api/v1/users", None),                # wrong host
    (".okta.com", "GET", "https://acme.okta.com.evil.com/x", None),             # suffix trick
    (".okta.com", "GET", "https://acme.okta.com/x?access_token=abc", None),     # token in URL
    ("api.linear.app", "POST", "https://api.linear.app/graphql", "mutation { userDelete(id:1) }"),
    ("api.linear.app", "POST", "https://api.linear.app/graphql", None),
    (".okta.com", "DELETE", "https://acme.okta.com/api/v1/users/1", None),
]


@pytest.mark.parametrize("suffix,method,url,gql", OK)
def test_allows(suffix, method, url, gql):
    assert_http_read_only(suffix, method, url, gql)


@pytest.mark.parametrize("suffix,method,url,gql", BAD)
def test_blocks(suffix, method, url, gql):
    with pytest.raises(WriteAttempt):
        assert_http_read_only(suffix, method, url, gql)
