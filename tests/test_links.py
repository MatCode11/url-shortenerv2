import string


def test_create_link(client, make_user):
    headers = make_user()
    r = client.post("/links", json={"long_url": "https://example.com/a?x=1"}, headers=headers)
    assert r.status_code == 201
    body = r.json()
    assert len(body["short_code"]) == 6
    assert set(body["short_code"]) <= set(string.ascii_letters + string.digits)
    assert body["short_url"].endswith("/" + body["short_code"])


def test_invalid_urls_rejected(client, make_user):
    headers = make_user()
    for bad in ["not a url", "ftp://example.com/file", "javascript:alert(1)", ""]:
        assert client.post("/links", json={"long_url": bad}, headers=headers).status_code == 422
    assert client.post("/links", json={}, headers=headers).status_code == 422


def test_redirect_is_public_and_302(client, make_user, make_link):
    code = make_link(make_user(), "https://example.com/target")
    r = client.get(f"/{code}", follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "https://example.com/target"


def test_unknown_code_404(client):
    assert client.get("/nope123", follow_redirects=False).status_code == 404


def test_list_links_only_shows_own(client, make_user, make_link):
    a, b = make_user("a@example.com"), make_user("b@example.com")
    make_link(a)
    make_link(a)
    make_link(b)
    assert len(client.get("/links", headers=a).json()) == 2
    assert len(client.get("/links", headers=b).json()) == 1


def test_list_links_pagination(client, make_user, make_link):
    headers = make_user()
    for _ in range(3):
        make_link(headers)
    assert len(client.get("/links?limit=2", headers=headers).json()) == 2
    assert len(client.get("/links?limit=2&offset=2", headers=headers).json()) == 1
    assert client.get("/links?limit=1000", headers=headers).status_code == 422


def test_other_users_stats_look_like_404(client, make_user, make_link):
    a, b = make_user("a@example.com"), make_user("b@example.com")
    code = make_link(a)
    assert client.get(f"/links/{code}/stats", headers=a).status_code == 200
    assert client.get(f"/links/{code}/stats", headers=b).status_code == 404


def test_overlong_url_rejected(client, make_user):
    headers = make_user()
    prefix = "https://example.com/"
    fits = prefix + "a" * (2048 - len(prefix))
    assert client.post("/links", json={"long_url": fits}, headers=headers).status_code == 201
    assert client.post("/links", json={"long_url": fits + "a"}, headers=headers).status_code == 422
