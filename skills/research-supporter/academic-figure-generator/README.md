# Academic Figure Generator

A self-contained agent skill for generating computer science paper figures through a user-configured `gpt-image-2` OpenAI-compatible relay.

The skill is designed for system architecture diagrams, data and control-flow pipelines, technical mechanism illustrations, related-work comparisons, taxonomies, timelines, ablations, and paper overviews. It treats the image as a factual technical argument and keeps the prompt, output image, and request metadata together for reproducibility.

## Install

Copy or link this directory into the agent's skill directory, for example:

```bash
cp -R academic-figure-generator ~/.agents/skills/
```

The exact skill directory depends on the agent harness.

## Configure

Run the interactive setup once. The API key input is hidden:

```bash
python3 academic-figure-generator/scripts/configure.py
```

The private configuration is stored outside the skill repository:

- Linux and macOS: `${XDG_CONFIG_HOME:-~/.config}/academic-figure-generator/config.json`
- Windows: `%APPDATA%\\academic-figure-generator\\config.json`

On POSIX systems the file is written with mode `0600`. It stores the endpoint, API key, model, and default generation settings. `api_url` can be either the full `/images/generations` endpoint or an OpenAI-compatible `/v1` base URL. See `config.example.json` for the schema.

## Direct script usage

```bash
python3 academic-figure-generator/scripts/generate_image.py \
  --prompt-file figure.prompt.txt \
  --output figures/system-architecture.png
```

The script reads the user configuration by default. Use `--config <path>` for another profile or explicit command-line options to override non-secret settings. It accepts JSON responses containing `data[0].b64_json` or `data[0].url`, as well as direct image responses. It validates PNG, JPEG, and WebP signatures before atomically writing the output. By default it writes adjacent request metadata, without the prompt or API key.

## Accuracy boundary

Image models can still corrupt small labels, arrows, and exact geometry. The skill therefore requires a fact ledger and visual inspection. For a camera-ready figure, use the generated image as a visual draft and finalize exact labels, arrows, and geometry in SVG, Figma, Inkscape, PowerPoint, or LaTeX/TikZ when the model output does not pass the inspection gate.
