"""``bdnex serve``: opening the library to the network requires a login or an explicit proxy configuration."""

import pytest

pytest.importorskip("uvicorn")

from bdnex.ui import serve_cmd  # noqa: E402


@pytest.fixture
def config(tmp_path, monkeypatch):
    path = tmp_path / "c.yaml"
    path.write_text(f"config_version: 2\ncollection_path: {tmp_path}/comics\nlibrary: {tmp_path}/lib.sqlite\n")
    (tmp_path / "lib.sqlite").write_bytes(b"")
    monkeypatch.setenv("BDNEX_CONFIG", str(path))
    monkeypatch.delenv("BDNEX_PASSWORD", raising=False)
    return path


def test_a_public_address_needs_a_token(config, capsys, monkeypatch):
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: pytest.fail("the server started"))
    assert serve_cmd.run(["--host", "0.0.0.0"]) == 2
    assert "api.token" in capsys.readouterr().err


@pytest.mark.parametrize("external, proxy, names, missing", [
    (False, True, "[bdnex.example.org]", ("api.password", "api.token")),
    (True, False, "[]", ("api.behind_proxy", "api.allowed_hosts")),
    (True, False, "[bdnex.example.org]", ("api.behind_proxy",)),
    (True, True, "[]", ("api.allowed_hosts",)),
])
def test_external_auth_requires_an_explicit_proxy_and_host_names(config, capsys, monkeypatch, external, proxy, names, missing):
    config.write_text(config.read_text() + f"api:\n  external_auth: {str(external).lower()}\n  behind_proxy: {str(proxy).lower()}\n  allowed_hosts: {names}\n")
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: pytest.fail("the server started"))
    assert serve_cmd.run(["--host", "0.0.0.0"]) == 2
    error = capsys.readouterr().err
    assert all(key in error for key in missing)


def test_external_auth_starts_and_keeps_the_other_protections(config, capsys, monkeypatch):
    from fastapi.testclient import TestClient

    config.write_text(config.read_text() + "api:\n  external_auth: true\n  behind_proxy: true\n  allowed_hosts: [bdnex.example.org]\n  allow_changes: true\n")
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: started.update(app=app, **kw))
    assert serve_cmd.run(["--host", "0.0.0.0"]) == 0
    assert started["host"] == "0.0.0.0"
    warning = capsys.readouterr().err
    assert "full access" in warning and "proxy" in warning
    web = TestClient(started["app"], base_url="https://bdnex.example.org")
    for path in ("/", "/api/health", "/opds", "/docs", "/redoc", "/openapi.json"):
        assert web.get(path).status_code == 200, path
    for host in ("evil.example", "localhost"):
        assert web.get("/api/health", headers={"Host": host}).status_code == 400
    before = config.read_text()
    body = {"changes": {"write.pdf": "tag"}, "preview": False}
    for headers in ({}, {"X-Requested-With": "bdnex", "Origin": "https://evil.example"}):
        assert web.post("/api/settings", json=body, headers=headers).status_code == 403
        assert config.read_text() == before
    assert web.post("/api/settings", json=body, headers={"X-Requested-With": "bdnex", "Origin": "https://bdnex.example.org"}).status_code == 200
    assert "pdf: tag" in config.read_text()


@pytest.mark.parametrize("key, authorization", [("password", "Basic YmRuZXg6c2VjcmV0"), ("token", "Bearer secret")])
def test_external_auth_does_not_remove_a_configured_login(config, monkeypatch, key, authorization):
    from fastapi.testclient import TestClient

    config.write_text(config.read_text() + f"api:\n  host: 0.0.0.0\n  external_auth: true\n  {key}: secret\n  allow_changes: true\n")
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: started.update(app=app, **kw))
    assert serve_cmd.run([]) == 0  # a configured login still allows a network listener without a proxy
    web = TestClient(started["app"], base_url="http://bdnex.example.org")
    for path in ("/api/health", "/opds", "/docs", "/redoc", "/openapi.json"):
        assert web.get(path, headers={"Remote-User": "bdnex"}).status_code == 401, path
        assert web.get(path, headers={"Authorization": authorization}).status_code == 200, path


