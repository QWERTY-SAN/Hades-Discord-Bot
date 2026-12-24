from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
launcher = (ROOT / "run_local.bat").read_text(encoding="utf-8")
env_example = (ROOT / ".env.example").read_text(encoding="utf-8")
config = (ROOT / "hades_bot" / "config.py").read_text(encoding="utf-8")
render = (ROOT / "render.yaml").read_text(encoding="utf-8")
readme = (ROOT / "README.md").read_text(encoding="utf-8")

assert "py -3.11" in launcher
assert "%PY_CMD% -m venv .venv" in launcher
assert "pip install --disable-pip-version-check -r requirements.txt" in launcher
assert 'copy /Y ".env.example" ".env"' in launcher
assert all(key in launcher for key in ("DISCORD_TOKEN", "GEMINI_API_KEY", "GROQ_API_KEY"))
assert "main.py" in launcher
assert "WEB_HOST=127.0.0.1" in env_example
assert "WEB_PORT=10000" in env_example
assert 'return "0.0.0.0" if os.getenv("RENDER") else "127.0.0.1"' in config
assert "web_host=os.getenv(\"WEB_HOST\", _default_web_host())" in config
assert "key: WEB_HOST\n        value: 0.0.0.0" in render
assert "run_local.bat" in readme
assert "http://127.0.0.1:10000/" in readme

print("Local Windows setup smoke checks passed")
