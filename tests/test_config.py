import pytest

from unisimconnect_mcp.config import Settings


def test_defaults_to_local_mode():
    settings = Settings.from_env({})
    assert not settings.use_remote
    assert not settings.visible
    assert not settings.read_only


def test_flags_and_remote():
    settings = Settings.from_env(
        {
            "UNISIM_MCP_VISIBLE": "true",
            "UNISIM_MCP_REMOTE_URL": "https://server/usdRemoteHub",
            "UNISIM_MCP_USERNAME": "user@example.com",
            "UNISIM_MCP_PASSWORD": "pw",
        }
    )
    assert settings.visible
    assert settings.use_remote
    assert settings.credentials == ("user@example.com", "pw", "")


def test_remote_requires_credentials():
    with pytest.raises(ValueError, match="USERNAME"):
        Settings.from_env({"UNISIM_MCP_REMOTE_URL": "https://server/usdRemoteHub"})