def test_a_public_address_with_a_token_starts(config, monkeypatch):
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: started.update(kw))
    assert serve_cmd.run(["--host", "0.0.0.0", "--token", "x"]) == 0
    assert started["host"] == "0.0.0.0" and started["port"] == 8765


def test_local_by_default(config, monkeypatch):
    started = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: started.update(kw))
    assert serve_cmd.run([]) == 0 and started["host"] == "127.0.0.1"


def test_no_library_yet(tmp_path, monkeypatch, capsys):
    path = tmp_path / "c.yaml"
    path.write_text(f"config_version: 2\ncollection_path: {tmp_path}/comics\nlibrary: {tmp_path}/none.sqlite\n")
    monkeypatch.setenv("BDNEX_CONFIG", str(path))
    assert serve_cmd.run([]) == 1 and "No library yet" in capsys.readouterr().err


def test_a_public_address_with_a_password_starts_and_the_login_is_passed_on(config, monkeypatch):
    seen = {}
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: seen.update(kw))
    monkeypatch.setattr("bdnex.api.app.create_app", lambda settings, **kw: seen.update(app=kw))
    monkeypatch.setenv("BDNEX_PASSWORD", "pw")
    monkeypatch.setenv("BDNEX_USER", "me")
    assert serve_cmd.run(["--host", "0.0.0.0"]) == 0
    assert seen["app"]["password"] == "pw" and seen["app"]["username"] == "me"


def test_the_server_owns_the_log_setup_while_it_runs_only(config, monkeypatch):
    from bdnex.ui import output

    seen = []
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: seen.append(output.SERVER_OWNS_LOGGING))
    assert serve_cmd.run([]) == 0
    assert seen == [True] and output.SERVER_OWNS_LOGGING is False


def test_with_changes_allowed_a_first_run_gets_an_empty_library_to_start_from(tmp_path, monkeypatch, capsys):
    (tmp_path / "comics").mkdir()
    path = tmp_path / "c.yaml"
    path.write_text(f"config_version: 2\ncollection_path: {tmp_path}/comics\nlibrary: {tmp_path}/new.sqlite\n")
    monkeypatch.setenv("BDNEX_CONFIG", str(path))
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    assert serve_cmd.run([]) == 1 and not (tmp_path / "new.sqlite").exists()  # read-only: nothing is made, as before
    assert serve_cmd.run(["--allow-changes"]) == 0 and (tmp_path / "new.sqlite").exists() and "empty library" in capsys.readouterr().err
    from bdnex.config import load_config
    from bdnex.library import Library

    with Library.for_settings(load_config().settings, readonly=True) as lib:
        assert lib.stats()["files"] == 0


def test_a_folder_that_does_not_exist_is_not_made_up_for_the_library(tmp_path, monkeypatch):
    path = tmp_path / "c.yaml"
    path.write_text(f"config_version: 2\ncollection_path: {tmp_path}/comics\nlibrary: {tmp_path}/nowhere/lib.sqlite\n")
    monkeypatch.setenv("BDNEX_CONFIG", str(path))
    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    assert serve_cmd.run(["--allow-changes"]) == 1 and not (tmp_path / "nowhere").exists()


def test_starting_with_changes_allowed_settles_the_old_wishes_once_and_a_read_only_start_does_not(config, monkeypatch):
    from bdnex import wishlist
    from bdnex.library import Library

    monkeypatch.setattr("uvicorn.run", lambda app, **kw: None)
    asked = []
    monkeypatch.setattr(wishlist, "settle_origins", lambda library: asked.append(1) or 0)
    assert serve_cmd.run([]) == 0 and asked == []  # (read only: nothing is written)
    assert serve_cmd.run(["--allow-changes"]) == 0 and asked == [1]
    monkeypatch.setattr(wishlist, "settle_origins", lambda library: 1 / 0)
    assert serve_cmd.run(["--allow-changes"]) == 0  # (a failure never stops the server from starting)
