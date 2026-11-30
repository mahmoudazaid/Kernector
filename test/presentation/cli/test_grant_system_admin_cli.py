"""CLI grant_system_admin / revoke_system_admin (#456)."""

from __future__ import annotations

from application.errors import ConfigurationError
from domain.auth.models import SystemRole
from presentation.cli import grant_system_admin as grant_cli
from presentation.cli import revoke_system_admin as revoke_cli


def test_grant_system_admin_cli_prints_user_id(capsys) -> None:
    def fake_grant(username: str, *, actor_username: str | None) -> SystemRole:
        assert username == "alice"
        assert actor_username is None
        return SystemRole(
            user_id="usr_abc",
            role="system_admin",
            status="active",
            granted_at="2026-01-01T00:00:00+00:00",
        )

    code = grant_cli.main(["--username", "alice"], grant=fake_grant)
    assert code == 0
    out = capsys.readouterr().out
    assert "usr_abc" in out
    assert "alice" in out


def test_grant_system_admin_cli_passes_actor(capsys) -> None:
    seen: dict[str, str | None] = {}

    def fake_grant(username: str, *, actor_username: str | None) -> SystemRole:
        seen["username"] = username
        seen["actor"] = actor_username
        return SystemRole(
            user_id="usr_bob",
            role="system_admin",
            status="active",
            granted_at="2026-01-01T00:00:00+00:00",
        )

    code = grant_cli.main(
        ["--username", "bob", "--actor", "alice"], grant=fake_grant
    )
    assert code == 0
    assert seen == {"username": "bob", "actor": "alice"}


def test_grant_system_admin_cli_surfaces_configuration_error(capsys) -> None:
    def boom(username: str, *, actor_username: str | None) -> SystemRole:
        raise ConfigurationError("an enabled System Admin already exists")

    code = grant_cli.main(["--username", "bob"], grant=boom)
    assert code == 2
    assert "already exists" in capsys.readouterr().err


def test_revoke_system_admin_cli_surfaces_last_admin(capsys) -> None:
    def boom(username: str) -> None:
        raise ConfigurationError("cannot remove or disable the final enabled System Admin")

    code = revoke_cli.main(["--username", "alice"], revoke=boom)
    assert code == 2
    assert "final enabled" in capsys.readouterr().err
