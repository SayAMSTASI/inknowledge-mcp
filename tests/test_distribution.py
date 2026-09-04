from __future__ import annotations

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_docker_image_uses_non_root_runtime_and_stdio_entrypoint() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "USER app" in dockerfile
    assert 'ENTRYPOINT ["python", "-m", "inknowledge_mcp.server"]' in dockerfile
    assert "COPY pyproject.toml README.md LICENSE ./" in dockerfile
    assert "INKNOWLEDGE_CLIENT_SECRET" not in dockerfile


def test_docker_context_and_git_ignore_local_secrets() -> None:
    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    assert ".env" in dockerignore
    assert ".env" in gitignore
    assert "uploads/" in gitignore
    assert "downloads/" in gitignore


def test_docker_runner_keeps_stdio_and_restricts_mounts() -> None:
    runner = (ROOT / "run-docker.ps1").read_text(encoding="utf-8")

    assert "'run', '--rm', '-i', '--init'" in runner
    assert '"${uploadsDir}:/data/uploads:ro"' in runner
    assert '"${templatesDir}:/app/templates:ro"' in runner
    assert "'--cap-drop', 'ALL'" in runner
    assert "'--read-only'" in runner
    assert "ghcr.io/sayamstasi/inknowledge-mcp:latest" in runner


def test_github_workflows_do_not_embed_credentials() -> None:
    workflows = "\n".join(
        path.read_text(encoding="utf-8")
        for path in sorted((ROOT / ".github" / "workflows").glob("*.yml"))
    )

    assert "secrets.GITHUB_TOKEN" in workflows
    assert "INKNOWLEDGE_CLIENT_SECRET" not in workflows
    assert "packages: write" in workflows


def test_local_runner_loads_user_settings_without_embedding_secrets() -> None:
    runner = (ROOT / "run.ps1").read_text(encoding="utf-8")

    assert "GetEnvironmentVariable($name, 'User')" in runner
    assert "Push-Location $projectDir" in runner
    assert "INKNOWLEDGE_CLIENT_SECRET=" not in runner
