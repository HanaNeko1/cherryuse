#!/usr/bin/env python3
"""Interactively configure the Academic Figure Generator."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import pathlib
import sys
import urllib.parse


def default_config_path() -> pathlib.Path:
    if os.name == "nt" and os.environ.get("APPDATA"):
        root = pathlib.Path(os.environ["APPDATA"])
    else:
        root = pathlib.Path(
            os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config"
        )
    return root / "academic-figure-generator" / "config.json"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Write a private user config for Academic Figure Generator."
    )
    parser.add_argument(
        "--config",
        type=pathlib.Path,
        default=default_config_path(),
        help="Destination config file",
    )
    return parser.parse_args()


def load_existing(path: pathlib.Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in existing config {path}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"Existing config {path} must contain a JSON object")
    return value


def prompt_value(label: str, current: object, fallback: str = "") -> str:
    default = str(current or fallback)
    suffix = f" [{default}]" if default else ""
    value = input(f"{label}{suffix}: ").strip()
    return value or default


def validate_url(value: str) -> None:
    parsed = urllib.parse.urlsplit(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("API URL must be an absolute http:// or https:// URL")


def write_private_json(path: pathlib.Path, value: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    data = (json.dumps(value, ensure_ascii=True, indent=2) + "\n").encode("utf-8")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "posix":
            os.chmod(temporary, 0o600)
        temporary.replace(path)
        if os.name == "posix":
            os.chmod(path, 0o600)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def main() -> int:
    args = parse_args()
    try:
        existing = load_existing(args.config)
        api_url = prompt_value("OpenAI-compatible API URL", existing.get("api_url"))
        validate_url(api_url)
        model = prompt_value("Model", existing.get("model"), "gpt-image-2")

        key_prompt = "API key (hidden; leave blank to keep the existing key)"
        api_key = getpass.getpass(f"{key_prompt}: ").strip()
        if not api_key:
            api_key = str(existing.get("api_key") or "")
        if not api_key:
            raise ValueError("API key cannot be empty")

        config = {
            "api_url": api_url,
            "api_key": api_key,
            "model": model,
            "size": existing.get("size", "1536x1024"),
            "quality": existing.get("quality", "high"),
            "background": existing.get("background", "opaque"),
        }
        if existing.get("output_format"):
            config["output_format"] = existing["output_format"]
        write_private_json(args.config, config)
        print(f"Configuration written to {args.config}")
        return 0
    except (EOFError, KeyboardInterrupt):
        print("\nConfiguration cancelled", file=sys.stderr)
        return 130
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
