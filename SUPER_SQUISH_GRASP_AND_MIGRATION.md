# Super Squish Grasp and Python Beast Migration

## Executive Summary

Super Squish started as a heavily advertised VS Code extension that tried to bundle:

- a VS Code command/UI layer,
- a Node/Express web dashboard,
- MCP tooling,
- a background daemon,
- a Java/Squish assistant layer,
- AI provider routing,
- test generation, code analysis, screenshots, analytics, and health checks.

The useful idea is solid: an agent-facing AI testing suite that can generate tests, inspect code, debug failures, analyze screenshots, expose MCP tools, and run as a local service. The old implementation was fragmented and partly decorative. The new canonical implementation is the single-file Python runtime:

- `super_squish.py`
- bundled one-file beast: `super_squish_beast.py`

The bundled artifact is currently `332.11 MiB`, which exceeds both the original `272 MB` target and the later â€œno less than 300MBâ€ requirement.

The Python runtime does not require the legacy VS Code, Node, or Java files to run. `super_squish.py` is the maintainable source script, and `super_squish_beast.py` is the standalone bundled artifact with embedded runtime package snapshots, rules, templates, docs, examples, and regression corpus.

## How The Original Super Squish Worked

### VS Code Extension Layer

- Entry point: `src/extension.ts`
- Declares commands in `package.json`.
- Instantiates TypeScript services for:
  - AI provider calls,
  - test generation,
  - code analysis,
  - screenshot analysis,
  - test optimization,
  - analytics,
  - MCP client,
  - daemon client.
- Starts external services by spawning npm scripts under `supersquish-web`.
- Adds a status bar, a basic webview, and a tree view.

### Node Web Layer

- Entry point: `supersquish-web/src/server.ts`
- Exposes Express routes for:
  - `/health`,
  - `/api/config`,
  - `/api/ai`,
  - `/api/test`,
  - `/api/analytics`,
  - dashboard pages.
- `supersquish-web/src/services/AIService.ts` is the strongest original component: it supports OpenAI, Anthropic, Google, and Ollama with provider selection and fallbacks.
- Test/code/debug services exist, but many outputs are template-heavy and not fully wired to project-aware validation.

### MCP Layer

- `supersquish-web/src/mcp-server.ts` implements stdio MCP.
- `supersquish-web/src/mcp-http-server.ts` implements HTTP-ish MCP endpoints.
- The extension client expects HTTP endpoints at `http://localhost:3002`.

### Daemon Layer

- `supersquish-web/src/daemon.ts` attempts to spawn the web server and monitor health.
- `src/daemon/DaemonClient.ts` controls daemon scripts from VS Code.

### Java/Squish Layer

- Path: `squish-ai-enhancement/`
- Intended as a JavaFX/Squish AI assistant/plugin.
- Includes providers and core classes, but it is not a reliable runnable backend in this worktree.

## What Worked

- Root TypeScript compiles with `npx tsc -p . --noEmit`.
- Web TypeScript compiles with `npx tsc -p supersquish-web --noEmit`.
- The web `AIService` has a real provider abstraction for OpenAI, Anthropic, Google, and Ollama.
- Some local TypeScript generators/analyzers can produce useful template output.
- The web server/dashboard shape is understandable and portable.
- The MCP tool list idea is useful.

## What Did Not Work

- The extension declared 20 commands but only registered 8.
- Multiple advertised views were declared but not fully implemented.
- MCP transport was mismatched:
  - extension client talks HTTP,
  - started script was stdio MCP.
- Daemon logic could report failure or leave orphaned processes because process state was set after the startup wait.
- Java layer lacked a Gradle wrapper, referenced missing plugin classes/resources, and had likely compile errors.
- Package bundling had no whitelist; VSIX packaging grabbed broad dependency/state content.
- Several features were placeholders, canned responses, or random/template-heavy rather than deterministic project-aware tools.
- Lint/test scripts were unreliable in this worktree due missing test runner files and dependency issues.

## Python Beast Replacement

### Canonical Runtime

- `super_squish.py`

### One-File Bundled Artifact

- `super_squish_beast.py`

The beast is self-extracting. On first run it extracts embedded runtime content to:

- `~/.supersquish/runtime/<sha256>`

It verifies and reports embedded runtime status through:

```powershell
python super_squish_beast.py doctor --json
```

## Implemented CLI Commands

The new runtime exposes the agent-facing surface directly:

- `chat`
- `analyze-code`
- `suggest`
- `review`
- `security`
- `performance`
- `docs`
- `optimize-tests`
- `generate-tests`
- `generate-suite`
- `debug`
- `screenshot`
- `templates`
- `analytics`
- `health`
- `models`
- `doctor`
- `serve`
- `mcp`
- `daemon`
- `bundle`

