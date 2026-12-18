"""Start the real, isolated Web Demo Coordinator without exposing credentials."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import uvicorn
import yaml

from agent_ecosystem.coordinator import create_app
from agent_ecosystem.orchestration.service import build_default_service


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--state", type=Path, default=ROOT / "data" / "demo_web")
    args = parser.parse_args()
    for env_file in (ROOT / ".env.hkgai.bak", ROOT / ".env"):
        if not env_file.is_file():
            continue
        for line in env_file.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            key = key.strip()
            if sep and key in {"OPENAI_API_KEY", "OPENAI_BASE_URL", "OPENAI_MODEL"} and value.strip():
                os.environ[key] = value.strip()
        break
    if not os.environ.get("OPENAI_API_KEY") or not os.environ.get("OPENAI_BASE_URL"):
        raise SystemExit("Set OPENAI_API_KEY / OPENAI_BASE_URL in .env.hkgai.bak or .env")
    os.environ["MAS_COORDINATOR_ONLY"] = "1"
    state = args.state.resolve()
    state.mkdir(parents=True, exist_ok=True)
    config = yaml.safe_load((ROOT / "config/orchestration.yaml").read_text(encoding="utf-8"))
    config.update(orchestration_database=str(state / "orchestration.sqlite"),
                  events_file=str(state / "events.jsonl"))
    config_path = state / "orchestration.yaml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    service = build_default_service(config_path=config_path)
    pid_file = state / "server.pid"
    pid_file.write_text(str(os.getpid()), encoding="ascii")
    try:
        uvicorn.run(create_app(service), host="127.0.0.1", port=args.port, log_level="warning")
    finally:
        if pid_file.exists() and pid_file.read_text(encoding="ascii").strip() == str(os.getpid()):
            pid_file.unlink()


if __name__ == "__main__":
    main()
