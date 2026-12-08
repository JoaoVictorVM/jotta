from __future__ import annotations

from pathlib import Path

from jotta.core.config import integer, section, yaml_section
from jotta.core.paths import ProjectPaths


def test_yaml_section_reads_only_the_nested_mapping() -> None:
    text = (
        "otel:\n  enabled: true\ntelemetry:\n  enabled: true\n  otel:\n    enabled: 'true'\n    x: 1 # note\nnext: 2\n"
    )
    assert yaml_section(text, "telemetry", "otel") == {"enabled": "true", "x": "1"}


def test_yaml_section_keeps_quotes_inside_a_value() -> None:
    text = 'app:\n  start: "C:/py/python.exe" -m http.server\n  run: "py" -c "x"\n  name: "web"\n'
    assert yaml_section(text, "app") == {
        "start": '"C:/py/python.exe" -m http.server',
        "run": '"py" -c "x"',
        "name": "web",
    }


def test_section_reads_the_project_config(project: Path) -> None:
    paths = ProjectPaths(project)
    assert section(paths, "orchestration")["implementation_retries"] == "3"
    (paths.harness / "config.yaml").unlink()
    assert section(paths, "orchestration") == {}


def test_integer_reads_counts_and_null() -> None:
    values = {"a": "12", "b": "null", "c": "many", "d": "-3"}
    assert [integer(values, key, 7) for key in ("a", "b", "c", "d", "missing")] == [12, None, 7, 0, 7]