Global flags can be placed before or after subcommands:

- `--json`
- `--format json|markdown|text`
- `--provider`
- `--model`
- `--base-url`
- `--temperature`
- `--max-tokens`
- `--api-key-file`
- `--workspace`
- `--output`
- `--config`

## Provider Support

Implemented providers:

- `offline`
- `openai`
- `anthropic`
- `google`
- `ollama`
- `openrouter`
- `kimi_openai`
- `kimi_anthropic`

Environment variables:

- `OPENAI_API_KEY`
- `ANTHROPIC_API_KEY`
- `GOOGLE_AI_API_KEY`
- `GOOGLE_API_KEY`
- `OPENROUTER_API_KEY`
- `KIMI_API_KEY`
- `OPENAI_BASE_URL`
- `ANTHROPIC_BASE_URL`
- `OPENROUTER_BASE_URL`
- `KIMI_BASE_URL`
- `OLLAMA_BASE_URL`
- `SUPERSQUISH_PROVIDER`
- `SUPERSQUISH_MODEL`
- `SUPERSQUISH_CONFIG`
- `SUPERSQUISH_HOME`

Kimi defaults:

- OpenAI-compatible base: `https://api.kimi.com/coding/v1`
- Anthropic-compatible base: `https://api.kimi.com/coding`
- model: `kimi-for-coding`

OpenRouter default:

- `https://openrouter.ai/api/v1/chat/completions`

## Agent Usage Examples

```powershell
python super_squish.py doctor --json
python super_squish.py models --json
python super_squish.py generate-tests --file src\extension.ts --language typescript --json
python super_squish.py analyze-code --file supersquish-web\src\services\AIService.ts --json
python super_squish.py security --file super_squish.py --json
python super_squish.py performance --file super_squish.py --json
python super_squish.py docs --file super_squish.py --format markdown
python super_squish.py serve --port 3001
python super_squish.py mcp --transport stdio
python super_squish.py daemon start --port 3001
python super_squish.py daemon status --json
python super_squish.py daemon stop --json
```

Provider examples:

```powershell
$env:OPENROUTER_API_KEY="..."
python super_squish.py chat "review this project" --provider openrouter --model openai/gpt-4o-mini --json

$env:KIMI_API_KEY="..."
python super_squish.py chat "generate a regression test plan" --provider kimi_anthropic --model kimi-for-coding --json
python super_squish.py chat "generate a regression test plan" --provider kimi_openai --model kimi-for-coding --json
```

Safer one-shot Kimi testing without placing the key in the command line:

```powershell
Set-Content -Path "$env:TEMP\kimi_key.txt" -Value "sk-..." -NoNewline
python super_squish.py chat "reply exactly OK" --provider kimi_anthropic --model kimi-for-coding --api-key-file "$env:TEMP\kimi_key.txt" --json
python super_squish.py chat "reply exactly OK" --provider kimi_openai --model kimi-for-coding --api-key-file "$env:TEMP\kimi_key.txt" --json
Remove-Item "$env:TEMP\kimi_key.txt" -Force
```

## Validation Evidence

Verified current-state commands:

```powershell
python -m py_compile super_squish.py
python super_squish.py doctor --json
python super_squish.py models --json
python super_squish.py analyze-code --code "def add(a,b): return a+b" --language python --json
python super_squish.py generate-tests --code "def add(a,b): return a+b" --language python --json
python super_squish.py serve --smoke --json
python super_squish.py bundle --min-size-mib 300 --output super_squish_beast.py --json
python super_squish_beast.py doctor --json
```

Confirmed artifact sizes:

- `super_squish.py`: about `0.08 MiB`
- `super_squish_beast.py`: about `332.11 MiB`

Confirmed bundled runtime:

- embedded: `true`
- extracted file count: `1629`

## Current Caveats

- Live provider tests require user-owned API keys and/or a running Ollama server.
- Generated tests intentionally include placeholders like `module_under_test`; an agent should rewrite imports to match the target project.
- Code inspection is intentionally aggressive. It scans regex rules, generated strings, daemon helpers, bundled metadata, and self-referential analyzer code because Super Squish is designed to surface suspicious patterns for an agent to adjudicate, not silently hide them.
- The original VS Code/Node/Java plugin stack remains in the tree as legacy source, but `super_squish.py` is the canonical runtime.
- The bundled beast is intentionally huge and should not be committed to a normal upstream repo unless large-file handling is intended.

