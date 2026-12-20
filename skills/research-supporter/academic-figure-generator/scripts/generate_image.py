#!/usr/bin/env python3
"""Generate an image through an OpenAI-compatible Images API endpoint.

The script deliberately uses only the Python standard library so it can be
copied into an agent skill without a dependency installation step.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


IMAGE_SIGNATURES = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"RIFF",  # WebP also has WEBP at bytes 8..12.
)
def default_config_path() -> pathlib.Path:
    if os.name == "nt" and os.environ.get("APPDATA"):
        root = pathlib.Path(os.environ["APPDATA"])
    else:
        root = pathlib.Path(
            os.environ.get("XDG_CONFIG_HOME") or pathlib.Path.home() / ".config"
        )
    return root / "academic-figure-generator" / "config.json"


DEFAULT_CONFIG_PATH = default_config_path()


def load_config(path: pathlib.Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid JSON in config file {path}: {error}") from error
    if not isinstance(config, dict):
        raise ValueError(f"Config file {path} must contain a JSON object")
    if config.get("api_key") and os.name == "posix" and path.stat().st_mode & 0o077:
        raise ValueError(f"Config file {path} contains an API key and must have mode 0600")
    return config


def select_setting(
    explicit: object,
    config: dict[str, object],
    config_name: str,
    env_name: str,
    default: object = None,
) -> object:
    if explicit is not None:
        return explicit
    if config_name in config and config[config_name] not in (None, ""):
        return config[config_name]
    return env_or_default(env_name, default)


def env_or_default(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    return value if value else default


def endpoint_from_value(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    path = parsed.path.rstrip("/")
    if path.endswith("/v1"):
        path += "/images/generations"
    elif path.endswith("/images"):
        path += "/generations"
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, path, parsed.query, parsed.fragment)
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate an image using an OpenAI-compatible image endpoint."
    )
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--prompt-file", type=pathlib.Path, help="UTF-8 text prompt file")
    source.add_argument("--prompt", help="Prompt text")
    parser.add_argument(
        "--output", required=True, type=pathlib.Path, help="Output image path"
    )
    parser.add_argument(
        "--config",
        type=pathlib.Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"JSON config file (default: {DEFAULT_CONFIG_PATH})",
    )
    parser.add_argument(
        "--api-url",
        help="Full endpoint or /v1 base URL",
    )
    parser.add_argument(
        "--api-key",
        help="Bearer token; config file is safer than command-line history",
    )
    parser.add_argument(
        "--model",
        help="Image model name",
    )
    parser.add_argument("--size", help="Image size, for example 1536x1024")
    parser.add_argument("--quality", help="Image quality accepted by the relay")
    parser.add_argument(
        "--background",
        choices=("auto", "transparent", "opaque"),
        help="Background mode supported by OpenAI-compatible image APIs",
    )
    parser.add_argument("--format", dest="image_format", help="png, jpeg, or webp")
    parser.add_argument("--timeout", type=float, help="HTTP timeout in seconds")
    parser.add_argument("--retries", type=int, help="Retries for transient HTTP failures")
    parser.add_argument(
        "--no-metadata",
        action="store_true",
        help="Do not write the adjacent JSON request metadata file",
    )
    return parser.parse_args()


def apply_config(args: argparse.Namespace) -> argparse.Namespace:
    config = load_config(args.config)
    args.api_url = select_setting(args.api_url, config, "api_url", "GPT_IMAGE_API_URL")
    args.api_key = select_setting(args.api_key, config, "api_key", "GPT_IMAGE_API_KEY")
    args.model = select_setting(args.model, config, "model", "GPT_IMAGE_MODEL", "gpt-image-2")
    args.size = select_setting(args.size, config, "size", "GPT_IMAGE_SIZE", "1536x1024")
    args.quality = select_setting(args.quality, config, "quality", "GPT_IMAGE_QUALITY", "high")
    args.background = select_setting(
        args.background, config, "background", "GPT_IMAGE_BACKGROUND", "opaque"
    )
    args.image_format = select_setting(
        args.image_format, config, "output_format", "GPT_IMAGE_FORMAT"
    )
    args.timeout = float(select_setting(args.timeout, config, "timeout", "GPT_IMAGE_TIMEOUT", 180.0))
    args.retries = int(select_setting(args.retries, config, "retries", "GPT_IMAGE_RETRIES", 2))
    string_fields = (
        "api_url",
        "api_key",
        "model",
        "size",
        "quality",
        "background",
        "image_format",
    )
    for field in string_fields:
        value = getattr(args, field)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"{field} must be a string in {args.config}")
    if args.background not in ("auto", "transparent", "opaque"):
        raise ValueError("background must be auto, transparent, or opaque")
    if args.timeout <= 0:
        raise ValueError("timeout must be positive")
    if args.retries < 0:
        raise ValueError("retries must be non-negative")
    return args


def read_prompt(args: argparse.Namespace) -> str:
    if args.prompt_file:
        prompt = args.prompt_file.read_text(encoding="utf-8")
    else:
        prompt = args.prompt
    if not prompt or not prompt.strip():
        raise ValueError("Prompt is empty")
    return prompt.strip()


def make_payload(args: argparse.Namespace, prompt: str) -> dict[str, object]:
    payload: dict[str, object] = {
        "model": args.model,
        "prompt": prompt,
        "n": 1,
        "size": args.size,
        "quality": args.quality,
        "background": args.background,
        # Prefer an inline image over relay-generated URLs. Some compatible
        # relays return temporary CDN URLs that are not downloadable from the
        # caller even though the generation request itself succeeded.
        "response_format": "b64_json",
    }
    if args.image_format:
        payload["output_format"] = args.image_format
    return payload


def request_bytes(
    endpoint: str,
    api_key: str,
    payload: dict[str, object],
    timeout: float,
    retries: int,
) -> tuple[bytes, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=body,
        method="POST",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json, image/*",
            "User-Agent": "academic-figure-generator/1.0",
        },
    )

    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                data = response.read()
                content_type = response.headers.get_content_type()
                return data, content_type
        except urllib.error.HTTPError as error:
            raw = error.read()
            detail = raw.decode("utf-8", errors="replace")[:1000]
            last_error = RuntimeError(f"HTTP {error.code}: {detail}")
            if error.code < 500 and error.code not in (408, 429):
                break
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            last_error = error

        if attempt < retries:
            time.sleep(min(2**attempt, 8))

    raise RuntimeError(f"Image request failed: {last_error}") from last_error


def looks_like_image(data: bytes) -> bool:
    return (
        data.startswith(IMAGE_SIGNATURES[0])
        or data.startswith(IMAGE_SIGNATURES[1])
        or (len(data) >= 12 and data.startswith(IMAGE_SIGNATURES[2]) and data[8:12] == b"WEBP")
    )


def decode_response(
    raw: bytes,
    content_type: str,
    timeout: float,
) -> tuple[bytes, str]:
    normalized_type = content_type.lower()
    if normalized_type.startswith("image/") or looks_like_image(raw):
        return raw, normalized_type or "image/unknown"

    try:
        response = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("Endpoint returned neither an image nor valid JSON") from error

    if not isinstance(response, dict):
        raise RuntimeError("Endpoint returned JSON with an unsupported top-level shape")
    if response.get("error"):
        raise RuntimeError(f"Endpoint returned an error: {response['error']}")

    data = response.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict):
        raise RuntimeError("JSON response has no data[0] image item")
    item = data[0]

    encoded = item.get("b64_json")
    if isinstance(encoded, str) and encoded:
        try:
            return base64.b64decode(encoded, validate=True), "image/unknown"
        except (ValueError, binascii.Error) as error:
            raise RuntimeError("The b64_json image payload is invalid") from error

    image_url = item.get("url")
    if isinstance(image_url, str) and image_url:
        parsed = urllib.parse.urlparse(image_url)
        if parsed.scheme == "data" and "," in image_url:
            header, encoded_data = image_url.split(",", 1)
            if ";base64" in header:
                try:
                    return base64.b64decode(encoded_data, validate=True), header[5:].split(";", 1)[0]
                except (ValueError, binascii.Error) as error:
                    raise RuntimeError("The data URL image payload is invalid") from error

        download_request = urllib.request.Request(
            image_url,
            headers={"Accept": "image/*", "User-Agent": "academic-figure-generator/1.0"},
        )
        try:
            with urllib.request.urlopen(download_request, timeout=timeout) as download:
                return download.read(), download.headers.get_content_type()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            raise RuntimeError("The image URL in the API response could not be downloaded") from error

    raise RuntimeError("JSON response has neither b64_json nor url")


def validate_image(data: bytes, content_type: str) -> None:
    if len(data) < 16:
        raise RuntimeError("Downloaded image is unexpectedly small")
    if not looks_like_image(data):
        raise RuntimeError(f"Output is not a recognized PNG, JPEG, or WebP image (type={content_type})")


def write_output(path: pathlib.Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_bytes(data)
    temporary.replace(path)


def redact_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value)
    return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))


def main() -> int:
    args = parse_args()
    try:
        args = apply_config(args)
        prompt = read_prompt(args)
        if not args.api_url:
            raise ValueError(
                f"No API URL configured. Run scripts/configure.py or edit {args.config}"
            )
        if not args.api_key:
            raise ValueError(
                f"No API key configured. Run scripts/configure.py or edit {args.config}"
            )

        endpoint = endpoint_from_value(args.api_url)
        payload = make_payload(args, prompt)
        raw, content_type = request_bytes(
            endpoint, args.api_key, payload, args.timeout, args.retries
        )
        image_data, image_type = decode_response(raw, content_type, args.timeout)
        validate_image(image_data, image_type)
        write_output(args.output, image_data)

        if not args.no_metadata:
            metadata = {
                "config": str(args.config),
                "model": args.model,
                "endpoint": redact_url(endpoint),
                "output": str(args.output),
                "size": args.size,
                "quality": args.quality,
                "background": args.background,
                "format": args.image_format,
                "prompt_file": str(args.prompt_file) if args.prompt_file else None,
                "bytes": len(image_data),
                "content_type": image_type,
            }
            args.output.with_suffix(args.output.suffix + ".json").write_text(
                json.dumps(metadata, ensure_ascii=True, indent=2) + "\n", encoding="utf-8"
            )

        print(f"Generated {args.output} ({len(image_data)} bytes)")
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
