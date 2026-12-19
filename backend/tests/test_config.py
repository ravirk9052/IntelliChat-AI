from pathlib import Path

from app.core.config import Settings


def test_cors_origins_parses_comma_separated_dotenv(tmp_path: Path) -> None:
    """Verify CORS_ORIGINS parses a comma-separated string from a .env file."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        'CORS_ORIGINS="http://localhost:5173, http://127.0.0.1:5173"\n',
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)
    assert settings.CORS_ORIGINS == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_cors_origins_parses_json_array_dotenv(tmp_path: Path) -> None:
    """Verify CORS_ORIGINS also accepts a JSON array string from a .env file."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        'CORS_ORIGINS=\'["http://localhost:5173"]\'\n',
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)
    assert settings.CORS_ORIGINS == ["http://localhost:5173"]
