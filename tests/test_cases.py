import pytest

from unisimconnect_mcp.cases import find_cases, resolve_case_path
from unisimconnect_mcp.config import Settings
from unisimconnect_mcp.session import UniSimError


@pytest.fixture
def case_tree(tmp_path):
    (tmp_path / "plant_a").mkdir()
    (tmp_path / "plant_a" / "Gas Plant.usc").write_bytes(b"x")
    (tmp_path / "Refinery.usc").write_bytes(b"x")
    (tmp_path / "notes.txt").write_text("not a case")
    return tmp_path


def test_finds_usc_files_recursively(case_tree):
    result = find_cases([case_tree])
    assert sorted(c["name"] for c in result["cases"]) == ["Gas Plant.usc", "Refinery.usc"]
    assert result["total_found"] == 2
    assert not result["truncated"]


def test_name_filter_is_case_insensitive(case_tree):
    result = find_cases([case_tree], name_contains="GAS")
    assert [c["name"] for c in result["cases"]] == ["Gas Plant.usc"]


def test_limit_and_missing_folder(case_tree):
    result = find_cases([case_tree, case_tree / "nope"], limit=1)
    assert len(result["cases"]) == 1
    assert result["truncated"]
    assert result["missing_folders"] == [str(case_tree / "nope")]


def test_no_folders_configured_explains_setting():
    with pytest.raises(UniSimError, match="UNISIM_MCP_CASE_DIRS"):
        find_cases([])


def test_resolve_relative_path_against_case_dirs(case_tree):
    assert resolve_case_path("plant_a/Gas Plant.usc", [case_tree]) == case_tree / "plant_a" / "Gas Plant.usc"
    with pytest.raises(UniSimError):
        resolve_case_path("missing.usc", [case_tree])


def test_case_dirs_from_env(tmp_path):
    settings = Settings.from_env({"UNISIM_MCP_CASE_DIRS": f"{tmp_path};{tmp_path / 'b'}"})
    assert settings.case_dirs == (tmp_path, tmp_path / "b")
