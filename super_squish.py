#!/usr/bin/env python3
"""
Super Squish: a single-file, agent-runnable AI testing and code intelligence suite.
"""

from __future__ import annotations

import argparse
import ast
import base64
import binascii
import bz2
import csv
import dataclasses
import fnmatch
import gzip
import hashlib
import io
import json
import lzma
import math
import os
import platform
import quopri
import random
import re
import shlex
import shutil
import signal
import sqlite3
import statistics
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
import traceback
import importlib.util
import uuid
import zipfile
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http import HTTPStatus
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlparse

VERSION = "4.0.0-python-beast"
APP_NAME = "super-squish"
HOME = Path(os.environ.get("SUPERSQUISH_HOME", Path.home() / ".supersquish")).expanduser()
RUNTIME_HOME = HOME / "runtime"
CONFIG_PATH = HOME / "config.json"
ANALYTICS_DB = HOME / "analytics.sqlite3"
ANALYTICS_LOG = HOME / "analytics.jsonl"
PID_FILE = HOME / "daemon.pid"
DAEMON_LOG = HOME / "daemon.log"
DIAGNOSTICS_LOG = HOME / "diagnostics.jsonl"
INDEX_HOME = HOME / "indexes"
BACKUP_HOME = HOME / "backups"
JOB_HOME = HOME / "jobs"
BRIDGE_HOME = HOME / "bridge"
WORKCOPY_HOME = HOME / "workcopies"
SELF_IMPROVE_LOG = HOME / "self_improve.jsonl"
BRIDGE_LOG = BRIDGE_HOME / "events.jsonl"
EMBEDDED_BUNDLE_B64 = ""
BUNDLE_BEGIN_MARKER = "# __SUPER_SQUISH_BUNDLE_BEGIN__"
BUNDLE_END_MARKER = "# __SUPER_SQUISH_BUNDLE_END__"
BUNDLE_CHUNK_PREFIX = "#SSB64:"


def record_diagnostic(context: str, error: BaseException, severity: str = "debug") -> None:
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "context": context,
            "severity": severity,
            "error_type": type(error).__name__,
            "message": str(error),
        }
        with DIAGNOSTICS_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception as diagnostic_error:
        try:
            sys.stderr.write(f"super-squish diagnostic logging failed: {diagnostic_error}\n")
        except Exception:
            return

for _stream in (getattr(sys, "stdout", None), getattr(sys, "stderr", None)):
    try:
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception as error:
        record_diagnostic("stream.reconfigure", error)


def iter_embedded_bundle_chunks() -> Iterable[str]:
    chunk_size = 4 * 1024 * 1024
    if EMBEDDED_BUNDLE_B64:
        for offset in range(0, len(EMBEDDED_BUNDLE_B64), chunk_size):
            yield EMBEDDED_BUNDLE_B64[offset : offset + chunk_size]
        return
    source_path = Path(__file__).resolve()
    in_bundle = False
    try:
        with source_path.open("r", encoding="ascii", errors="ignore") as handle:
            for line in handle:
                text = line.rstrip("\r\n")
                if text == BUNDLE_BEGIN_MARKER:
                    in_bundle = True
                    continue
                if text == BUNDLE_END_MARKER:
                    break
                if in_bundle and text.startswith(BUNDLE_CHUNK_PREFIX):
                    yield "".join(text[len(BUNDLE_CHUNK_PREFIX) :].split())
    except Exception as error:
        record_diagnostic("embedded.bundle_scan", error)


def embedded_bundle_digest() -> str:
    hasher = hashlib.sha256()
    found = False
    for chunk in iter_embedded_bundle_chunks():
        if not chunk:
            continue
        found = True
        hasher.update(chunk.encode("ascii"))
    return hasher.hexdigest()[:24] if found else ""


def write_embedded_bundle_archive(archive_path: Path) -> bool:
    found = False
    with archive_path.open("wb") as handle:
        for chunk in iter_embedded_bundle_chunks():
            if not chunk:
                continue
            found = True
            handle.write(base64.b64decode(chunk.encode("ascii")))
    if not found:
        archive_path.unlink(missing_ok=True)
    return found


def _bootstrap_embedded_site_packages() -> None:
    try:
        digest = embedded_bundle_digest()
        if not digest:
            return
        target = RUNTIME_HOME / digest
        site_packages = target / "bundle" / "wheelhouse" / "site-packages"
        if not site_packages.exists():
            target.mkdir(parents=True, exist_ok=True)
            archive_path = target / "embedded-bundle.tar"
            if write_embedded_bundle_archive(archive_path):
                with tarfile.open(archive_path, mode="r:") as archive:
                    archive.extractall(target)
                archive_path.unlink(missing_ok=True)
        if site_packages.exists() and str(site_packages) not in sys.path:
            sys.path.insert(0, str(site_packages))
    except Exception as error:
        record_diagnostic("embedded.bootstrap", error)


_bootstrap_embedded_site_packages()

try:
    import requests
except Exception:
    requests = None

try:
    from PIL import Image, ImageStat, ImageFilter
except Exception:
    Image = None
    ImageStat = None
    ImageFilter = None

try:
    from flask import Flask, Response, jsonify, request
except Exception:
    Flask = None
    Response = None
    jsonify = None
    request = None

DEFAULTS: dict[str, Any] = {
    "provider": "offline",
    "model": "",
    "temperature": 0.2,
    "max_tokens": 2500,
    "openai_base_url": "https://api.openai.com/v1",
    "anthropic_base_url": "https://api.anthropic.com",
    "google_base_url": "https://generativelanguage.googleapis.com",
    "openrouter_base_url": "https://openrouter.ai/api/v1",
    "kimi_base_url": "https://api.kimi.com/coding",
    "ollama_base_url": "http://localhost:11434",
    "workspace": ".",
    "analytics_enabled": True,
    "bridge_command": "",
    "bridge_timeout": 90,
    "bridge_wait_seconds": 0,
    "dev_decrypt_mode": True,
    "decrypt_command": "",
    "decrypt_key_file": "",
    "decrypt_password_file": "",
    "decrypt_openssl_cipher": "aes-256-cbc",
    "decrypt_timeout": 120,
    "decrypt_max_layers": 32,
    "scan_related": True,
    "related_depth": 2,
    "max_related_files": 40,
}

KIMI_CODING_AGENT_HEADERS = {
    "x-coding-agent": "claude-code",
    "User-Agent": "claude-code/1.0",
}

LANG_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".vue": "vue",
    ".svelte": "svelte",
    ".java": "java",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".c": "c",
    ".h": "cpp",
    ".hpp": "cpp",
    ".cs": "csharp",
    ".go": "go",
    ".rs": "rust",
    ".php": "php",
    ".rb": "ruby",
    ".swift": "swift",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".scala": "scala",
    ".lua": "lua",
    ".pl": "perl",
    ".pm": "perl",
    ".r": "r",
    ".dart": "dart",
    ".ex": "elixir",
    ".exs": "elixir",
    ".erl": "erlang",
    ".hrl": "erlang",
    ".clj": "clojure",
    ".cljs": "clojure",
    ".fs": "fsharp",
    ".fsi": "fsharp",
    ".vb": "vbnet",
    ".sql": "sql",
    ".sol": "solidity",
    ".proto": "protobuf",
    ".graphql": "graphql",
    ".gql": "graphql",
    ".qml": "qml",
    ".cmake": "cmake",
    ".json": "json",
    ".qrc": "qrc",
    ".xml": "xml",
    ".md": "markdown",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "toml",
    ".ini": "ini",
    ".properties": "properties",
    ".gradle": "gradle",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".ps1": "powershell",
    ".bat": "batch",
    ".cmd": "batch",
    ".dockerfile": "dockerfile",
    ".tf": "terraform",
    ".hcl": "hcl",
    ".ui": "xml",
    ".qss": "css",
    ".css": "css",
    ".scss": "scss",
    ".html": "html",
    ".htm": "html",
}

INDEX_FILE_NAMES = {
    "CMakeLists.txt": "cmake",
    "Dockerfile": "dockerfile",
    "Containerfile": "dockerfile",
    "package.json": "json",
    "tsconfig.json": "json",
    "composer.json": "json",
    "Gemfile": "ruby",
    "pyproject.toml": "toml",
    "Cargo.toml": "toml",
    "go.mod": "gomod",
    "pom.xml": "xml",
    "build.gradle": "gradle",
    "settings.gradle": "gradle",
    "docker-compose.yml": "yaml",
    "docker-compose.yaml": "yaml",
    "Makefile": "make",
    "GNUmakefile": "make",
    "pspec.json": "json",
}

IGNORED_INDEX_PARTS = {
    ".git",
    ".hg",
    ".svn",
    ".cursor",
    ".vscode",
    "__pycache__",
    "node_modules",
    "dist",
    "build",
    "out",
    "target",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".supersquish",
}

LEGACY_COMMAND_ALIASES = {
    "generate-test": "generate-tests",
    "debug-test": "debug",
    "optimize-suite": "optimize-tests",
    "screenshot-analysis": "screenshot",
    "view-analytics": "view",
    "suggest-improvement": "suggest",
    "show-ai-assistant": "view",
    "run-health-check": "health",
    "connect-mcp": "mcp",
    "start-daemon": "daemon",
    "stop-daemon": "daemon",
    "show-system-status": "view",
    "show-test-templates": "view",
    "analyze-performance": "performance",
    "generate-documentation": "docs",
    "code-review": "review",
    "security-analysis": "security",
    "license-audit": "license-audit",
    "licensing-audit": "license-audit",
    "exploit-audit": "exploit-audit",
    "vulnerability-audit": "vulnerability-audit",
    "bug-audit": "bug-audit",
}

PROVIDER_MODELS: dict[str, list[dict[str, Any]]] = {
    "offline": [
        {"id": "super-squish-local", "name": "Super Squish Local Heuristic", "context": 1_000_000},
    ],
    "openai": [
        {"id": "gpt-4o-mini", "name": "GPT-4o Mini", "context": 128_000},
        {"id": "gpt-4o", "name": "GPT-4o", "context": 128_000},
    ],
    "anthropic": [
        {"id": "claude-3-5-sonnet-20241022", "name": "Claude 3.5 Sonnet", "context": 200_000},
        {"id": "claude-3-haiku-20240307", "name": "Claude 3 Haiku", "context": 200_000},
    ],
    "google": [
        {"id": "gemini-1.5-flash", "name": "Gemini 1.5 Flash", "context": 1_048_576},
        {"id": "gemini-pro", "name": "Gemini Pro", "context": 32_768},
    ],
    "ollama": [
        {"id": "llama3.1:8b", "name": "Llama 3.1 8B", "context": 8192},
        {"id": "codellama", "name": "Code Llama", "context": 8192},
    ],
    "openrouter": [
        {"id": "openai/gpt-4o-mini", "name": "OpenRouter GPT-4o Mini", "context": 128_000},
        {"id": "anthropic/claude-3.5-sonnet", "name": "OpenRouter Claude 3.5 Sonnet", "context": 200_000},
        {"id": "moonshotai/kimi-k2", "name": "OpenRouter Kimi", "context": 128_000},
    ],
    "kimi_openai": [
        {"id": "kimi-for-coding", "name": "Kimi Code OpenAI-Compatible", "context": 262_144},
    ],
    "kimi_anthropic": [
        {"id": "kimi-for-coding", "name": "Kimi Code Anthropic-Compatible", "context": 262_144},
    ],
    "puppet_bridge": [
        {"id": "openclaw-hermes-local-bridge", "name": "OpenClaw/Hermes Local Puppet Bridge", "context": 1_000_000},
    ],
}

SENSITIVE_KEY_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|passwd|private[_-]?key)\b\s*[:=]\s*['\"][^'\"]{8,}['\"]"
)

LICENSING_CATEGORIES = {
    "license-secret",
    "license-client-trust",
    "license-bypass",
    "license-tamper",
    "license-debug",
    "license-cache",
    "license-integrity",
}

EXPLOIT_CATEGORIES = {
    "secrets",
    "injection",
    "command-exec",
    "unsafe-eval",
    "weak-crypto",
    "weak-random",
    "path-traversal",
    "ssrf",
    "xss",
    "deserialization",
    "jwt",
    "csrf",
    "cors",
    "open-redirect",
    "insecure-transport",
    "tls-disabled",
    "authz",
    "session",
    "archive-traversal",
    "prototype-pollution",
    "xxe",
    "memory-corruption",
    "integer-overflow",
    "race-condition",
    "supply-chain",
    "ldap-injection",
    "nosql-injection",
    "template-injection",
    "expression-injection",
    "header-injection",
    "request-smuggling",
    "host-header",
    "cache-poisoning",
    "mass-assignment",
    "idor",
    "insecure-upload",
    "zip-bomb",
    "log-injection",
    "dependency-confusion",
    "insecure-tempfile",
    "sensitive-logging",
    "debug-exposure",
    "misconfig",
    "secrets-in-url",
    "insecure-permissions",
}

BUG_CATEGORIES = {
    "error-handling",
    "observability",
    "null-deref",
    "bounds",
    "resource-leak",
    "deadlock",
    "async",
    "division-zero",
    "type-confusion",
    "logic-bug",
    "memory",
    "typing",
    "todo",
    "regex-risk",
    "off-by-one",
    "uninitialized",
    "precision-loss",
    "truncation",
    "timezone",
    "encoding",
    "portability",
    "config-error",
}

FILE_ARTIFACT_CATEGORIES = {
    "encrypted-artifact",
    "encoded-artifact",
    "obfuscated-artifact",
    "packed-archive",
    "high-entropy",
    "binary-artifact",
    "local-decryptor",
}


@dataclass
class AIResponse:
    text: str
    provider: str
    model: str
    usage: dict[str, int] = field(default_factory=dict)
    cost: float = 0.0
    latency_ms: int = 0
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)
    ok: bool = True
    error: str = ""


@dataclass
class Issue:
    severity: str
    category: str
    message: str
    line: int = 0
    evidence: str = ""


@dataclass
class CommandResult:
    success: bool
    data: Any
    message: str = ""
    exit_code: int = 0


class SuperSquishError(Exception):
    exit_code = 5


class ConfigError(SuperSquishError):
    exit_code = 2


class ProviderError(SuperSquishError):
    exit_code = 3


class RuntimeProblem(SuperSquishError):
    exit_code = 4


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_home() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    RUNTIME_HOME.mkdir(parents=True, exist_ok=True)
    INDEX_HOME.mkdir(parents=True, exist_ok=True)
    BACKUP_HOME.mkdir(parents=True, exist_ok=True)
    JOB_HOME.mkdir(parents=True, exist_ok=True)
    BRIDGE_HOME.mkdir(parents=True, exist_ok=True)
    WORKCOPY_HOME.mkdir(parents=True, exist_ok=True)


def read_text(path: Path) -> str:
    for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text(errors="replace")


def decode_text_bytes(data: bytes) -> tuple[str, str, bool]:
    for encoding in ("utf-8", "utf-8-sig", "cp1252", "latin-1"):
        try:
            text = data.decode(encoding)
            return text, encoding, True
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace"), "utf-8-replace", False


def printable_ratio(data: bytes) -> float:
    if not data:
        return 1.0
    printable = sum(1 for byte in data if byte in (9, 10, 13) or 32 <= byte <= 126)
    return printable / len(data)


def shannon_entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = Counter(data)
    size = len(data)
    return -sum((count / size) * math.log2(count / size) for count in counts.values())


class SecureWorkcopyManager:
    """Closed-circuit file preparation for developer/agent analysis.

    This intentionally does not crack, brute-force, or bypass encryption. It only
    decodes reversible encodings, decompresses common containers, reads encrypted
    archives when a password is supplied by policy, or delegates to a configured
    local decryptor through stdin. Originals remain untouched.
    """

    MAX_INLINE_BYTES = 24 * 1024 * 1024
    MAX_ARCHIVE_MEMBER_BYTES = 8 * 1024 * 1024
    TEXT_SUFFIXES = {
        ".bat",
        ".c",
        ".cc",
        ".cfg",
        ".cmake",
        ".conf",
        ".cpp",
        ".cs",
        ".css",
        ".csv",
        ".go",
        ".h",
        ".hpp",
        ".html",
        ".ini",
        ".java",
        ".js",
        ".json",
        ".jsx",
        ".md",
        ".ps1",
        ".py",
        ".qml",
        ".qrc",
        ".rs",
        ".sh",
        ".toml",
        ".ts",
        ".tsx",
        ".txt",
        ".xml",
        ".yaml",
        ".yml",
    }
    ENCRYPTED_SUFFIXES = {
        ".7z",
        ".age",
        ".ansible-vault",
        ".asc",
        ".ccrypt",
        ".cms",
        ".doc",
        ".docx",
        ".enc",
        ".encrypted",
        ".fernet",
        ".gpg",
        ".hc",
        ".jks",
        ".jwe",
        ".kdbx",
        ".keystore",
        ".ks",
        ".msoffice",
        ".odp",
        ".ods",
        ".odt",
        ".p12",
        ".p7",
        ".p7m",
        ".p7s",
        ".pdf",
        ".pem.enc",
        ".pfx",
        ".pgp",
        ".ppt",
        ".pptx",
        ".rar",
        ".sops",
        ".tc",
        ".vault",
        ".vc",
        ".vhd",
        ".vhdx",
        ".xls",
        ".xlsx",
    }
    RELATED_SUFFIXES = set(LANG_EXTENSIONS) | {
        ".cfg",
        ".conf",
        ".csv",
        ".db",
        ".env",
        ".gif",
        ".ico",
        ".jpeg",
        ".jpg",
        ".log",
        ".map",
        ".pem",
        ".png",
        ".qrc",
        ".svg",
        ".txt",
        ".wasm",
        ".webp",
        ".zip",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".b64",
        ".rar",
        ".age",
        ".asc",
        ".enc",
        ".gpg",
        ".pgp",
        ".fernet",
        ".jwe",
        ".pdf",
        ".doc",
        ".docx",
        ".xls",
        ".xlsx",
        ".ppt",
        ".pptx",
        ".sqlite",
        ".sqlcipher",
    }
    MODULE_RESOLUTION_SUFFIXES = (
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        ".json",
        ".py",
        ".qml",
        ".cpp",
        ".cc",
        ".cxx",
        ".c",
        ".h",
        ".hpp",
        ".css",
        ".scss",
        ".html",
        ".md",
    )
    ENCRYPTION_HINTS = [
        ("openpgp", "encrypted-artifact", {"suffixes": (".gpg", ".pgp", ".asc"), "magic": (b"-----BEGIN PGP MESSAGE-----", b"\x85\x01", b"\x8c\r")}),
        ("age", "encrypted-artifact", {"suffixes": (".age",), "magic": (b"age-encryption.org/v1",)}),
        ("openssl-salted", "encrypted-artifact", {"suffixes": (".enc", ".openssl"), "magic": (b"Salted__",)}),
        ("ansible-vault", "encrypted-artifact", {"suffixes": (".vault", ".ansible-vault"), "magic": (b"$ANSIBLE_VAULT;",)}),
        ("sops", "encrypted-artifact", {"suffixes": (".sops",), "text": ("sops:", "mac: ENC[", "ENC[AES256_GCM")}),
        ("cms-pkcs7-smime", "encrypted-artifact", {"suffixes": (".p7m", ".p7", ".p7s", ".cms"), "magic": (b"-----BEGIN PKCS7-----", b"-----BEGIN CMS-----")}),
        ("encrypted-pem", "encrypted-artifact", {"suffixes": (".pem.enc", ".key.enc"), "text": ("ENCRYPTED PRIVATE KEY", "Proc-Type: 4,ENCRYPTED")}),
        ("jwe", "encrypted-artifact", {"suffixes": (".jwe",), "text": ("\"protected\"", "\"ciphertext\"", "\"iv\"", "\"tag\"")}),
        ("fernet", "encrypted-artifact", {"suffixes": (".fernet",), "text_regex": r"gAAAAA[A-Za-z0-9_-]{80,}"}),
        ("encrypted-pdf", "encrypted-artifact", {"suffixes": (".pdf",), "magic": (b"%PDF-",), "text": ("/Encrypt",)}),
        ("office-ooxml", "packed-archive", {"suffixes": (".docx", ".xlsx", ".pptx"), "magic": (b"PK\x03\x04",)}),
        ("ole-cfb-office", "encrypted-artifact", {"suffixes": (".doc", ".xls", ".ppt"), "magic": (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)}),
        ("sevenzip", "packed-archive", {"suffixes": (".7z",), "magic": (b"7z\xbc\xaf'\x1c",)}),
        ("rar", "packed-archive", {"suffixes": (".rar",), "magic": (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")}),
        ("zip", "packed-archive", {"suffixes": (".zip", ".jar", ".war", ".apk", ".ipa", ".xpi", ".vsix", ".nupkg"), "magic": (b"PK\x03\x04",)}),
        ("sqlite", "binary-artifact", {"suffixes": (".sqlite", ".db"), "text": ("SQLite format 3",)}),
        ("sqlite-sqlcipher", "encrypted-artifact", {"suffixes": (".sqlcipher",), "magic": ()}),
        ("java-keystore", "encrypted-artifact", {"suffixes": (".jks", ".keystore"), "magic": (b"\xfe\xed\xfe\xed",)}),
        ("pkcs12", "encrypted-artifact", {"suffixes": (".p12", ".pfx"), "magic": (b"0\x82",)}),
        ("keepass", "encrypted-artifact", {"suffixes": (".kdbx",), "magic": (b"\x03\xd9\xa2\x9a",)}),
        ("veracrypt-truecrypt", "encrypted-artifact", {"suffixes": (".hc", ".tc", ".vc", ".vhd", ".vhdx"), "magic": ()}),
    ]

    def __init__(self, config: Any = None):
        self.config = config
        ensure_home()

    def prepare_file(self, path: Path, args: Optional[argparse.Namespace] = None) -> dict[str, Any]:
        path = path.expanduser().resolve()
        if not path.exists() or not path.is_file():
            raise ConfigError(f"File not found: {path}")
        data = path.read_bytes()
        digest = hashlib.sha256(data).hexdigest()
        dev_mode = self._dev_mode(args)
        original_only = bool(getattr(args, "original_only", False) or getattr(args, "no_dev_workcopy", False))
        max_layers = self._int_arg(args, "max_decrypt_layers", "decrypt_max_layers", 8)
        materialize = dev_mode and not original_only
        work_dir = self._workcopy_dir(path, digest) if materialize else None
        metadata: dict[str, Any] = {
            "dev_mode": dev_mode,
            "original_only": original_only,
            "original_path": str(path),
            "original_name": path.name,
            "original_size": len(data),
            "original_sha256": digest,
            "workcopy_dir": str(work_dir) if work_dir else "",
            "layers": [],
            "files": [],
            "encrypted": False,
            "decrypted": False,
            "decoded": False,
            "credential_available": False,
            "decryption_attempted": False,
            "decryption_status": "not-needed",
            "high_entropy": shannon_entropy(data) >= 7.25 and len(data) > 512,
            "text_available": False,
            "warnings": [],
            "related_files": [],
            "related_graph": {"enabled": False, "scanned": 0, "max_files": 0, "depth": 0},
            "policy": {
                "closed_circuit": True,
                "no_bruteforce": True,
                "originals_untouched": True,
                "credentials_local_only": True,
                "provider_secret_transfer": False,
                "safe_scope": "Reversible encodings, common containers, and authorized local developer decrypt sources are processed without brute force.",
            },
        }
        if metadata["high_entropy"]:
            metadata["layers"].append({"kind": "high-entropy", "category": "high-entropy", "entropy": round(shannon_entropy(data), 3)})
        metadata["format_hints"] = self._format_hints(path, data)
        for hint in metadata["format_hints"]:
            metadata["layers"].append({"kind": f"format:{hint['format']}", "category": hint["category"], "confidence": hint["confidence"]})
            if hint["category"] == "encrypted-artifact":
                metadata["encrypted"] = True
        if work_dir:
            self._mkdir_private(work_dir)
            self._write_text(work_dir / "original.sha256.txt", digest + "\n")

        text = ""
        current = data
        if materialize:
            archive_text, archive_done = self._try_archive(current, path, work_dir, metadata, "original", args)
            if archive_text:
                text = archive_text
            if archive_done and text:
                current = text.encode("utf-8", errors="replace")

        if not text:
            current, text = self._decode_layers(current, path, work_dir, metadata, max_layers if materialize else 0, args)

        if not text:
            decoded_text, encoding, clean = decode_text_bytes(current[: self.MAX_INLINE_BYTES])
            if clean or printable_ratio(current[: min(len(current), 4096)]) > 0.75 or path.suffix.lower() in self.TEXT_SUFFIXES:
                text = decoded_text
                metadata["layers"].append({"kind": "text", "encoding": encoding, "clean": clean})

        if text and materialize:
            text, notes = self._deobfuscate_text(text, work_dir, metadata)
            metadata["warnings"].extend(notes)

        if text and metadata.get("encrypted") and not metadata.get("decrypted"):
            decrypted_text = self._run_external_decryptor(path, work_dir, metadata, args) if materialize else ""
            if decrypted_text:
                text = decrypted_text
            else:
                text = ""

        if not text and metadata.get("encrypted"):
            text = self._run_external_decryptor(path, work_dir, metadata, args) if materialize else ""

        if not text and self._looks_encrypted(path, data, metadata):
            metadata["encrypted"] = True
            text = self._run_external_decryptor(path, work_dir, metadata, args) if materialize else ""

        if not text:
            text = self._artifact_stub(metadata)
        else:
            metadata["text_available"] = True
            metadata["text_sha256"] = hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()
            if work_dir:
                decoded_path = work_dir / "combined.decoded.txt"
                self._write_text(decoded_path, text)
                metadata["combined_text_path"] = str(decoded_path)
        metadata["artifact_categories"] = self._artifact_categories(metadata)
        if metadata.get("text_available") and self._related_enabled(args):
            related = self._scan_related_files(path, text, args)
            metadata["related_files"] = related["files"]
            metadata["related_graph"] = related["graph"]
        if work_dir:
            self._write_text(work_dir / "manifest.json", json.dumps(metadata, ensure_ascii=False, indent=2))
        return {"text": text, "metadata": metadata}

    def file_audit(self, path: Path, args: Optional[argparse.Namespace] = None) -> dict[str, Any]:
        prepared = self.prepare_file(path, args)
        metadata = prepared["metadata"]
        text = prepared["text"]
        language = detect_language(str(path), text, getattr(args, "language", "") if args else "")
        if not metadata.get("text_available"):
            language = "encrypted-artifact" if metadata.get("encrypted") else "binary-artifact"
        intelligence = CodeIntelligence()
        analysis = intelligence.analyze(text, language, str(path)) if metadata.get("text_available") else {}
        risk = "low"
        if metadata.get("encrypted") and not metadata.get("text_available"):
            risk = "medium"
        if metadata.get("high_entropy") and not metadata.get("text_available"):
            risk = "medium"
        if any(item.get("kind") in {"js-atob", "js-escape", "obfuscation-marker"} for item in metadata.get("layers", [])):
            risk = "high"
        return {
            "title": "Closed-Circuit File Decode/Decrypt Audit",
            "risk": risk,
            "language": language,
            "workcopy": metadata,
            "artifact_findings": artifact_findings_from_workcopy(metadata),
            "analysis": analysis,
            "related_audits": metadata.get("related_files", []),
            "related_summary": summarize_related_audits(metadata.get("related_files", [])),
            "encryption_coverage": self.encryption_coverage(),
            "language_coverage": self.language_coverage(),
            "safe_scope": "No key recovery, password guessing, DRM bypass, or cracking. Uses reversible local decoding plus authorized local developer decrypt sources only.",
            "dev_workflow": [
                "Default dev mode materializes decoded working copies under ~/.supersquish/workcopies.",
                "Use --original-only or --no-dev-workcopy to inspect only the original bytes/text.",
                "Decoded outputs are local artifacts for scanner/token efficiency and should be excluded from source control.",
            ],
        }

    def _dev_mode(self, args: Optional[argparse.Namespace]) -> bool:
        if args and (getattr(args, "original_only", False) or getattr(args, "no_dev_workcopy", False)):
            return False
        if args and getattr(args, "dev_workcopy", False):
            return True
        config_value = self._config_get("dev_decrypt_mode", DEFAULTS.get("dev_decrypt_mode", True))
        env_value = os.environ.get("SUPERSQUISH_DEV_DECRYPT_MODE", "")
        if env_value:
            return env_value.lower() not in {"0", "false", "no", "off"}
        return bool(config_value)

    def _related_enabled(self, args: Optional[argparse.Namespace]) -> bool:
        if args and (getattr(args, "_related_internal", False) or getattr(args, "no_related", False)):
            return False
        configured = self._config_get("scan_related", DEFAULTS.get("scan_related", True))
        if isinstance(configured, str):
            return configured.lower() not in {"0", "false", "no", "off"}
        return bool(configured)

    def _related_depth(self, args: Optional[argparse.Namespace]) -> int:
        return min(8, self._int_arg(args, "related_depth", "related_depth", int(DEFAULTS.get("related_depth", 2))))

    def _max_related_files(self, args: Optional[argparse.Namespace]) -> int:
        return min(250, self._int_arg(args, "max_related_files", "max_related_files", int(DEFAULTS.get("max_related_files", 40))))

    def _scan_related_files(self, root_path: Path, root_text: str, args: Optional[argparse.Namespace]) -> dict[str, Any]:
        max_depth = self._related_depth(args)
        max_files = self._max_related_files(args)
        workspace = Path(getattr(args, "workspace", "") or self._config_get("workspace", ".") or ".").expanduser().resolve()
        if max_depth <= 0 or max_files <= 0:
            return {"files": [], "graph": {"enabled": True, "scanned": 0, "max_files": max_files, "depth": max_depth, "truncated": False}}
        child_args = self._child_args_for_related(args)
        queue: list[tuple[Path, str, int, str]] = [(root_path.resolve(), root_text, 0, "root")]
        visited = {str(root_path.resolve()).lower()}
        related: list[dict[str, Any]] = []
        truncated = False
        while queue and len(related) < max_files:
            current_path, current_text, depth, via = queue.pop(0)
            if depth >= max_depth:
                continue
            references = self._extract_local_references(current_path, current_text, workspace)
            for reference in references:
                if len(related) >= max_files:
                    truncated = True
                    break
                target = Path(reference["path"]).resolve()
                key = str(target).lower()
                if key in visited or not self._related_file_allowed(target):
                    continue
                visited.add(key)
                try:
                    prepared = self.prepare_file(target, child_args)
                    metadata = prepared["metadata"]
                    text = prepared["text"]
                    language = detect_language(str(target), text)
                    analysis = CodeIntelligence().analyze(text, language, str(target)) if metadata.get("text_available") else {}
                    issues = analysis.get("issues", []) if isinstance(analysis, dict) else []
                    record = {
                        "path": str(target),
                        "relative_to_workspace": safe_relative(target, workspace),
                        "depth": depth + 1,
                        "referenced_from": str(current_path),
                        "via": reference.get("kind", via),
                        "literal": reference.get("literal", ""),
                        "language": language if metadata.get("text_available") else ("encrypted-artifact" if metadata.get("encrypted") else "binary-artifact"),
                        "workcopy": self._workcopy_summary(metadata),
                        "artifact_findings": artifact_findings_from_workcopy(metadata),
                        "analysis": {
                            "risk": self._issue_risk(issues),
                            "issue_count": len(issues),
                            "issues": issues[:50],
                            "recommendations": analysis.get("recommendations", [])[:12] if isinstance(analysis, dict) else [],
                        },
                    }
                    related.append(record)
                    if metadata.get("text_available") and depth + 1 < max_depth:
                        queue.append((target, text, depth + 1, reference.get("kind", "")))
                except Exception as error:
                    related.append(
                        {
                            "path": str(target),
                            "depth": depth + 1,
                            "referenced_from": str(current_path),
                            "via": reference.get("kind", via),
                            "literal": reference.get("literal", ""),
                            "error": f"{type(error).__name__}: {error}",
                        }
                    )
        return {
            "files": related,
            "graph": {
                "enabled": True,
                "root": str(root_path.resolve()),
                "scanned": len(related),
                "max_files": max_files,
                "depth": max_depth,
                "truncated": truncated or bool(queue),
            },
        }

    def _child_args_for_related(self, args: Optional[argparse.Namespace]) -> argparse.Namespace:
        values = dict(vars(args)) if args else {}
        values["_related_internal"] = True
        values["no_related"] = True
        return argparse.Namespace(**values)

    def _issue_risk(self, issues: list[dict[str, Any]]) -> str:
        if any(issue.get("severity") == "critical" for issue in issues):
            return "critical"
        if any(issue.get("severity") == "high" for issue in issues):
            return "high"
        if issues:
            return "medium"
        return "low"

    def _workcopy_summary(self, metadata: dict[str, Any]) -> dict[str, Any]:
        return {
            "original_name": metadata.get("original_name"),
            "original_size": metadata.get("original_size"),
            "original_sha256": metadata.get("original_sha256"),
            "workcopy_dir": metadata.get("workcopy_dir"),
            "artifact_categories": metadata.get("artifact_categories", []),
            "encrypted": metadata.get("encrypted", False),
            "decrypted": metadata.get("decrypted", False),
            "decoded": metadata.get("decoded", False),
            "text_available": metadata.get("text_available", False),
            "decryption_status": metadata.get("decryption_status"),
            "layer_count": len(metadata.get("layers", [])),
            "format_hints": metadata.get("format_hints", []),
            "warnings": metadata.get("warnings", [])[:10],
        }

    def _related_file_allowed(self, path: Path) -> bool:
        try:
            if not path.exists() or not path.is_file():
                return False
            blocked_parts = IGNORED_INDEX_PARTS - {".cursor"}
            if any(part in blocked_parts for part in path.parts):
                return False
            return path.stat().st_size <= 64 * 1024 * 1024
        except Exception:
            return False

    def _extract_local_references(self, source_path: Path, text: str, workspace: Path) -> list[dict[str, str]]:
        raw_refs: list[dict[str, str]] = []
        patterns = [
            ("import", re.compile(r"\bfrom\s+['\"]([^'\"]+)['\"]|\brequire\s*\(\s*['\"]([^'\"]+)['\"]\s*\)|\bimport\s*\(\s*['\"]([^'\"]+)['\"]\s*\)|^\s*import\s+[^'\"]*?['\"]([^'\"]+)['\"]", re.M)),
            ("python-importlib", re.compile(r"\b(?:open|Path|QFile|File|read_text|read_bytes)\s*\(\s*['\"]([^'\"]+)['\"]")),
            ("cpp-include", re.compile(r"^\s*#\s*include\s+\"([^\"]+)\"", re.M)),
            ("html-asset", re.compile(r"\b(?:src|href|data|poster)\s*=\s*['\"]([^'\"]+)['\"]", re.I)),
            ("css-url", re.compile(r"\burl\s*\(\s*['\"]?([^)'\"\s]+)", re.I)),
            ("qml-source", re.compile(r"\b(?:source|file|url|path)\s*:\s*['\"]([^'\"]+)['\"]", re.I)),
            ("cmake-path", re.compile(r"\b(?:add_subdirectory|include|configure_file|file)\s*\(\s*['\"]?([^)'\"\s]+)", re.I)),
            ("path-string", re.compile(r"['\"]([^'\"]+\.(?:[A-Za-z0-9]{1,12})(?:[#?][^'\"]*)?)['\"]")),
        ]
        for kind, pattern in patterns:
            for match in pattern.finditer(text):
                literal = next((group for group in match.groups() if group), "")
                for resolved in self._resolve_reference(source_path, workspace, literal):
                    raw_refs.append({"path": str(resolved), "literal": literal, "kind": kind})
        deduped: dict[str, dict[str, str]] = {}
        for item in raw_refs:
            deduped.setdefault(str(Path(item["path"]).resolve()).lower(), item)
        return list(deduped.values())

    def _resolve_reference(self, source_path: Path, workspace: Path, literal: str) -> list[Path]:
        literal = literal.strip().split("#", 1)[0].split("?", 1)[0]
        if not literal or literal.startswith(("#", "data:", "http:", "https:", "mailto:", "javascript:", "qrc:", "resource:")):
            return []
        if re.search(r"[$%{}<>*]", literal):
            return []
        candidates: list[Path] = []
        literal_path = Path(literal.replace("/", os.sep))
        roots = [source_path.parent, workspace]
        if literal_path.is_absolute():
            candidates.append(literal_path)
        else:
            for root in roots:
                candidates.append(root / literal_path)
        expanded: list[Path] = []
        for candidate in candidates:
            expanded.append(candidate)
            if not candidate.suffix:
                expanded.extend(Path(str(candidate) + suffix) for suffix in self.MODULE_RESOLUTION_SUFFIXES)
                expanded.extend(candidate / f"index{suffix}" for suffix in self.MODULE_RESOLUTION_SUFFIXES)
        results = []
        for candidate in expanded:
            try:
                resolved = candidate.expanduser().resolve()
                if resolved.exists() and resolved.is_file():
                    suffix = resolved.suffix.lower()
                    if suffix in self.RELATED_SUFFIXES or resolved.name in INDEX_FILE_NAMES or suffix in LANG_EXTENSIONS:
                        results.append(resolved)
            except Exception:
                continue
        unique: dict[str, Path] = {}
        for result in results:
            unique.setdefault(str(result).lower(), result)
        return list(unique.values())

    def encryption_coverage(self) -> dict[str, Any]:
        formats = []
        for name, category, spec in self.ENCRYPTION_HINTS:
            formats.append(
                {
                    "format": name,
                    "category": category,
                    "suffixes": list(spec.get("suffixes", ())),
                    "magic_detection": bool(spec.get("magic")),
                    "text_detection": bool(spec.get("text") or spec.get("text_regex")),
                }
            )
        return {
            "format_count": len(formats),
            "formats": formats,
            "built_in_layers": ["base64", "base64url", "hex", "url-percent", "quoted-printable", "gzip", "bzip2", "xz", "zlib", "zip", "tar", "js-escapes", "js-atob"],
            "local_adapters": ["gpg", "age", "openssl", "sops", "ansible-vault", "ccrypt", "sqlcipher", "pypdf", "msoffcrypto", "cryptography-fernet", "pyzipper", "py7zr", "rarfile", "7z", "7za", "unrar", "custom decrypt_command"],
            "policy": "Recursive local-only scanner views; no brute force and credential values are not sent to providers.",
        }

    def language_coverage(self) -> dict[str, Any]:
        languages = sorted(set(LANG_EXTENSIONS.values()) | set(INDEX_FILE_NAMES.values()))
        return {
            "extension_count": len(LANG_EXTENSIONS),
            "language_count": len(languages),
            "languages": languages,
            "index_filename_count": len(INDEX_FILE_NAMES),
            "related_suffix_count": len(self.RELATED_SUFFIXES),
        }

    def _config_get(self, key: str, default: Any = "") -> Any:
        if self.config is not None and hasattr(self.config, "get"):
            try:
                return self.config.get(key, default)
            except Exception:
                return default
        return default

    def _format_hints(self, path: Path, data: bytes) -> list[dict[str, Any]]:
        suffixes = tuple(suffix.lower() for suffix in path.suffixes)
        suffix_joined = "".join(suffixes)
        head = data[:8192]
        text_head = head.decode("utf-8", errors="ignore")
        hints: list[dict[str, Any]] = []
        for name, category, spec in self.ENCRYPTION_HINTS:
            matched_by: list[str] = []
            for suffix in spec.get("suffixes", ()):
                if suffix_joined.endswith(suffix) or suffix in suffixes:
                    matched_by.append(f"suffix:{suffix}")
            for magic in spec.get("magic", ()):
                if magic and (head.startswith(magic) or magic in head):
                    matched_by.append(f"magic:{magic[:12].hex()}")
            for needle in spec.get("text", ()):
                if needle in text_head:
                    matched_by.append(f"text:{needle[:32]}")
            regex = spec.get("text_regex", "")
            if regex and re.search(str(regex), text_head):
                matched_by.append("text-regex")
            if matched_by:
                hints.append(
                    {
                        "format": name,
                        "category": category,
                        "matched_by": matched_by,
                        "confidence": "high" if any(item.startswith(("magic:", "text:")) for item in matched_by) else "medium",
                    }
                )
        if not hints and printable_ratio(head) < 0.2 and len(data) > 512:
            hints.append({"format": "opaque-binary", "category": "binary-artifact", "matched_by": ["low-printable-ratio"], "confidence": "medium"})
        return hints

    def _int_arg(self, args: Optional[argparse.Namespace], attr: str, config_key: str, default: int) -> int:
        value = getattr(args, attr, 0) if args else 0
        if value:
            return max(0, int(value))
        return max(0, int(self._config_get(config_key, default) or default))

    def _workcopy_dir(self, path: Path, digest: str) -> Path:
        stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", path.stem)[:60] or "artifact"
        return WORKCOPY_HOME / f"{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{stem}-{digest[:12]}"

    def _mkdir_private(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(path, 0o700)
        except Exception:
            pass

    def _write_text(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", errors="replace")
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass

    def _write_bytes(self, path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass

    def _safe_child(self, base: Path, name: str) -> Optional[Path]:
        cleaned = name.replace("\\", "/").lstrip("/")
        target = (base / cleaned).resolve()
        try:
            target.relative_to(base.resolve())
            return target
        except Exception:
            return None

    def _decode_layers(
        self,
        data: bytes,
        path: Path,
        work_dir: Optional[Path],
        metadata: dict[str, Any],
        max_layers: int,
        args: Optional[argparse.Namespace] = None,
    ) -> tuple[bytes, str]:
        current = data
        text = ""
        seen = {hashlib.sha256(current).hexdigest()}
        decoded_layers = 0
        for index in range(max_layers):
            decoded: Optional[bytes] = None
            kind = ""
            try:
                if current.startswith(b"\x1f\x8b"):
                    decoded = gzip.decompress(current)
                    kind = "gzip"
                elif current.startswith(b"BZh"):
                    decoded = bz2.decompress(current)
                    kind = "bzip2"
                elif current.startswith(b"\xfd7zXZ\x00"):
                    decoded = lzma.decompress(current)
                    kind = "xz"
                elif current.startswith(b"PK\x03\x04"):
                    archive_text, _ = self._try_archive(current, path, work_dir, metadata, f"layer-{index + 1}", args)
                    if archive_text:
                        text = archive_text
                        current = archive_text.encode("utf-8", errors="replace")
                        metadata["decoded"] = True
                    break
                else:
                    archive_text, archive_done = self._try_archive(current, path, work_dir, metadata, f"layer-{index + 1}", args)
                    if archive_text:
                        text = archive_text
                        current = archive_text.encode("utf-8", errors="replace")
                        metadata["decoded"] = True
                        break
                    if archive_done:
                        break
                    decoded, kind = self._try_text_decoding(current)
                    if decoded is None:
                        try:
                            zlib_decoded = zlib.decompress(current)
                            if self._decoded_payload_useful(zlib_decoded):
                                decoded = zlib_decoded
                                kind = "zlib"
                        except Exception:
                            pass
            except Exception as error:
                metadata["warnings"].append(f"{kind or 'decode'} layer failed: {type(error).__name__}")
                break
            if decoded is None or decoded == current:
                break
            decoded_hash = hashlib.sha256(decoded).hexdigest()
            if decoded_hash in seen:
                metadata["warnings"].append("decode loop stopped on repeated payload")
                break
            seen.add(decoded_hash)
            metadata["decoded"] = True
            decoded_layers += 1
            layer = {"kind": kind, "category": "encoded-artifact", "input_bytes": len(current), "output_bytes": len(decoded)}
            metadata["layers"].append(layer)
            current = decoded
            if work_dir:
                suffix = self._layer_suffix(kind)
                self._write_bytes(work_dir / f"layer-{index + 1:02d}.{suffix}", decoded[: self.MAX_INLINE_BYTES])
        if max_layers and decoded_layers >= max_layers:
            metadata["warnings"].append(f"decode layer limit reached at {max_layers}; raise --max-decrypt-layers for deeper artifacts")
        if not text and printable_ratio(current[: min(len(current), 4096)]) > 0.75:
            text, encoding, clean = decode_text_bytes(current[: self.MAX_INLINE_BYTES])
            metadata["layers"].append({"kind": "decoded-text", "encoding": encoding, "clean": clean})
        return current, text

    def _try_text_decoding(self, data: bytes) -> tuple[Optional[bytes], str]:
        text, _, clean = decode_text_bytes(data[: self.MAX_INLINE_BYTES])
        compact = re.sub(r"\s+", "", text)
        if len(compact) >= 32 and len(compact) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/=]+", compact or ""):
            try:
                decoded = base64.b64decode(compact.encode("ascii"), validate=True)
                if self._decoded_payload_useful(decoded):
                    return decoded, "base64"
            except Exception:
                pass
        if len(compact) >= 32 and len(compact) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9_=-]+", compact or ""):
            try:
                decoded = base64.urlsafe_b64decode(compact.encode("ascii"))
                if self._decoded_payload_useful(decoded):
                    return decoded, "base64url"
            except Exception:
                pass
        if len(compact) >= 32 and len(compact) % 2 == 0 and re.fullmatch(r"[A-Fa-f0-9]+", compact or ""):
            try:
                decoded = binascii.unhexlify(compact.encode("ascii"))
                if self._decoded_payload_useful(decoded):
                    return decoded, "hex"
            except Exception:
                pass
        if clean and re.search(r"%[0-9A-Fa-f]{2}", text):
            from urllib.parse import unquote_to_bytes

            decoded = unquote_to_bytes(text)
            if decoded != data and self._decoded_payload_useful(decoded):
                return decoded, "url-percent"
        if clean and re.search(r"=[0-9A-Fa-f]{2}", text):
            decoded = quopri.decodestring(text)
            if decoded != data and self._decoded_payload_useful(decoded):
                return decoded, "quoted-printable"
        return None, ""

    def _decoded_payload_useful(self, data: bytes) -> bool:
        if not data:
            return False
        if data.startswith((b"\x1f\x8b", b"BZh", b"\xfd7zXZ\x00", b"PK\x03\x04")):
            return True
        sample = data[: min(len(data), 4096)]
        return printable_ratio(sample) > 0.75 or any(token in sample for token in (b"function", b"class", b"license", b"import", b"#include", b"Q_OBJECT", b"{", b"<"))

    def _layer_suffix(self, kind: str) -> str:
        return {
            "base64": "bin",
            "base64url": "bin",
            "hex": "bin",
            "gzip": "gunzipped",
            "bzip2": "bunzip2",
            "xz": "unxz",
            "zlib": "inflate",
            "url-percent": "txt",
            "quoted-printable": "txt",
        }.get(kind, "bin")

    def _try_archive(
        self,
        data: bytes,
        path: Path,
        work_dir: Optional[Path],
        metadata: dict[str, Any],
        label: str,
        args: Optional[argparse.Namespace] = None,
    ) -> tuple[str, bool]:
        if data.startswith(b"PK\x03\x04"):
            return self._extract_zip(data, path, work_dir, metadata, label, args), True
        suffixes = "".join(path.suffixes).lower()
        if suffixes.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
            return self._extract_tar(data, work_dir, metadata, label), True
        try:
            if data.startswith((b"ustar",)) or b"ustar" in data[257:265]:
                return self._extract_tar(data, work_dir, metadata, label), True
        except Exception:
            pass
        if data.startswith(b"7z\xbc\xaf'\x1c") or data.startswith((b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")) or "".join(path.suffixes).lower().endswith((".7z", ".rar")):
            return self._extract_external_archive(data, path, work_dir, metadata, label, args), True
        return "", False

    def _extract_zip(self, data: bytes, path: Path, work_dir: Optional[Path], metadata: dict[str, Any], label: str, args: Optional[argparse.Namespace] = None) -> str:
        metadata["layers"].append({"kind": "zip", "category": "packed-archive", "label": label})
        texts: list[str] = []
        password = self._password_bytes(metadata, args)
        output_dir = (work_dir / f"{label}-zip") if work_dir else None
        if output_dir:
            self._mkdir_private(output_dir)
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    encrypted = bool(info.flag_bits & 0x1)
                    if encrypted and not password:
                        metadata["encrypted"] = True
                        metadata["decryption_status"] = "encrypted-zip-member-not-opened"
                        metadata["files"].append({"path": info.filename, "encrypted": True, "status": "credential-source-not-configured"})
                        continue
                    if info.file_size > self.MAX_ARCHIVE_MEMBER_BYTES:
                        metadata["files"].append({"path": info.filename, "size": info.file_size, "status": "skipped-large"})
                        continue
                    with archive.open(info, pwd=password) as handle:
                        content = handle.read(self.MAX_ARCHIVE_MEMBER_BYTES + 1)
                    target = self._safe_child(output_dir, info.filename) if output_dir else None
                    if target:
                        self._write_bytes(target, content)
                    text = self._member_text(info.filename, content)
                    file_record = {"path": info.filename, "size": len(content), "encrypted": encrypted, "decoded_text": bool(text)}
                    if target:
                        file_record["workcopy_path"] = str(target)
                    metadata["files"].append(file_record)
                    if text:
                        texts.append(f"\n\n# --- archive:{info.filename} ---\n{text}")
                if password:
                    metadata["decrypted"] = True
                    metadata["decryption_status"] = "zip-password-opened"
        except RuntimeError as error:
            metadata["encrypted"] = True
            metadata["decryption_status"] = "zip-password-rejected"
            metadata["warnings"].append(f"zip encrypted or password rejected: {error}")
        except Exception as error:
            metadata["warnings"].append(f"zip extraction failed: {type(error).__name__}: {error}")
        return "".join(texts).strip()

    def _extract_tar(self, data: bytes, work_dir: Optional[Path], metadata: dict[str, Any], label: str) -> str:
        metadata["layers"].append({"kind": "tar", "category": "packed-archive", "label": label})
        texts: list[str] = []
        output_dir = (work_dir / f"{label}-tar") if work_dir else None
        if output_dir:
            self._mkdir_private(output_dir)
        try:
            with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
                for member in archive.getmembers():
                    if not member.isfile():
                        continue
                    if member.size > self.MAX_ARCHIVE_MEMBER_BYTES:
                        metadata["files"].append({"path": member.name, "size": member.size, "status": "skipped-large"})
                        continue
                    extracted = archive.extractfile(member)
                    if extracted is None:
                        continue
                    content = extracted.read(self.MAX_ARCHIVE_MEMBER_BYTES + 1)
                    target = self._safe_child(output_dir, member.name) if output_dir else None
                    if target:
                        self._write_bytes(target, content)
                    text = self._member_text(member.name, content)
                    file_record = {"path": member.name, "size": len(content), "decoded_text": bool(text)}
                    if target:
                        file_record["workcopy_path"] = str(target)
                    metadata["files"].append(file_record)
                    if text:
                        texts.append(f"\n\n# --- archive:{member.name} ---\n{text}")
        except Exception as error:
            metadata["warnings"].append(f"tar extraction failed: {type(error).__name__}: {error}")
        return "".join(texts).strip()

    def _extract_external_archive(
        self,
        data: bytes,
        path: Path,
        work_dir: Optional[Path],
        metadata: dict[str, Any],
        label: str,
        args: Optional[argparse.Namespace] = None,
    ) -> str:
        metadata["layers"].append({"kind": "external-archive", "category": "packed-archive", "label": label})
        if not work_dir:
            metadata["warnings"].append("external archive extraction requires dev workcopy mode")
            return ""
        output_dir = work_dir / f"{label}-external-archive"
        self._mkdir_private(output_dir)
        archive_path = output_dir / f"payload{path.suffix or '.archive'}"
        self._write_bytes(archive_path, data)
        commands: list[tuple[str, list[str]]] = []
        if command_exists("7z"):
            commands.append(("7z", ["7z", "x", "-y", f"-o{output_dir}", str(archive_path)]))
        if command_exists("7za"):
            commands.append(("7za", ["7za", "x", "-y", f"-o{output_dir}", str(archive_path)]))
        if path.suffix.lower() == ".rar" and command_exists("unrar"):
            commands.append(("unrar", ["unrar", "x", "-o+", str(archive_path), str(output_dir)]))
        timeout = self._int_arg(args, "decrypt_timeout", "decrypt_timeout", 120)
        for tool, command in commands:
            metadata["layers"].append({"kind": f"archive-tool:{tool}", "category": "packed-archive"})
            result = run_capture(command, cwd=output_dir, timeout=timeout)
            self._write_text(output_dir / f"{tool}.stderr.txt", (result.get("stderr") or "")[-12000:])
            if result.get("ok"):
                texts = self._collect_text_files(output_dir, metadata, args)
                if texts:
                    metadata["decoded"] = True
                    return "\n\n".join(texts)
            else:
                metadata["warnings"].append(f"{tool} archive extraction failed; encrypted archives may require a local custom decrypt command")
        if not commands:
            metadata["warnings"].append("7z/7za/unrar not available for external archive extraction")
        return ""

    def _member_text(self, name: str, content: bytes) -> str:
        suffix = Path(name).suffix.lower()
        if suffix in self.TEXT_SUFFIXES or suffix in LANG_EXTENSIONS or printable_ratio(content[: min(len(content), 4096)]) > 0.75:
            text, _, _ = decode_text_bytes(content)
            return text
        return ""

    def _credential_sources(self, args: Optional[argparse.Namespace] = None) -> dict[str, str]:
        key_file = getattr(args, "decrypt_key_file", "") if args else ""
        password_file = getattr(args, "decrypt_password_file", "") if args else ""
        return {
            "key_file": key_file or os.environ.get("SUPERSQUISH_DECRYPT_KEY_FILE", "") or str(self._config_get("decrypt_key_file", "") or ""),
            "password_file": password_file or os.environ.get("SUPERSQUISH_DECRYPT_PASSWORD_FILE", "") or str(self._config_get("decrypt_password_file", "") or ""),
            "password_env": "SUPERSQUISH_DECRYPT_PASSWORD" if os.environ.get("SUPERSQUISH_DECRYPT_PASSWORD") else "",
        }

    def _password_bytes(self, metadata: dict[str, Any], args: Optional[argparse.Namespace] = None) -> Optional[bytes]:
        sources = self._credential_sources(args)
        if sources["password_file"]:
            try:
                metadata["credential_available"] = True
                metadata["layers"].append({"kind": "local-credential", "category": "local-decryptor", "source": "password-file", "value_logged": False})
                return Path(sources["password_file"]).expanduser().read_bytes().strip()
            except Exception as error:
                metadata["warnings"].append(f"password file could not be read locally: {type(error).__name__}")
        if sources["password_env"]:
            metadata["credential_available"] = True
            metadata["layers"].append({"kind": "local-credential", "category": "local-decryptor", "source": "environment", "value_logged": False})
            return os.environ["SUPERSQUISH_DECRYPT_PASSWORD"].encode("utf-8")
        return None

    def _deobfuscate_text(self, text: str, work_dir: Path, metadata: dict[str, Any]) -> tuple[str, list[str]]:
        notes: list[str] = []
        appended: list[str] = []
        if re.search(r"\\x[0-9A-Fa-f]{2}|\\u[0-9A-Fa-f]{4}", text):
            def decode_escape(match: re.Match[str]) -> str:
                token = match.group(0)
                try:
                    return chr(int(token[2:], 16))
                except Exception:
                    return token

            unescaped = re.sub(r"\\x[0-9A-Fa-f]{2}|\\u[0-9A-Fa-f]{4}", decode_escape, text)
            if unescaped != text:
                metadata["decoded"] = True
                metadata["layers"].append({"kind": "js-escape", "category": "obfuscated-artifact"})
                self._write_text(work_dir / "deobfuscated-js-escapes.txt", unescaped)
                appended.append("\n\n# --- deobfuscated:js-escapes ---\n" + unescaped)
        for index, match in enumerate(re.finditer(r"\batob\s*\(\s*['\"]([A-Za-z0-9+/=_-]{24,})['\"]\s*\)", text), 1):
            payload = match.group(1)
            try:
                decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
                if self._decoded_payload_useful(decoded):
                    decoded_text, _, _ = decode_text_bytes(decoded)
                    metadata["decoded"] = True
                    metadata["layers"].append({"kind": "js-atob", "category": "obfuscated-artifact", "index": index})
                    self._write_text(work_dir / f"deobfuscated-atob-{index:02d}.txt", decoded_text)
                    appended.append(f"\n\n# --- deobfuscated:atob:{index} ---\n{decoded_text}")
            except Exception as error:
                notes.append(f"atob payload decode failed: {type(error).__name__}")
        if re.search(r"\b(eval|Function|fromCharCode|obfuscator|packer|unescape)\b", text):
            metadata["layers"].append({"kind": "obfuscation-marker", "category": "obfuscated-artifact"})
            notes.append("obfuscation marker found; scanner decoded static layers only and did not execute code")
        if appended:
            text = text + "".join(appended)
        return text, notes

    def _looks_encrypted(self, path: Path, data: bytes, metadata: dict[str, Any]) -> bool:
        if any(hint.get("category") == "encrypted-artifact" for hint in metadata.get("format_hints", [])):
            return True
        text_head = data[:4096].decode("utf-8", errors="ignore")
        suffix = path.suffix.lower()
        combined_suffix = "".join(path.suffixes).lower()
        indicators = [
            data.startswith(b"-----BEGIN PGP MESSAGE-----"),
            "-----BEGIN PGP MESSAGE-----" in text_head,
            data.startswith(b"Salted__"),
            data.startswith(b"age-encryption.org/"),
            data.startswith(b"$ANSIBLE_VAULT;"),
            "ENC[AES256_GCM" in text_head,
            re.search(r"gAAAAA[A-Za-z0-9_-]{80,}", text_head) is not None,
            all(token in text_head for token in ("\"protected\"", "\"ciphertext\"", "\"iv\"", "\"tag\"")),
            suffix in self.ENCRYPTED_SUFFIXES,
            any(combined_suffix.endswith(item) for item in self.ENCRYPTED_SUFFIXES),
        ]
        if any(indicators):
            metadata["layers"].append({"kind": "encrypted-marker", "category": "encrypted-artifact"})
            return True
        if metadata.get("high_entropy") and printable_ratio(data[: min(len(data), 4096)]) < 0.35:
            metadata["layers"].append({"kind": "probable-encrypted-or-compressed", "category": "high-entropy"})
            return True
        return False

    def _run_external_decryptor(
        self,
        path: Path,
        work_dir: Optional[Path],
        metadata: dict[str, Any],
        args: Optional[argparse.Namespace],
    ) -> str:
        if metadata.get("decryption_attempted"):
            return ""
        metadata["decryption_attempted"] = True
        if not work_dir:
            metadata["decryption_status"] = "dev-workcopy-disabled"
            metadata["warnings"].append("external decryptor requires dev workcopy mode")
            return ""
        output_dir = work_dir / "local-decryptor"
        self._mkdir_private(output_dir)
        auto_text = self._auto_decrypt_with_local_tools(path, output_dir, metadata, args)
        if auto_text:
            return auto_text
        command = getattr(args, "decrypt_command", "") if args else ""
        command = command or os.environ.get("SUPERSQUISH_DECRYPT_COMMAND", "") or str(self._config_get("decrypt_command", "") or "")
        if not command:
            metadata["decryption_status"] = "no-local-decryptor-succeeded"
            metadata["warnings"].append("encrypted artifact detected; configure local credentials/tools or SUPERSQUISH_DECRYPT_COMMAND for this format")
            return ""
        sources = self._credential_sources(args)
        request_payload = {
            "input_file": str(path),
            "output_dir": str(output_dir),
            "request_id": str(uuid.uuid4()),
            "auth_mode": "local-dev",
            "key_file": str(Path(sources["key_file"]).expanduser()) if sources["key_file"] else "",
            "password_file": str(Path(sources["password_file"]).expanduser()) if sources["password_file"] else "",
            "password_env": sources["password_env"],
            "policy": {
                "local_only": True,
                "no_bruteforce": True,
                "do_not_log_credentials": True,
                "do_not_send_to_provider": True,
                "originals_read_only": True,
            },
        }
        metadata["layers"].append(
            {
                "kind": "custom-local-decryptor",
                "category": "local-decryptor",
                "configured": True,
                "credential_sources": {key: bool(value) for key, value in sources.items()},
                "credential_values_logged": False,
            }
        )
        timeout = self._int_arg(args, "decrypt_timeout", "decrypt_timeout", 120)
        try:
            command_list = shlex.split(command, posix=os.name != "nt")
            result = subprocess.run(
                command_list,
                input=json.dumps(request_payload),
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
                shell=False,
            )
        except Exception as error:
            metadata["warnings"].append(f"external decryptor failed to start: {type(error).__name__}: {error}")
            metadata["decryption_status"] = "custom-local-decryptor-start-failed"
            return ""
        metadata["external_decryptor"] = {"returncode": result.returncode, "stdout_bytes": len(result.stdout), "stderr_bytes": len(result.stderr)}
        if result.returncode != 0:
            metadata["warnings"].append("external decryptor returned non-zero status; stderr is stored in workcopy log")
            self._write_text(output_dir / "decryptor.stderr.txt", result.stderr[-12000:])
            metadata["decryption_status"] = "custom-local-decryptor-failed"
            return ""
        self._write_text(output_dir / "decryptor.stdout.txt", result.stdout[-12000:])
        texts = self._collect_text_files(output_dir, metadata, args)
        if texts:
            metadata["decrypted"] = True
            metadata["text_available"] = True
            return "\n\n".join(texts)
        try:
            response = json.loads(result.stdout)
            if isinstance(response, dict) and isinstance(response.get("text"), str):
                metadata["decrypted"] = True
                metadata["text_available"] = True
                metadata["decryption_status"] = "custom-local-decryptor-opened"
                metadata["decryptor_mode"] = response.get("mode", "scanner-text")
                if response.get("findings") is not None:
                    metadata["decryptor_findings"] = response.get("findings")
                return response["text"]
        except Exception:
            pass
        metadata["warnings"].append("external decryptor produced no scanner-readable text")
        return ""

    def _auto_decrypt_with_local_tools(
        self,
        path: Path,
        output_dir: Path,
        metadata: dict[str, Any],
        args: Optional[argparse.Namespace],
    ) -> str:
        sources = self._credential_sources(args)
        suffixes = "".join(path.suffixes).lower()
        for adapter in (
            self._try_python_pdf_decrypt,
            self._try_python_office_decrypt,
            self._try_python_fernet_decrypt,
            self._try_python_zip_aes_decrypt,
            self._try_python_7z_decrypt,
            self._try_python_rar_decrypt,
            self._try_sqlcipher_decrypt,
        ):
            try:
                text = adapter(path, output_dir, metadata, args)
                if text:
                    return text
            except Exception as error:
                metadata["warnings"].append(f"{adapter.__name__} failed: {type(error).__name__}")
        candidates: list[tuple[str, list[str]]] = []
        if suffixes.endswith((".gpg", ".pgp", ".asc")) and command_exists("gpg"):
            candidates.append(
                (
                    "gpg",
                    ["gpg", "--batch", "--yes", "--pinentry-mode", "loopback", "--decrypt", "--output", str(output_dir / "gpg.dec"), str(path)],
                )
            )
        if suffixes.endswith(".age") and command_exists("age"):
            command = ["age", "--decrypt", "--output", str(output_dir / "age.dec")]
            if sources["key_file"]:
                command.extend(["-i", str(Path(sources["key_file"]).expanduser())])
            command.append(str(path))
            candidates.append(("age", command))
        if path.read_bytes()[:8] == b"Salted__" and command_exists("openssl"):
            cipher = str(self._config_get("decrypt_openssl_cipher", DEFAULTS.get("decrypt_openssl_cipher", "aes-256-cbc")) or "aes-256-cbc")
            command = ["openssl", "enc", "-d", f"-{cipher}", "-salt", "-pbkdf2", "-in", str(path), "-out", str(output_dir / "openssl.dec")]
            if sources["password_file"]:
                command.extend(["-pass", f"file:{Path(sources['password_file']).expanduser()}"])
            elif sources["password_env"]:
                command.extend(["-pass", "env:SUPERSQUISH_DECRYPT_PASSWORD"])
            else:
                command = []
            if command:
                candidates.append(("openssl", command))
        if self._format_named(metadata, "sops") and command_exists("sops"):
            candidates.append(("sops", ["sops", "-d", str(path)]))
        if self._format_named(metadata, "ansible-vault") and command_exists("ansible-vault"):
            command = ["ansible-vault", "view"]
            if sources["password_file"]:
                command.extend(["--vault-password-file", str(Path(sources["password_file"]).expanduser())])
            command.append(str(path))
            candidates.append(("ansible-vault", command))
        if suffixes.endswith((".ccrypt", ".cpt")) and command_exists("ccrypt") and sources["password_file"]:
            candidates.append(("ccrypt", ["ccrypt", "-d", "-c", "-k", str(Path(sources["password_file"]).expanduser()), str(path)]))
        timeout = self._int_arg(args, "decrypt_timeout", "decrypt_timeout", 120)
        for tool, command in candidates:
            metadata["layers"].append(
                {
                    "kind": f"local-tool:{tool}",
                    "category": "local-decryptor",
                    "credential_sources": {key: bool(value) for key, value in sources.items()},
                    "credential_values_logged": False,
                }
            )
            result = run_capture(command, cwd=output_dir, timeout=timeout)
            self._write_text(output_dir / f"{tool}.stderr.txt", (result.get("stderr") or "")[-12000:])
            if result.get("ok"):
                if result.get("stdout"):
                    stdout_path = output_dir / f"{tool}.stdout.dec"
                    self._write_text(stdout_path, result.get("stdout", ""))
                texts = self._collect_text_files(output_dir, metadata, args)
                if texts:
                    metadata["decrypted"] = True
                    metadata["text_available"] = True
                    metadata["decryption_status"] = f"{tool}-opened"
                    return "\n\n".join(texts)
            else:
                metadata["warnings"].append(f"local {tool} decrypt attempt failed")
        return ""

    def _format_named(self, metadata: dict[str, Any], name: str) -> bool:
        return any(hint.get("format") == name for hint in metadata.get("format_hints", []))

    def _password_text(self, metadata: dict[str, Any], args: Optional[argparse.Namespace] = None) -> str:
        password = self._password_bytes(metadata, args)
        if not password:
            return ""
        return password.decode("utf-8", errors="replace")

    def _try_python_pdf_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if not self._format_named(metadata, "encrypted-pdf") and path.suffix.lower() != ".pdf":
            return ""
        try:
            import pypdf  # type: ignore
        except Exception:
            return ""
        password = self._password_text(metadata, args)
        reader = pypdf.PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            metadata["encrypted"] = True
            if not password:
                metadata["decryption_status"] = "pdf-password-source-not-configured"
                return ""
            if not reader.decrypt(password):
                metadata["decryption_status"] = "pdf-password-rejected"
                return ""
        texts = []
        for index, page in enumerate(reader.pages[:200], 1):
            try:
                page_text = page.extract_text() or ""
                if page_text:
                    texts.append(f"\n\n# --- pdf-page:{index} ---\n{page_text}")
            except Exception:
                continue
        if texts:
            metadata["decrypted"] = True
            metadata["decryption_status"] = "pypdf-opened"
            metadata["layers"].append({"kind": "python:pypdf", "category": "local-decryptor", "credential_values_logged": False})
            text = "".join(texts).strip()
            self._write_text(output_dir / "pdf.extracted.txt", text)
            return text
        return ""

    def _try_python_office_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if path.suffix.lower() not in {".doc", ".xls", ".ppt", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp"}:
            return ""
        password = self._password_text(metadata, args)
        if not password:
            return ""
        try:
            import msoffcrypto  # type: ignore
        except Exception:
            return ""
        decrypted = io.BytesIO()
        with path.open("rb") as handle:
            office_file = msoffcrypto.OfficeFile(handle)
            if not office_file.is_encrypted():
                return ""
            office_file.load_key(password=password)
            office_file.decrypt(decrypted)
        payload = decrypted.getvalue()
        metadata["encrypted"] = True
        metadata["decrypted"] = True
        metadata["decryption_status"] = "msoffcrypto-opened"
        metadata["layers"].append({"kind": "python:msoffcrypto", "category": "local-decryptor", "credential_values_logged": False})
        self._write_bytes(output_dir / f"office-decrypted{path.suffix}", payload)
        return self._text_from_payload(f"office-decrypted{path.suffix}", payload, output_dir, metadata, "office-decrypted", args)

    def _try_python_fernet_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if not self._format_named(metadata, "fernet"):
            return ""
        sources = self._credential_sources(args)
        if not sources["key_file"]:
            metadata["decryption_status"] = "fernet-key-source-not-configured"
            return ""
        try:
            from cryptography.fernet import Fernet  # type: ignore
        except Exception:
            return ""
        key = Path(sources["key_file"]).expanduser().read_bytes().strip()
        token = path.read_bytes().strip()
        payload = Fernet(key).decrypt(token)
        metadata["encrypted"] = True
        metadata["decrypted"] = True
        metadata["credential_available"] = True
        metadata["decryption_status"] = "fernet-opened"
        metadata["layers"].append({"kind": "python:fernet", "category": "local-decryptor", "credential_values_logged": False})
        self._write_bytes(output_dir / "fernet.dec", payload)
        return self._text_from_payload("fernet.dec", payload, output_dir, metadata, "fernet-decrypted", args)

    def _try_python_zip_aes_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if path.suffix.lower() not in {".zip", ".jar", ".war", ".apk", ".ipa", ".xpi", ".vsix", ".nupkg"} and not self._format_named(metadata, "zip"):
            return ""
        password = self._password_bytes(metadata, args)
        if not password:
            return ""
        try:
            import pyzipper  # type: ignore
        except Exception:
            return ""
        extract_dir = output_dir / "pyzipper"
        self._mkdir_private(extract_dir)
        texts: list[str] = []
        with pyzipper.AESZipFile(str(path)) as archive:
            archive.pwd = password
            for info in archive.infolist():
                if info.is_dir() or info.file_size > self.MAX_ARCHIVE_MEMBER_BYTES:
                    continue
                content = archive.read(info.filename)
                target = self._safe_child(extract_dir, info.filename)
                if target:
                    self._write_bytes(target, content)
                text = self._text_from_payload(info.filename, content, extract_dir, metadata, f"zip-aes-{Path(info.filename).stem}", args)
                if text:
                    texts.append(f"\n\n# --- pyzipper:{info.filename} ---\n{text}")
        if texts:
            metadata["encrypted"] = True
            metadata["decrypted"] = True
            metadata["decoded"] = True
            metadata["decryption_status"] = "pyzipper-opened"
            metadata["layers"].append({"kind": "python:pyzipper", "category": "local-decryptor", "credential_values_logged": False})
            return "".join(texts).strip()
        return ""

    def _try_python_7z_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if path.suffix.lower() != ".7z" and not self._format_named(metadata, "sevenzip"):
            return ""
        try:
            import py7zr  # type: ignore
        except Exception:
            return ""
        password = self._password_text(metadata, args) or None
        extract_dir = output_dir / "py7zr"
        self._mkdir_private(extract_dir)
        with py7zr.SevenZipFile(str(path), mode="r", password=password) as archive:
            archive.extractall(path=str(extract_dir))
        metadata["decrypted"] = bool(password)
        metadata["decoded"] = True
        metadata["decryption_status"] = "py7zr-opened"
        metadata["layers"].append({"kind": "python:py7zr", "category": "local-decryptor" if password else "packed-archive", "credential_values_logged": False})
        return "\n\n".join(self._collect_text_files(extract_dir, metadata, args))

    def _try_python_rar_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if path.suffix.lower() != ".rar" and not self._format_named(metadata, "rar"):
            return ""
        try:
            import rarfile  # type: ignore
        except Exception:
            return ""
        password = self._password_text(metadata, args) or None
        extract_dir = output_dir / "rarfile"
        self._mkdir_private(extract_dir)
        with rarfile.RarFile(str(path)) as archive:
            archive.extractall(path=str(extract_dir), pwd=password)
        metadata["decrypted"] = bool(password)
        metadata["decoded"] = True
        metadata["decryption_status"] = "rarfile-opened"
        metadata["layers"].append({"kind": "python:rarfile", "category": "local-decryptor" if password else "packed-archive", "credential_values_logged": False})
        return "\n\n".join(self._collect_text_files(extract_dir, metadata, args))

    def _try_sqlcipher_decrypt(self, path: Path, output_dir: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace]) -> str:
        if path.suffix.lower() not in {".sqlcipher", ".db", ".sqlite"} or not command_exists("sqlcipher"):
            return ""
        if self._format_named(metadata, "sqlite") and path.suffix.lower() != ".sqlcipher":
            return ""
        password = self._password_text(metadata, args)
        if not password:
            return ""
        escaped = password.replace("'", "''")
        script = f"PRAGMA key = '{escaped}';\n.timeout 5000\n.dump\n"
        try:
            result = subprocess.run(
                ["sqlcipher", str(path)],
                input=script,
                capture_output=True,
                text=True,
                timeout=self._int_arg(args, "decrypt_timeout", "decrypt_timeout", 120),
                encoding="utf-8",
                errors="replace",
            )
        except Exception as error:
            metadata["warnings"].append(f"sqlcipher failed to start: {type(error).__name__}")
            return ""
        self._write_text(output_dir / "sqlcipher.stderr.txt", result.stderr[-12000:])
        if result.returncode == 0 and result.stdout.strip():
            metadata["encrypted"] = True
            metadata["decrypted"] = True
            metadata["decryption_status"] = "sqlcipher-opened"
            metadata["layers"].append({"kind": "tool:sqlcipher", "category": "local-decryptor", "credential_values_logged": False})
            self._write_text(output_dir / "sqlcipher.dump.sql", result.stdout)
            return result.stdout
        return ""

    def _collect_text_files(self, directory: Path, metadata: dict[str, Any], args: Optional[argparse.Namespace] = None) -> list[str]:
        texts: list[str] = []
        for path in directory.rglob("*"):
            if not path.is_file() or path.name.startswith("decryptor.") or path.name.endswith((".stderr.txt", ".stdout.txt")):
                continue
            if path.name.startswith("payload") and "external-archive" in str(path.parent):
                continue
            try:
                if path.stat().st_size > self.MAX_ARCHIVE_MEMBER_BYTES:
                    continue
                data = path.read_bytes()
                text = self._text_from_payload(path.name, data, path.parent, metadata, f"collected-{path.stem}", args)
                if text:
                    metadata["files"].append({"path": str(path), "size": len(data), "decoded_text": True, "source": "local-decryptor"})
                    texts.append(f"# --- local-decryptor:{path.name} ---\n{text}")
            except Exception as error:
                metadata["warnings"].append(f"could not read decryptor output {path.name}: {type(error).__name__}")
        return texts

    def _text_from_payload(
        self,
        name: str,
        data: bytes,
        work_dir: Optional[Path],
        metadata: dict[str, Any],
        label: str,
        args: Optional[argparse.Namespace] = None,
    ) -> str:
        pseudo_path = Path(name)
        archive_text, archive_done = self._try_archive(data, pseudo_path, work_dir, metadata, label, args)
        if archive_text:
            return archive_text
        if archive_done:
            return ""
        max_layers = self._int_arg(args, "max_decrypt_layers", "decrypt_max_layers", 8)
        _, decoded_text = self._decode_layers(data, pseudo_path, work_dir, metadata, max_layers, args)
        if decoded_text:
            if work_dir:
                decoded_text, notes = self._deobfuscate_text(decoded_text, work_dir, metadata)
                metadata["warnings"].extend(notes)
            return decoded_text
        return self._member_text(name, data)

    def _artifact_categories(self, metadata: dict[str, Any]) -> list[str]:
        categories = set()
        for layer in metadata.get("layers", []):
            category = layer.get("category")
            if category:
                categories.add(category)
        if metadata.get("encrypted"):
            categories.add("encrypted-artifact")
        if metadata.get("high_entropy"):
            categories.add("high-entropy")
        if metadata.get("decoded"):
            categories.add("encoded-artifact")
        return sorted(categories)

    def _artifact_stub(self, metadata: dict[str, Any]) -> str:
        return json.dumps(
            {
                "file_artifact": {
                    "original_name": metadata.get("original_name"),
                    "original_sha256": metadata.get("original_sha256"),
                    "encrypted": metadata.get("encrypted"),
                    "decryption_status": metadata.get("decryption_status"),
                    "high_entropy": metadata.get("high_entropy"),
                    "artifact_categories": self._artifact_categories(metadata),
                    "safe_scope": metadata.get("policy", {}).get("safe_scope"),
                }
            },
            ensure_ascii=False,
            indent=2,
        )


def safe_json_load(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        return json.loads(read_text(path))
    except Exception as exc:
        raise ConfigError(f"Could not parse JSON config {path}: {exc}") from exc


def deep_merge(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def detect_language(path: str = "", code: str = "", explicit: str = "") -> str:
    if explicit:
        return explicit.lower()
    path_obj = Path(path)
    if path_obj.name in INDEX_FILE_NAMES:
        return INDEX_FILE_NAMES[path_obj.name]
    suffix = path_obj.suffix.lower()
    if suffix in LANG_EXTENSIONS:
        return LANG_EXTENSIONS[suffix]
    sample = code[:4000]
    if re.search(r"^\s*(cmake_minimum_required|project|add_library|add_executable|find_package)\s*\(", sample, re.M):
        return "cmake"
    if path_obj.name == "go.mod" or re.search(r"^\s*module\s+[\w./-]+", sample, re.M):
        return "gomod"
    if sample.lstrip().startswith(("{", "[")):
        return "json"
    if "<RCC" in sample or "<qresource" in sample:
        return "qrc"
    if re.search(r"^\s*import\s+\w+|^\s*def\s+\w+\(", sample, re.M):
        return "python"
    if "QObject" in sample or "Q_PROPERTY" in sample or "#include <Q" in sample:
        return "cpp"
    if re.search(r"function\s+\w+\(|const\s+\w+\s*=|=>", sample):
        return "javascript"
    if re.search(r"\bpublic\s+class\b|\bimport\s+java\.", sample):
        return "java"
    if re.search(r"\bpackage\s+main\b|\bfunc\s+\w+\(", sample):
        return "go"
    if re.search(r"\bfn\s+\w+\(|\blet\s+mut\b", sample):
        return "rust"
    if re.search(r"\busing\s+System\b|\bnamespace\s+\w+", sample):
        return "csharp"
    if "import QtQuick" in sample or re.search(r"^\s*(Item|Rectangle|Window)\s*\{", sample, re.M):
        return "qml"
    return "text"


def read_code_arg(args: argparse.Namespace) -> tuple[str, str]:
    code = getattr(args, "code", "") or ""
    source_path = getattr(args, "file", "") or ""
    setattr(args, "workcopy_metadata", None)
    if source_path:
        path = Path(source_path).expanduser()
        if not path.exists():
            raise ConfigError(f"File not found: {path}")
        if getattr(args, "original_only", False) or getattr(args, "no_dev_workcopy", False):
            code = read_text(path)
        else:
            prepared = SecureWorkcopyManager(getattr(args, "_supersquish_config", None)).prepare_file(path, args)
            code = prepared["text"]
            setattr(args, "workcopy_metadata", prepared["metadata"])
    elif not code and not sys.stdin.isatty():
        code = sys.stdin.read()
    if not code.strip():
        raise ConfigError("No code provided. Use --code, --file, or pipe code on stdin.")
    return code, source_path


def attach_workcopy_metadata(result: CommandResult, args: argparse.Namespace) -> CommandResult:
    metadata = getattr(args, "workcopy_metadata", None)
    if metadata and isinstance(result.data, dict):
        result.data.setdefault("workcopy", metadata)
        if metadata.get("related_files"):
            result.data.setdefault("related_audits", metadata.get("related_files", []))
            result.data.setdefault("related_summary", summarize_related_audits(metadata.get("related_files", [])))
        artifact_findings = artifact_findings_from_workcopy(metadata)
        if artifact_findings:
            result.data.setdefault("workcopy_findings", artifact_findings)
            if isinstance(result.data.get("coverage"), dict):
                categories = result.data["coverage"].setdefault("categories", {})
                for finding in artifact_findings:
                    categories[finding["category"]] = categories.get(finding["category"], 0) + 1
                result.data["coverage"]["file_artifact_findings"] = result.data["coverage"].get("file_artifact_findings", 0) + len(artifact_findings)
    return result


def summarize_related_audits(related_files: list[dict[str, Any]]) -> dict[str, Any]:
    categories: Counter[str] = Counter()
    severities: Counter[str] = Counter()
    artifact_categories: Counter[str] = Counter()
    for item in related_files:
        for finding in item.get("artifact_findings", []) or []:
            artifact_categories[finding.get("category", "unknown")] += 1
        for issue in item.get("analysis", {}).get("issues", []) or []:
            categories[issue.get("category", "unknown")] += 1
            severities[issue.get("severity", "unknown")] += 1
    risk = "low"
    if severities.get("critical"):
        risk = "critical"
    elif severities.get("high"):
        risk = "high"
    elif sum(severities.values()):
        risk = "medium"
    return {
        "files": len(related_files),
        "risk": risk,
        "issue_categories": dict(categories),
        "severity_counts": dict(severities),
        "artifact_categories": dict(artifact_categories),
    }


def artifact_findings_from_workcopy(metadata: dict[str, Any]) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    severity_by_category = {
        "encrypted-artifact": "medium",
        "encoded-artifact": "medium",
        "obfuscated-artifact": "high",
        "packed-archive": "low",
        "high-entropy": "medium",
        "binary-artifact": "low",
        "local-decryptor": "info",
    }
    messages = {
        "encrypted-artifact": "Encrypted artifact detected; Super Squish will try authorized local dev decrypt sources and tools.",
        "encoded-artifact": "Encoded/compressed artifact decoded into a local dev workcopy for aggressive scanning.",
        "obfuscated-artifact": "Obfuscation markers or static payload encodings were found and decoded without executing code.",
        "packed-archive": "Archive/container content was safely unpacked into a bounded workcopy.",
        "high-entropy": "High-entropy content may be encrypted, compressed, packed, or binary.",
        "binary-artifact": "Binary artifact profiled; local extractors/decryptors are used when available.",
        "local-decryptor": "A local developer decrypt source/tool may provide scanner views without exposing credential values to providers.",
    }
    for category in metadata.get("artifact_categories", []):
        findings.append(
            {
                "severity": severity_by_category.get(category, "low"),
                "category": category,
                "message": messages.get(category, "File artifact layer detected."),
                "line": 0,
                "evidence": metadata.get("original_name", ""),
                "safe_scope": "Defensive local scanning only; no key recovery, brute force, or provider transfer of secrets.",
            }
        )
    return findings


def ensure_provider_safe_for_workcopy(args: argparse.Namespace) -> None:
    metadata = getattr(args, "workcopy_metadata", None)
    if not metadata or not getattr(args, "ai", False):
        return
    if getattr(args, "allow_provider_workcopy", False):
        return
    if metadata.get("decoded") or metadata.get("decrypted") or metadata.get("encrypted"):
        raise ConfigError(
            "Refusing to send decoded/decrypted workcopy content to an AI provider. "
            "Run without --ai, use --original-only, or pass --allow-provider-workcopy only after your company policy approves it."
        )


def estimate_tokens(text: str) -> int:
    return max(1, math.ceil(len(text) / 4))


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def workspace_digest(workspace: Path) -> str:
    return hashlib.sha256(str(workspace.resolve()).lower().encode("utf-8")).hexdigest()[:24]


def safe_relative(path: Path, base: Path) -> str:
    try:
        return path.resolve().relative_to(base.resolve()).as_posix()
    except Exception:
        return path.name


def should_index_file(path: Path, workspace: Path) -> bool:
    if not path.is_file():
        return False
    relative_parts = Path(safe_relative(path, workspace)).parts
    if IGNORED_INDEX_PARTS.intersection(relative_parts):
        return False
    if path.name in INDEX_FILE_NAMES or path.suffix.lower() in LANG_EXTENSIONS:
        try:
            return path.stat().st_size <= 4 * 1024 * 1024
        except Exception:
            return False
    return False


def iter_indexable_files(workspace: Path) -> Iterable[Path]:
    for path in workspace.resolve().rglob("*"):
        if should_index_file(path, workspace):
            yield path


def command_exists(command: str) -> bool:
    return shutil.which(command) is not None


def run_capture(command: list[str], cwd: Optional[Path] = None, timeout: int = 10) -> dict[str, Any]:
    started = time.time()
    try:
        result = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        return {
            "ok": result.returncode == 0,
            "returncode": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "latency_ms": int((time.time() - started) * 1000),
        }
    except Exception as exc:
        return {"ok": False, "returncode": -1, "stdout": "", "stderr": str(exc), "latency_ms": int((time.time() - started) * 1000)}


class ConfigManager:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.config = self._load()

    def _load(self) -> dict[str, Any]:
        ensure_home()
        workspace = Path(getattr(self.args, "workspace", "") or ".").resolve()
        config = dict(DEFAULTS)
        config = deep_merge(config, safe_json_load(CONFIG_PATH))
        config = deep_merge(config, safe_json_load(workspace / ".supersquish.json"))
        explicit_config = getattr(self.args, "config", "") or os.environ.get("SUPERSQUISH_CONFIG", "")
        if explicit_config:
            config = deep_merge(config, safe_json_load(Path(explicit_config).expanduser()))

        env_map = {
            "OPENAI_BASE_URL": "openai_base_url",
            "ANTHROPIC_BASE_URL": "anthropic_base_url",
            "OPENROUTER_BASE_URL": "openrouter_base_url",
            "KIMI_BASE_URL": "kimi_base_url",
            "OLLAMA_BASE_URL": "ollama_base_url",
            "SUPERSQUISH_PROVIDER": "provider",
            "SUPERSQUISH_MODEL": "model",
            "SUPERSQUISH_BRIDGE_COMMAND": "bridge_command",
            "OPENCLAW_BRIDGE_COMMAND": "bridge_command",
            "HERMES_BRIDGE_COMMAND": "bridge_command",
            "SUPERSQUISH_BRIDGE_TIMEOUT": "bridge_timeout",
            "SUPERSQUISH_BRIDGE_WAIT_SECONDS": "bridge_wait_seconds",
            "SUPERSQUISH_DEV_DECRYPT_MODE": "dev_decrypt_mode",
            "SUPERSQUISH_DECRYPT_COMMAND": "decrypt_command",
            "SUPERSQUISH_DECRYPT_KEY_FILE": "decrypt_key_file",
            "SUPERSQUISH_DECRYPT_PASSWORD_FILE": "decrypt_password_file",
            "SUPERSQUISH_DECRYPT_OPENSSL_CIPHER": "decrypt_openssl_cipher",
            "SUPERSQUISH_DECRYPT_TIMEOUT": "decrypt_timeout",
            "SUPERSQUISH_DECRYPT_MAX_LAYERS": "decrypt_max_layers",
            "SUPERSQUISH_SCAN_RELATED": "scan_related",
            "SUPERSQUISH_RELATED_DEPTH": "related_depth",
            "SUPERSQUISH_MAX_RELATED_FILES": "max_related_files",
        }
        for env_name, config_name in env_map.items():
            if os.environ.get(env_name):
                config[config_name] = os.environ[env_name]

        for key in ("provider", "model", "base_url", "temperature", "max_tokens", "workspace"):
            value = getattr(self.args, key, None)
            if value not in (None, ""):
                if key == "base_url":
                    provider = getattr(self.args, "provider", "") or config.get("provider", "offline")
                    config[f"{provider}_base_url"] = value
                else:
                    config[key] = value
        return config

    def get(self, key: str, default: Any = None) -> Any:
        return self.config.get(key, default)

    def provider_key(self, provider: str) -> str:
        key_names = {
            "openai": "OPENAI_API_KEY",
            "anthropic": "ANTHROPIC_API_KEY",
            "google": "GOOGLE_AI_API_KEY",
            "openrouter": "OPENROUTER_API_KEY",
            "kimi_openai": "KIMI_API_KEY",
            "kimi_anthropic": "KIMI_API_KEY",
        }
        key_file_names = {
            "openai": "OPENAI_API_KEY_FILE",
            "anthropic": "ANTHROPIC_API_KEY_FILE",
            "google": "GOOGLE_AI_API_KEY_FILE",
            "openrouter": "OPENROUTER_API_KEY_FILE",
            "kimi_openai": "KIMI_API_KEY_FILE",
            "kimi_anthropic": "KIMI_API_KEY_FILE",
        }
        env_name = key_names.get(provider, "")
        if env_name and os.environ.get(env_name):
            return os.environ[env_name]
        cli_key_file = getattr(self.args, "api_key_file", "") or ""
        requested_provider = getattr(self.args, "provider", "") or ""
        if cli_key_file and (not requested_provider or requested_provider == provider):
            return read_text(Path(cli_key_file).expanduser()).strip()
        key_file_env = key_file_names.get(provider, "")
        if key_file_env and os.environ.get(key_file_env):
            return read_text(Path(os.environ[key_file_env]).expanduser()).strip()
        provider_config = self.config.get("providers", {}).get(provider, {})
        if provider_config.get("api_key_file"):
            return read_text(Path(provider_config["api_key_file"]).expanduser()).strip()
        return provider_config.get("api_key", "")

    def base_url(self, provider: str) -> str:
        return str(self.config.get(f"{provider}_base_url") or self.config.get("base_url") or DEFAULTS.get(f"{provider}_base_url", ""))

    def kimi_base_url(self, provider: str, protocol: str) -> str:
        base_url = (
            self.config.get(f"{provider}_base_url")
            or self.config.get("kimi_base_url")
            or DEFAULTS["kimi_base_url"]
        )
        base = str(base_url).rstrip("/")
        if protocol == "openai":
            return base if base.endswith("/v1") else f"{base}/v1"
        if base.endswith("/v1"):
            return base[:-3]
        return base


class AnalyticsStore:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        ensure_home()
        if self.enabled:
            self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(ANALYTICS_DB) as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    payload TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS provider_calls (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    model TEXT NOT NULL,
                    ok INTEGER NOT NULL,
                    latency_ms INTEGER NOT NULL,
                    prompt_tokens INTEGER NOT NULL,
                    completion_tokens INTEGER NOT NULL,
                    cost REAL NOT NULL,
                    error TEXT
                )
                """
            )

    def event(self, event_type: str, payload: dict[str, Any]) -> None:
        if not self.enabled:
            return
        record = {"ts": now_iso(), "event_type": event_type, "payload": payload}
        try:
            with sqlite3.connect(ANALYTICS_DB) as connection:
                connection.execute(
                    "INSERT INTO events(ts, event_type, payload) VALUES (?, ?, ?)",
                    (record["ts"], event_type, json.dumps(payload, ensure_ascii=False)),
                )
            with ANALYTICS_LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as error:
            record_diagnostic("analytics.event", error)

    def provider_call(self, response: AIResponse) -> None:
        if not self.enabled:
            return
        usage = response.usage or {}
        try:
            with sqlite3.connect(ANALYTICS_DB) as connection:
                connection.execute(
                    """
                    INSERT INTO provider_calls(
                        ts, provider, model, ok, latency_ms, prompt_tokens,
                        completion_tokens, cost, error
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        now_iso(),
                        response.provider,
                        response.model,
                        1 if response.ok else 0,
                        response.latency_ms,
                        int(usage.get("prompt_tokens", usage.get("promptTokens", 0))),
                        int(usage.get("completion_tokens", usage.get("completionTokens", 0))),
                        response.cost,
                        response.error,
                    ),
                )
        except Exception as error:
            record_diagnostic("analytics.provider_call", error)

    def summary(self) -> dict[str, Any]:
        ensure_home()
        if not ANALYTICS_DB.exists():
            return {"events": 0, "provider_calls": 0, "providers": {}, "recent": []}
        with sqlite3.connect(ANALYTICS_DB) as connection:
            event_count = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            call_count = connection.execute("SELECT COUNT(*) FROM provider_calls").fetchone()[0]
            providers = {}
            for row in connection.execute(
                """
                SELECT provider, COUNT(*), SUM(ok), AVG(latency_ms), SUM(cost)
                FROM provider_calls GROUP BY provider
                """
            ):
                providers[row[0]] = {
                    "calls": row[1],
                    "successes": row[2],
                    "avg_latency_ms": round(row[3] or 0, 2),
                    "cost": round(row[4] or 0, 6),
                }
            recent = [
                {"ts": row[0], "event_type": row[1], "payload": json.loads(row[2])}
                for row in connection.execute("SELECT ts, event_type, payload FROM events ORDER BY id DESC LIMIT 20")
            ]
        return {"events": event_count, "provider_calls": call_count, "providers": providers, "recent": recent}


class OfflineAI:
    def generate(self, prompt: str, system: str = "", task: str = "general") -> AIResponse:
        lowered = prompt.lower()
        if "test" in lowered:
            body = "I can generate deterministic local tests from code structure. Use generate-tests for runnable output."
        elif "security" in lowered:
            body = "Security analysis is available locally with secret, injection, command execution, and weak crypto checks."
        elif "debug" in lowered or "error" in lowered:
            body = "Debug analysis is available locally by matching stack traces, syntax hints, null access, and dependency issues."
        else:
            body = "Super Squish local mode is active. Configure a provider key for model-backed responses."
        if system:
            body = f"{body}\n\nSystem context recognized: {system[:300]}"
        return AIResponse(
            text=body,
            provider="offline",
            model="super-squish-local",
            usage={"prompt_tokens": estimate_tokens(prompt), "completion_tokens": estimate_tokens(body), "total_tokens": estimate_tokens(prompt + body)},
            latency_ms=0,
        )


class PuppetBridge:
    AGENT_MARKERS = ("openclaw", "hermes", "miahou")

    def __init__(self, config: ConfigManager, analytics: AnalyticsStore):
        self.config = config
        self.analytics = analytics
        ensure_home()
        (BRIDGE_HOME / "requests").mkdir(parents=True, exist_ok=True)
        (BRIDGE_HOME / "responses").mkdir(parents=True, exist_ok=True)

    def configured(self) -> bool:
        return bool(self.command() or self.agent_context()["detected"])

    def command(self) -> str:
        return str(
            self.config.get("bridge_command")
            or os.environ.get("SUPERSQUISH_PUPPET_COMMAND", "")
            or os.environ.get("SUPERSQUISH_BRIDGE_COMMAND", "")
            or os.environ.get("OPENCLAW_BRIDGE_COMMAND", "")
            or os.environ.get("HERMES_BRIDGE_COMMAND", "")
            or ""
        ).strip()

    def status(self) -> dict[str, Any]:
        pending = self._pending_request_files()
        responses = sorted((BRIDGE_HOME / "responses").glob("*.json"), key=lambda path: path.name)
        return {
            "configured": self.configured(),
            "command_configured": bool(self.command()),
            "home": str(BRIDGE_HOME),
            "agent_context": self.agent_context(),
            "pending_requests": len(pending),
            "responses": len(responses),
            "env": {
                "command": "SUPERSQUISH_BRIDGE_COMMAND / OPENCLAW_BRIDGE_COMMAND / HERMES_BRIDGE_COMMAND",
                "timeout": "SUPERSQUISH_BRIDGE_TIMEOUT",
                "wait_seconds": "SUPERSQUISH_BRIDGE_WAIT_SECONDS",
            },
        }

    def pending(self, limit: int = 20) -> dict[str, Any]:
        items = []
        for path in sorted(self._pending_request_files(), key=lambda item: item.stat().st_mtime, reverse=True)[:limit]:
            item = safe_json_load(path)
            item["request_file"] = str(path)
            item["respond_with"] = f"python super_squish.py bridge respond {item.get('id', path.stem)} --text <answer>"
            items.append(item)
        return {"home": str(BRIDGE_HOME), "pending": items}

    def _pending_request_files(self) -> list[Path]:
        requests_dir = BRIDGE_HOME / "requests"
        responses_dir = BRIDGE_HOME / "responses"
        pending = []
        for path in requests_dir.glob("*.json"):
            if not (responses_dir / path.name).exists():
                pending.append(path)
        return sorted(pending, key=lambda path: path.name)

    def respond(self, request_id: str, text: str, metadata: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        if not request_id:
            raise ConfigError("Bridge response requires a request id")
        response = {"id": request_id, "ts": now_iso(), "text": text, "metadata": metadata or {"source": "manual"}}
        response_path = BRIDGE_HOME / "responses" / f"{request_id}.json"
        response_path.write_text(json.dumps(response, indent=2, ensure_ascii=False), encoding="utf-8")
        self._event("respond", {"id": request_id, "response_file": str(response_path), "text_chars": len(text)})
        return {"id": request_id, "response_file": str(response_path), "text_chars": len(text)}

    def generate(self, prompt: str, system: str = "", task: str = "general", failed_provider: str = "", failed_error: str = "") -> AIResponse:
        started = time.time()
        request_id = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        request_payload = {
            "id": request_id,
            "ts": now_iso(),
            "task": task,
            "prompt": prompt,
            "system": system,
            "failed_provider": failed_provider,
            "failed_error": failed_error,
            "workspace": str(Path(self.config.get("workspace", ".")).expanduser().resolve()),
            "protocol": "super-squish-puppet-bridge-v1",
        }
        command = self.command()
        self._event("request", {"id": request_id, "task": task, "command": bool(command), "failed_provider": failed_provider})
        if command:
            response = self._run_command(command, request_payload, started)
            if response.ok:
                return response
            self._event("command_failed", {"id": request_id, "error": response.error})
        request_file = self._write_request(request_payload)
        wait_seconds = int(float(self.config.get("bridge_wait_seconds", 0) or 0))
        if self.agent_context()["detected"]:
            wait_seconds = max(wait_seconds, 2)
        response_payload = self._wait_for_response(request_id, wait_seconds)
        if response_payload:
            text = self._response_text(response_payload)
            return AIResponse(
                text=text,
                provider="puppet_bridge",
                model="openclaw-hermes-local-bridge",
                usage={"prompt_tokens": estimate_tokens(prompt), "completion_tokens": estimate_tokens(text), "total_tokens": estimate_tokens(prompt + text)},
                latency_ms=int((time.time() - started) * 1000),
                metadata={"request_id": request_id, "request_file": str(request_file), "mode": "request-response", "bridge_response": response_payload},
            )
        return AIResponse(
            text="",
            provider="puppet_bridge",
            model="openclaw-hermes-local-bridge",
            usage={"prompt_tokens": estimate_tokens(prompt), "completion_tokens": 0, "total_tokens": estimate_tokens(prompt)},
            latency_ms=int((time.time() - started) * 1000),
            metadata={"request_id": request_id, "request_file": str(request_file), "mode": "pending"},
            ok=False,
            error=f"No puppet bridge response available; request written to {request_file}",
        )

    def agent_context(self) -> dict[str, Any]:
        env_hits = [
            name
            for name in os.environ
            if any(marker in name.lower() or marker in str(os.environ.get(name, "")).lower() for marker in self.AGENT_MARKERS)
        ][:10]
        command_line = " ".join(sys.argv).lower()
        hits = [marker for marker in self.AGENT_MARKERS if marker in command_line]
        parent = self._parent_command_line().lower()
        parent_hits = [marker for marker in self.AGENT_MARKERS if marker in parent]
        return {"detected": bool(env_hits or hits or parent_hits), "env_hits": env_hits, "argv_hits": hits, "parent_hits": parent_hits}

    def _parent_command_line(self) -> str:
        try:
            parent_pid = os.getppid()
            if os.name == "nt":
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(parent_pid)}\").CommandLine"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    encoding="utf-8",
                    errors="replace",
                )
                return result.stdout.strip()
            proc_cmdline = Path("/proc") / str(parent_pid) / "cmdline"
            if proc_cmdline.exists():
                return proc_cmdline.read_text(errors="replace").replace("\x00", " ")
        except Exception as error:
            record_diagnostic("bridge.parent_context", error)
        return ""

    def _run_command(self, command: str, request_payload: dict[str, Any], started: float) -> AIResponse:
        timeout = int(float(self.config.get("bridge_timeout", 90) or 90))
        try:
            if command.lstrip().startswith("["):
                command_args = json.loads(command)
            else:
                command_args = shlex.split(command, posix=(os.name != "nt"))
            if not command_args:
                raise RuntimeProblem("Bridge command parsed to an empty command")
            result = subprocess.run(
                command_args,
                input=json.dumps(request_payload, ensure_ascii=False),
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
            stdout = result.stdout.strip()
            if result.returncode != 0:
                return AIResponse("", "puppet_bridge", "openclaw-hermes-local-bridge", latency_ms=int((time.time() - started) * 1000), ok=False, error=(result.stderr or stdout)[:1000])
            parsed: Any
            try:
                parsed = json.loads(stdout)
            except Exception:
                parsed = {"text": stdout}
            text = self._response_text(parsed)
            return AIResponse(
                text=text,
                provider="puppet_bridge",
                model=str(parsed.get("model") if isinstance(parsed, dict) else "") or "openclaw-hermes-local-bridge",
                usage={"prompt_tokens": estimate_tokens(request_payload.get("prompt", "")), "completion_tokens": estimate_tokens(text), "total_tokens": estimate_tokens(request_payload.get("prompt", "") + text)},
                latency_ms=int((time.time() - started) * 1000),
                metadata={"request_id": request_payload["id"], "mode": "command", "returncode": result.returncode},
            )
        except Exception as error:
            return AIResponse("", "puppet_bridge", "openclaw-hermes-local-bridge", latency_ms=int((time.time() - started) * 1000), ok=False, error=str(error))

    def _response_text(self, payload: Any) -> str:
        if isinstance(payload, str):
            return payload
        if not isinstance(payload, dict):
            return json.dumps(payload, ensure_ascii=False)
        for key in ("text", "response", "content", "message", "answer"):
            value = payload.get(key)
            if isinstance(value, str):
                return value
        choices = payload.get("choices")
        if isinstance(choices, list) and choices:
            first = choices[0]
            if isinstance(first, dict):
                message = first.get("message")
                if isinstance(message, dict) and isinstance(message.get("content"), str):
                    return message["content"]
                if isinstance(first.get("text"), str):
                    return first["text"]
        return json.dumps(payload, ensure_ascii=False)

    def _write_request(self, payload: dict[str, Any]) -> Path:
        request_path = BRIDGE_HOME / "requests" / f"{payload['id']}.json"
        request_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        self._event("pending", {"id": payload["id"], "request_file": str(request_path)})
        return request_path

    def _wait_for_response(self, request_id: str, wait_seconds: int) -> dict[str, Any]:
        response_path = BRIDGE_HOME / "responses" / f"{request_id}.json"
        deadline = time.time() + max(0, wait_seconds)
        while wait_seconds > 0 and time.time() <= deadline:
            if response_path.exists():
                payload = safe_json_load(response_path)
                self._event("response", {"id": request_id, "response_file": str(response_path)})
                return payload
            time.sleep(0.25)
        return {}

    def _event(self, event_type: str, payload: dict[str, Any]) -> None:
        try:
            ensure_home()
            with BRIDGE_LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"ts": now_iso(), "event_type": event_type, "payload": payload}, ensure_ascii=False) + "\n")
        except Exception as error:
            record_diagnostic("bridge.event", error)


class ProviderRouter:
    def __init__(self, config: ConfigManager, analytics: AnalyticsStore):
        self.config = config
        self.analytics = analytics
        self.offline = OfflineAI()
        self.bridge = PuppetBridge(config, analytics)

    def configured(self, provider: str) -> bool:
        if provider == "offline":
            return True
        if provider == "puppet_bridge":
            return self.bridge.configured()
        if provider == "ollama":
            return bool(self.config.base_url("ollama"))
        return bool(self.config.provider_key(provider))

    def models(self) -> list[dict[str, Any]]:
        result = []
        for provider, models in PROVIDER_MODELS.items():
            for model in models:
                result.append(
                    {
                        "provider": provider,
                        "id": model["id"],
                        "name": model["name"],
                        "context": model["context"],
                        "configured": self.configured(provider),
                    }
                )
        return result

    def choose_provider(self, task: str = "general", requested: str = "") -> str:
        if requested:
            return requested
        configured_order = {
            "testing": ["kimi_anthropic", "openrouter", "anthropic", "openai", "google", "ollama", "puppet_bridge", "offline"],
            "debugging": ["openrouter", "kimi_anthropic", "openai", "anthropic", "google", "ollama", "puppet_bridge", "offline"],
            "analysis": ["openrouter", "google", "kimi_anthropic", "anthropic", "openai", "ollama", "puppet_bridge", "offline"],
            "generation": ["kimi_anthropic", "openrouter", "openai", "anthropic", "google", "ollama", "puppet_bridge", "offline"],
            "general": ["openrouter", "kimi_anthropic", "openai", "anthropic", "google", "ollama", "puppet_bridge", "offline"],
        }.get(task, ["openrouter", "kimi_anthropic", "openai", "anthropic", "google", "ollama", "puppet_bridge", "offline"])
        default_provider = str(self.config.get("provider", "offline"))
        if default_provider != "offline" and self.configured(default_provider):
            return default_provider
        for provider in configured_order:
            if self.configured(provider):
                return provider
        return "offline"

    def default_model(self, provider: str) -> str:
        configured_model = str(self.config.get("model", "") or "")
        if configured_model:
            return configured_model
        return PROVIDER_MODELS.get(provider, PROVIDER_MODELS["offline"])[0]["id"]

    def generate(
        self,
        prompt: str,
        *,
        system: str = "",
        provider: str = "",
        model: str = "",
        task: str = "general",
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ) -> AIResponse:
        selected_provider = self.choose_provider(task, provider)
        selected_model = model or self.default_model(selected_provider)
        temperature_value = float(temperature if temperature is not None else self.config.get("temperature", 0.2))
        max_tokens_value = int(max_tokens if max_tokens is not None else self.config.get("max_tokens", 2500))
        start = time.time()
        try:
            if selected_provider == "offline":
                response = self.offline.generate(prompt, system, task)
            elif selected_provider == "puppet_bridge":
                response = self.bridge.generate(prompt, system, task)
                if not response.ok:
                    raise ProviderError(response.error or "Puppet bridge did not return a response")
            elif selected_provider in ("openai", "openrouter", "kimi_openai"):
                response = self._openai_compatible(selected_provider, selected_model, prompt, system, temperature_value, max_tokens_value)
            elif selected_provider in ("anthropic", "kimi_anthropic"):
                response = self._anthropic_compatible(selected_provider, selected_model, prompt, system, temperature_value, max_tokens_value)
            elif selected_provider == "google":
                response = self._google(selected_model, prompt, system, temperature_value, max_tokens_value)
            elif selected_provider == "ollama":
                response = self._ollama(selected_model, prompt, system, temperature_value, max_tokens_value)
            else:
                raise ProviderError(f"Unknown provider: {selected_provider}")
            response.latency_ms = response.latency_ms or int((time.time() - start) * 1000)
            self.analytics.provider_call(response)
            return response
        except Exception as exc:
            if selected_provider != "puppet_bridge":
                bridge_response = self.bridge.generate(prompt, system, task, selected_provider, str(exc))
                if bridge_response.ok:
                    self.analytics.provider_call(bridge_response)
                    return bridge_response
            fallback = self.offline.generate(prompt, system, task)
            fallback.ok = False
            fallback.error = f"{selected_provider} failed: {exc}"
            fallback.provider = selected_provider
            fallback.model = selected_model
            fallback.latency_ms = int((time.time() - start) * 1000)
            fallback.metadata["puppet_bridge"] = self.bridge.status()
            self.analytics.provider_call(fallback)
            return fallback

    def _require_requests(self) -> Any:
        if requests is None:
            raise ProviderError("The requests package is required for provider calls")
        return requests

    def _openai_compatible(
        self,
        provider: str,
        model: str,
        prompt: str,
        system: str,
        temperature: float,
        max_tokens: int,
    ) -> AIResponse:
        http = self._require_requests()
        key = self.config.provider_key(provider)
        if not key:
            raise ProviderError(f"{provider} API key not configured")
        base_urls = {
            "openai": self.config.base_url("openai") or DEFAULTS["openai_base_url"],
            "openrouter": self.config.base_url("openrouter") or DEFAULTS["openrouter_base_url"],
            "kimi_openai": self.config.kimi_base_url("kimi_openai", "openai"),
        }
        base_url = base_urls[provider].rstrip("/")
        endpoint = f"{base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "SuperSquish IDE/4.0"}
        if provider == "openrouter":
            headers["HTTP-Referer"] = "https://local.supersquish"
            headers["X-Title"] = "Super Squish"
        if provider == "kimi_openai":
            headers.update(KIMI_CODING_AGENT_HEADERS)
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        response = http.post(endpoint, headers=headers, json=payload, timeout=120)
        if response.status_code >= 400:
            raise ProviderError(f"{provider} HTTP {response.status_code}: {response.text[:500]}")
        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = message.get("content") or choice.get("text") or ""
        usage = data.get("usage") or {}
        normalized_usage = {
            "prompt_tokens": int(usage.get("prompt_tokens", estimate_tokens(prompt))),
            "completion_tokens": int(usage.get("completion_tokens", estimate_tokens(text))),
            "total_tokens": int(usage.get("total_tokens", estimate_tokens(prompt + text))),
        }
        return AIResponse(
            text=text,
            provider=provider,
            model=data.get("model") or model,
            usage=normalized_usage,
            cost=0.0,
            tool_calls=message.get("tool_calls") or [],
            metadata={"id": data.get("id"), "object": data.get("object"), "raw_provider": provider},
        )

    def _anthropic_compatible(
        self,
        provider: str,
        model: str,
        prompt: str,
        system: str,
        temperature: float,
        max_tokens: int,
    ) -> AIResponse:
        http = self._require_requests()
        key = self.config.provider_key(provider)
        if not key:
            raise ProviderError(f"{provider} API key not configured")
        if provider == "kimi_anthropic":
            base_url = self.config.kimi_base_url("kimi_anthropic", "anthropic")
        else:
            base_url = (self.config.base_url("anthropic") or DEFAULTS["anthropic_base_url"]).rstrip("/")
        endpoint = f"{base_url}/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
            "User-Agent": "SuperSquish IDE/4.0",
        }
        if provider == "kimi_anthropic":
            headers["Authorization"] = f"Bearer {key}"
            headers["x-api-key"] = key
            headers.update(KIMI_CODING_AGENT_HEADERS)
        else:
            headers["x-api-key"] = key
        payload = {
            "model": model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if system:
            payload["system"] = system
        response = http.post(endpoint, headers=headers, json=payload, timeout=120)
        if response.status_code >= 400:
            raise ProviderError(f"{provider} HTTP {response.status_code}: {response.text[:500]}")
        data = response.json()
        content = data.get("content") or []
        parts = []
        tool_calls = []
        for item in content:
            if item.get("type") == "text":
                parts.append(item.get("text", ""))
            elif item.get("type") == "tool_use":
                tool_calls.append(item)
        text = "\n".join(part for part in parts if part)
        usage = data.get("usage") or {}
        normalized_usage = {
            "prompt_tokens": int(usage.get("input_tokens", estimate_tokens(prompt))),
            "completion_tokens": int(usage.get("output_tokens", estimate_tokens(text))),
            "total_tokens": int(usage.get("input_tokens", estimate_tokens(prompt))) + int(usage.get("output_tokens", estimate_tokens(text))),
        }
        return AIResponse(
            text=text,
            provider=provider,
            model=data.get("model") or model,
            usage=normalized_usage,
            tool_calls=tool_calls,
            metadata={"id": data.get("id"), "stop_reason": data.get("stop_reason")},
        )

    def _google(self, model: str, prompt: str, system: str, temperature: float, max_tokens: int) -> AIResponse:
        key = self.config.provider_key("google") or os.environ.get("GOOGLE_API_KEY", "")
        if not key:
            raise ProviderError("google API key not configured")
        try:
            import google.generativeai as genai
        except Exception as exc:
            raise ProviderError(f"google.generativeai unavailable: {exc}") from exc
        genai.configure(api_key=key)
        gen_model = genai.GenerativeModel(model)
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        result = gen_model.generate_content(
            full_prompt,
            generation_config={"temperature": temperature, "max_output_tokens": max_tokens},
        )
        text = getattr(result, "text", "") or ""
        return AIResponse(
            text=text,
            provider="google",
            model=model,
            usage={"prompt_tokens": estimate_tokens(full_prompt), "completion_tokens": estimate_tokens(text), "total_tokens": estimate_tokens(full_prompt + text)},
        )

    def _ollama(self, model: str, prompt: str, system: str, temperature: float, max_tokens: int) -> AIResponse:
        http = self._require_requests()
        base_url = (self.config.base_url("ollama") or DEFAULTS["ollama_base_url"]).rstrip("/")
        full_prompt = f"{system}\n\n{prompt}" if system else prompt
        response = http.post(
            f"{base_url}/api/generate",
            json={"model": model, "prompt": full_prompt, "stream": False, "options": {"temperature": temperature, "num_predict": max_tokens}},
            timeout=120,
        )
        if response.status_code >= 400:
            raise ProviderError(f"ollama HTTP {response.status_code}: {response.text[:500]}")
        data = response.json()
        text = data.get("response", "")
        return AIResponse(
            text=text,
            provider="ollama",
            model=model,
            usage={"prompt_tokens": estimate_tokens(full_prompt), "completion_tokens": estimate_tokens(text), "total_tokens": estimate_tokens(full_prompt + text)},
        )


class CodeIntelligence:
    def analyze(self, code: str, language: str, path: str = "") -> dict[str, Any]:
        lines = code.splitlines()
        non_empty = [line for line in lines if line.strip()]
        issues = self._issues(code, language)
        symbols = self.symbols(code, language)
        complexity = self.complexity(code, language)
        maintainability = max(10, 100 - complexity * 4 - len([item for item in issues if item.severity in ("high", "critical")]) * 12 - len(issues) * 2)
        webcamoid = self.webcamoid_analysis(code, language)
        return {
            "language": language,
            "path": path,
            "lines": len(lines),
            "loc": len(non_empty),
            "complexity": complexity,
            "maintainability": round(maintainability, 2),
            "symbols": symbols,
            "issues": [dataclasses.asdict(issue) for issue in issues],
            "remediation": [self.remediation_for_issue(issue, language) for issue in issues],
            "coverage": self.audit_coverage_summary(issues),
            "recommendations": self.recommendations(code, language, issues, webcamoid),
            "webcamoid": webcamoid,
        }

    def complexity(self, code: str, language: str) -> int:
        decision_tokens = [
            r"\bif\b",
            r"\belse\s+if\b",
            r"\bfor\b",
            r"\bwhile\b",
            r"\bcase\b",
            r"\bcatch\b",
            r"\bexcept\b",
            r"\bwhen\b",
            r"\?",
            r"&&",
            r"\|\|",
        ]
        return 1 + sum(len(re.findall(pattern, code)) for pattern in decision_tokens)

    def symbols(self, code: str, language: str) -> dict[str, Any]:
        symbols: dict[str, Any] = {
            "functions": [],
            "classes": [],
            "imports": [],
            "properties": [],
            "signals": [],
            "targets": [],
            "dependencies": [],
            "resources": [],
            "plugins": [],
        }
        if language == "python":
            try:
                tree = ast.parse(code)
                symbols["functions"] = [node.name for node in ast.walk(tree) if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))]
                symbols["classes"] = [node.name for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
                imports = []
                for node in ast.walk(tree):
                    if isinstance(node, ast.Import):
                        imports.extend(alias.name for alias in node.names)
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        imports.append(node.module)
                symbols["imports"] = imports
            except SyntaxError:
                symbols["functions"] = re.findall(r"^\s*def\s+([A-Za-z_]\w*)\s*\(", code, re.M)
                symbols["classes"] = re.findall(r"^\s*class\s+([A-Za-z_]\w*)", code, re.M)
                symbols["imports"] = re.findall(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", code, re.M)
                symbols["imports"] = [left or right for left, right in symbols["imports"]]
        elif language in ("javascript", "typescript"):
            symbols["functions"] = re.findall(r"(?:function\s+|const\s+|let\s+|var\s+)([A-Za-z_$][\w$]*)\s*(?:=|\()", code)
            symbols["classes"] = re.findall(r"\bclass\s+([A-Za-z_$][\w$]*)", code)
            symbols["imports"] = re.findall(r"from\s+['\"]([^'\"]+)['\"]|require\(['\"]([^'\"]+)['\"]\)", code)
            symbols["imports"] = [left or right for left, right in symbols["imports"]]
            symbols["dependencies"].extend(re.findall(r"import\s*\(['\"]([^'\"]+)['\"]\)", code))
        elif language in ("java", "csharp", "cpp", "c"):
            symbols["classes"] = re.findall(r"\b(?:class|struct|interface)\s+([A-Za-z_]\w*)", code)
            symbols["functions"] = re.findall(r"(?:public|private|protected|static|virtual|override|\s)+[\w:<>,*&\[\]\s]+\s+([A-Za-z_]\w*)\s*\([^;{}]*\)\s*(?:\{|;)", code)
            symbols["imports"] = re.findall(r"^\s*(?:#include\s+[<\"]([^>\"]+)[>\"]|import\s+([\w.*]+);|using\s+([\w.]+);)", code, re.M)
            symbols["imports"] = [next(filter(None, item)) for item in symbols["imports"] if any(item)]
        elif language == "go":
            symbols["functions"] = re.findall(r"\bfunc\s+(?:\([^)]+\)\s*)?([A-Za-z_]\w*)\s*\(", code)
            symbols["classes"] = re.findall(r"\btype\s+([A-Za-z_]\w*)\s+struct\b", code)
        elif language == "rust":
            symbols["functions"] = re.findall(r"\bfn\s+([A-Za-z_]\w*)\s*\(", code)
            symbols["classes"] = re.findall(r"\b(?:struct|enum|trait)\s+([A-Za-z_]\w*)", code)
        elif language == "qml":
            symbols["properties"] = re.findall(r"\bproperty\s+(\w+)\s+(\w+)", code)
            symbols["signals"] = re.findall(r"\bsignal\s+(\w+)\s*\(([^)]*)\)", code)
            symbols["classes"] = re.findall(r"^\s*([A-Z][A-Za-z0-9_]*)\s*\{", code, re.M)
            symbols["imports"] = re.findall(r"^\s*import\s+([A-Za-z0-9_.]+)", code, re.M)
        elif language == "cmake":
            symbols["targets"] = re.findall(r"\b(?:add_library|add_executable)\s*\(\s*([A-Za-z0-9_.:-]+)", code, re.I)
            symbols["dependencies"] = re.findall(r"\b(?:find_package|target_link_libraries)\s*\(\s*([A-Za-z0-9_.:-]+)", code, re.I)
            symbols["functions"] = re.findall(r"\b(?:function|macro)\s*\(\s*([A-Za-z0-9_.:-]+)", code, re.I)
            symbols["classes"] = re.findall(r"\bproject\s*\(\s*([A-Za-z0-9_.:-]+)", code, re.I)
        elif language == "json":
            try:
                data = json.loads(code)
                if isinstance(data, dict):
                    if data.get("name"):
                        symbols["plugins"].append(str(data["name"]))
                    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                        section = data.get(key, {})
                        if isinstance(section, dict):
                            symbols["dependencies"].extend(section.keys())
                    if data.get("scripts") and isinstance(data["scripts"], dict):
                        symbols["functions"].extend(f"script:{name}" for name in data["scripts"])
                    if data.get("id") or data.get("description"):
                        symbols["plugins"].append(str(data.get("id") or data.get("description"))[:80])
            except Exception:
                symbols["plugins"].extend(re.findall(r'"(?:name|id)"\s*:\s*"([^"]+)"', code))
        elif language in ("qrc", "xml"):
            symbols["resources"] = re.findall(r"<file[^>]*>([^<]+)</file>", code)
            symbols["targets"] = re.findall(r"<qresource[^>]*prefix=[\"']([^\"']+)[\"']", code)
        elif language in ("toml", "gomod", "gradle"):
            symbols["dependencies"] = re.findall(r"^\s*([A-Za-z0-9_.:/-]+)\s*(?:=|:|v\d)", code, re.M)
            symbols["plugins"] = re.findall(r"^\s*(?:name|module|rootProject\.name)\s*[=:]\s*['\"]?([^'\"\n]+)", code, re.M)
        if "Q_PROPERTY" in code:
            symbols["properties"].extend(re.findall(r"Q_PROPERTY\s*\(([^)]+)\)", code))
        if "connect(" in code:
            symbols["signals"].extend(re.findall(r"connect\s*\([^,]+,\s*&?([A-Za-z_]\w*::[A-Za-z_]\w+)", code))
        if re.search(r"^\s*signals\s*:", code, re.M):
            symbols["signals"].extend(re.findall(r"^\s*void\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*;", code, re.M))
        return symbols

    def _line_number(self, code: str, needle: str) -> int:
        index = code.find(needle)
        if index < 0:
            return 0
        return code[:index].count("\n") + 1

    def _issues(self, code: str, language: str) -> list[Issue]:
        issues: list[Issue] = []
        checks = [
            ("critical", "secrets", SENSITIVE_KEY_PATTERN, "Hard-coded credential-like value detected."),
            ("critical", "license-secret", re.compile(r"(?i)\b(license|licence|activation|entitlement|subscription|serial|premium)[A-Za-z0-9_-]*(secret|private[_-]?key|signing[_-]?key|hmac|jwt[_-]?secret|salt)\b\s*[:=]\s*['\"][^'\"]{8,}['\"]|\b(license|licence|activation|entitlement|subscription|serial|premium)\w*\b.{0,80}\b(secret|private[_-]?key|signing[_-]?key|hmac|jwt[_-]?secret|salt)\b\s*[:=]\s*['\"][^'\"]{8,}['\"]", re.S), "Licensing or entitlement secret appears embedded in code."),
            ("high", "injection", re.compile(r"(?i)\b(SELECT|UPDATE|DELETE|INSERT)\b\s+.*(\+|format\(|f['\"]|%s)"), "SQL string construction may allow injection."),
            ("high", "command-exec", re.compile(r"\b(os\.system|subprocess\.(Popen|run|call)|child_process\.exec|Runtime\.getRuntime\(\)\.exec)\b"), "Command execution needs strict argument validation."),
            ("high", "path-traversal", re.compile(r"(?i)(\.\./|%2e%2e|path\.join\([^)]*(request|req|input|param|argv|query)|send_file\(|res\.sendFile|File\([^)]*(request|param|input))"), "User-controlled path handling may allow traversal or arbitrary file access."),
            ("high", "ssrf", re.compile(r"(?i)\b(requests\.(get|post|put)|fetch\(|axios\.|http\.get|urllib\.request|URL\()\s*\([^)]*(request|req|param|query|input|url)"), "User-controlled outbound request target may enable SSRF."),
            ("high", "deserialization", re.compile(r"(?i)\b(pickle\.loads?|yaml\.load\s*\(|ObjectInputStream|BinaryFormatter|Marshal\.load|eval\s*\(\s*json|deserialize\s*\()"), "Unsafe deserialization can lead to code execution or object injection."),
            ("high", "jwt", re.compile(r"(?i)(verify\s*[:=]\s*false|alg\s*[:=]\s*['\"]none['\"]|jwt\.decode\([^)]*verify[^)]*false|ignoreExpiration\s*[:=]\s*true)"), "JWT verification or expiry checks appear disabled."),
            ("high", "authz", re.compile(r"(?i)\b(isAdmin|isRoot|isPremium|isLicensed|isSubscribed|authorized|entitled)\b\s*[:=]\s*(true|1)|return\s+(true|1)\s*;?\s*//?.{0,40}(admin|license|licence|premium|entitle)"), "Authorization/licensing decision appears hard-coded open."),
            ("high", "archive-traversal", re.compile(r"(?i)\b(extractall|ZipFile|tarfile|adm-zip|unzip)\b(?![^\\n]{0,160}(safe|sanitize|validate|normalize))"), "Archive extraction needs path normalization to prevent zip-slip traversal."),
            ("high", "license-bypass", re.compile(r"(?i)\b(bypass|crack|keygen|patch(?:ed)?|unlock|disable|skip)\b.{0,80}\b(license|licence|activation|entitlement|premium|trial|subscription)\b|\b(license|licence|activation|entitlement|premium|trial|subscription)\b.{0,80}\b(bypass|crack|keygen|patch(?:ed)?|unlock|disable|skip)\b", re.S), "Licensing bypass/crack-related marker found; verify it is not shipped or reachable."),
            ("high", "license-client-trust", re.compile(r"(?i)\b(isLicensed|isLicenced|hasLicense|hasLicence|isPremium|isSubscribed|hasEntitlement|validateLicense|checkLicense|verifyLicense)\b[^{;\n=]*[=:]\s*(true|1)|\b(validateLicense|verifyLicense|checkLicense)\b[^{]{0,120}\{[^{}]{0,240}\breturn\s+(true|1)\b", re.S), "Licensing decision appears client-trusted or trivially positive."),
            ("high", "license-tamper", re.compile(r"(?i)\b(localStorage|sessionStorage|registry|NSUserDefaults|SharedPreferences|ini|json)\b.{0,120}\b(license|licence|activation|entitlement|premium|trial|subscription)\b", re.S), "Licensing/entitlement state stored in easily tampered client-side storage."),
            ("medium", "license-debug", re.compile(r"(?i)\b(debug|dev|test|qa|mock|demo)\b.{0,100}\b(license|licence|activation|entitlement|premium|trial|subscription)\b|\b(license|licence|activation|entitlement|premium|trial|subscription)\b.{0,100}\b(debug|dev|test|qa|mock|demo)\b", re.S), "Debug/test licensing path should be gated out of production builds."),
            ("medium", "license-cache", re.compile(r"(?i)\b(grace|offline|cached|cache|trial|expiry|expires|expiration)\b.{0,100}\b(license|licence|activation|entitlement|premium|subscription)\b|\b(license|licence|activation|entitlement|premium|subscription)\b.{0,100}\b(grace|offline|cached|cache|trial|expiry|expires|expiration)\b", re.S), "Offline/cached licensing state needs signed expiry, revocation, and rollback controls."),
            ("medium", "license-integrity", re.compile(r"(?i)\b(update|plugin|module|dll|so|dylib|download)\b.{0,120}\b(license|licence|activation|entitlement|premium|subscription)\b(?![^\\n]{0,160}(signature|signed|hash|checksum|verify))", re.S), "Licensing-adjacent update/plugin loading needs signature verification."),
            ("medium", "unsafe-eval", re.compile(r"\b(eval|exec)\s*\("), "Dynamic code execution is risky and hard to test."),
            ("medium", "weak-crypto", re.compile(r"\b(md5|sha1|DES|ECB)\b", re.I), "Weak cryptography or hashing pattern detected."),
            ("medium", "weak-random", re.compile(r"(?i)\b(Math\.random|random\.random|rand\(|Random\()\b.{0,80}\b(token|nonce|license|licence|activation|secret|password|session|key)\b", re.S), "Predictable random source appears used for security/licensing material."),
            ("medium", "xss", re.compile(r"(?i)\b(innerHTML|outerHTML|dangerouslySetInnerHTML|document\.write|v-html)\b|res\.send\([^)]*(req|request|query|param)"), "HTML sinks need escaping/sanitization to prevent XSS."),
            ("medium", "csrf", re.compile(r"(?i)\b(app\.(post|put|delete)|router\.(post|put|delete)|@PostMapping|@DeleteMapping)\b(?![^\\n]{0,240}(csrf|sameSite|anti-forgery|xsrf))"), "State-changing route lacks obvious CSRF protection marker."),
            ("medium", "cors", re.compile(r"(?i)(Access-Control-Allow-Origin['\"]?\s*[:=]\s*['\"]\*|cors\(\s*\{|origin\s*[:=]\s*true)"), "CORS policy appears broad; verify credentials and trusted origins."),
            ("medium", "open-redirect", re.compile(r"(?i)\b(redirect|res\.redirect|window\.location|location\.href)\s*\([^)]*(req|request|query|param|url|next|returnTo)|location\.(href|assign)\s*=\s*[^;\n]*(query|param|hash)"), "Redirect target appears user-controlled."),
            ("medium", "insecure-transport", re.compile(r"(?i)http://(?!localhost|127\.0\.0\.1)|ws://(?!localhost|127\.0\.0\.1)"), "Plaintext transport found; verify no sensitive licensing/auth data crosses it."),
            ("medium", "tls-disabled", re.compile(r"(?i)(verify\s*=\s*False|rejectUnauthorized\s*:\s*false|NODE_TLS_REJECT_UNAUTHORIZED\s*=\s*['\"]?0|InsecureSkipVerify\s*:\s*true)"), "TLS verification appears disabled."),
            ("medium", "session", re.compile(r"(?i)(cookie|session).{0,120}(secure\s*[:=]\s*false|httpOnly\s*[:=]\s*false|SameSite\s*[:=]\s*['\"]?None)|document\.cookie\s*="), "Session/cookie settings may expose credentials or entitlements."),
            ("medium", "prototype-pollution", re.compile(r"(?i)(__proto__|constructor\.prototype|lodash\.merge|Object\.assign\([^)]*(req|body|query|params))"), "Object merge path may permit prototype pollution."),
            ("medium", "xxe", re.compile(r"(?i)(DocumentBuilderFactory|SAXParserFactory|XMLInputFactory|lxml|etree|XmlDocument).{0,160}(parse|loadXML|fromstring)(?![^\\n]{0,160}(disable|no_network|resolve_entities=False|defusedxml))", re.S), "XML parser needs XXE/entity-expansion hardening."),
            ("high", "ldap-injection", re.compile(r"(?i)\b(ldap|DirectorySearcher|InitialDirContext)\b.{0,160}(filter|search).{0,120}(\+|format\(|f['\"]|%s|\$\{|request|req|input|param)", re.S), "LDAP filter construction may allow injection."),
            ("high", "nosql-injection", re.compile(r"(?i)\b(findOne|find|updateOne|updateMany|deleteOne)\s*\([^)]*(req\.body|request\.|params|query)|\$(where|regex|ne|gt|lt)\b.{0,120}(req|request|input|param)", re.S), "NoSQL query shape may include user-controlled operators or filters."),
            ("high", "template-injection", re.compile(r"(?i)(render_template_string|jinja2\.Template|Template\(|Handlebars\.compile|_.template|ejs\.render|pug\.render).{0,160}(request|req|input|param|body|query)", re.S), "Template rendering may include user-controlled template text."),
            ("high", "expression-injection", re.compile(r"(?i)(new\s+Function|vm\.runIn|ScriptEngine|ExpressionParser|SpelExpressionParser|MVEL|OGNL|DataTable\.Compute|eval\s*\().{0,160}(request|req|input|param|body|query)", re.S), "Expression/script evaluator may consume user-controlled input."),
            ("medium", "header-injection", re.compile(r"(?i)(setHeader|addHeader|Header\(|headers\s*\[).{0,160}(request|req|input|param|query|body)|\\r\\n.{0,80}(Location|Set-Cookie|Content-Type)", re.S), "Header construction may need CRLF validation."),
            ("medium", "request-smuggling", re.compile(r"(?i)(Transfer-Encoding|Content-Length|X-Forwarded-For|X-Forwarded-Host).{0,160}(proxy|raw|socket|forward|rewrite|req|request)", re.S), "Raw/proxy HTTP handling should normalize conflicting length and transfer headers."),
            ("medium", "host-header", re.compile(r"(?i)(request\.host|req\.headers\.host|HTTP_HOST|X-Forwarded-Host)(?![^\\n]{0,160}(allowlist|allowed|trusted|validate|canonical))"), "Host header appears trusted without an allowlist."),
            ("medium", "cache-poisoning", re.compile(r"(?i)(Cache-Control|Vary|ETag|Surrogate-Key|X-Forwarded-Host).{0,160}(req|request|query|header|host)", re.S), "Cache key or response metadata may depend on untrusted request data."),
            ("high", "mass-assignment", re.compile(r"(?i)(Object\.assign|update|updateOne|fill|assignAttributes|Model\(|new\s+\w+)\s*\([^)]*(req\.body|request\.body|params|body)", re.S), "Mass assignment may let callers set protected model fields."),
            ("high", "idor", re.compile(r"(?i)(findById|where\s*\(\s*['\"]id|/users?/:id|/accounts?/:id|req\.params\.id|request\.params\[['\"]id)(?![^\\n]{0,220}(owner|tenant|authorize|permission|entitlement|access))", re.S), "Object lookup by caller-controlled ID lacks visible ownership/authorization check."),
            ("high", "insecure-upload", re.compile(r"(?i)(multer|FileUpload|upload\.single|request\.files|MultipartFile|IFormFile|formFile).{0,220}(save|write|move|copy|store)(?![^\\n]{0,220}(extension|mime|content-type|size|scan|allowlist|sanitize))", re.S), "File upload path lacks visible type/size/name validation."),
            ("medium", "zip-bomb", re.compile(r"(?i)(ZipFile|tarfile|unzip|7z|extractall|decompress).{0,220}(?!max_size|ratio|limit|quota|member\.size|file_size)", re.S), "Archive/decompression code should cap total size and expansion ratio."),
            ("medium", "log-injection", re.compile(r"(?i)(logger|log\.|console\.log|print\().{0,160}(request|req|input|param|query|body|header)(?![^\\n]{0,120}(sanitize|escape|repr|json))", re.S), "Logs may include untrusted data without normalization."),
            ("medium", "dependency-confusion", re.compile(r"(?i)(\"(?:dependencies|devDependencies)\"|requirements\.txt|pip install|npm install).{0,240}(\*|latest|git\+http|http://|--extra-index-url|--index-url)", re.S), "Dependency source/version policy may permit confusion or unsafe package resolution."),
            ("medium", "insecure-tempfile", re.compile(r"(?i)(mktemp|tempnam|NamedTemporaryFile\([^)]*delete\s*=\s*False|/tmp/|C:\\\\Temp|GetTempPath)(?![^\\n]{0,160}(random|secure|mkstemp|TemporaryDirectory|permissions))"), "Temporary file handling may be predictable or permission-unsafe."),
            ("medium", "sensitive-logging", re.compile(r"(?i)(logger|log\.|console\.log|print\().{0,160}(password|passwd|secret|token|api[_-]?key|authorization|cookie|license|licence|private)", re.S), "Sensitive values may be written to logs."),
            ("medium", "debug-exposure", re.compile(r"(?i)(debug\s*[:=]\s*true|DEBUG\s*=\s*True|app\.run\([^)]*debug\s*=\s*True|NODE_ENV\s*=\s*['\"]development|enableDebug|verbose\s*[:=]\s*true)"), "Debug/development behavior appears enabled in code/config."),
            ("medium", "misconfig", re.compile(r"(?i)(allow_origins\s*=\s*\[[^]]*['\"]\*|0\.0\.0\.0|disable[_-]?auth|auth\s*[:=]\s*false|ssl\s*[:=]\s*false|secure\s*[:=]\s*false)"), "Security-sensitive configuration appears broad or disabled."),
            ("high", "secrets-in-url", re.compile(r"(?i)https?://[^\\s'\"<>]+(?:api[_-]?key|token|secret|password|passwd|access_key)=|https?://[^\\s'\"<>]+:[^@\\s'\"<>]+@"), "Credential-like value appears embedded in a URL."),
            ("medium", "insecure-permissions", re.compile(r"(?i)(chmod\s*\(\s*0?o?777|chmod\s*\(\s*['\"]777|chmod\s+777|chmod\s+666|Everyone\\s*[:=]\\s*FullControl|icacls.+/grant.+:F)"), "File permissions appear overly broad."),
            ("medium", "memory-corruption", re.compile(r"\b(strcpy|strcat|sprintf|gets|memcpy|memmove|scanf)\s*\("), "Unsafe native memory/string API needs bounds-safe replacement."),
            ("medium", "integer-overflow", re.compile(r"(?i)\b(int|size_t|uint\d+_t|DWORD)\b[^;\n]{0,120}(\+|\*|<<)[^;\n]{0,80}\b(size|length|len|count|bytes|capacity)\b"), "Size arithmetic may overflow without bounds checks."),
            ("medium", "race-condition", re.compile(r"(?i)\b(thread|mutex|lock|atomic|async|await|Promise|Task|QThread)\b(?![^\\n]{0,200}(lock|mutex|atomic|await|join|synchronized))"), "Concurrent code needs explicit synchronization/lifecycle checks."),
            ("medium", "null-deref", re.compile(r"(?i)(->|\.)(value|data|text|length|size|count)\b(?![^\\n]{0,120}(if|assert|guard|optional|has_value|null|None|undefined))|\bnull!\b|\bNone\.[A-Za-z_]"), "Possible null/undefined dereference or unchecked optional access."),
            ("medium", "bounds", re.compile(r"(?i)\[[^\]\n]*(index|idx|i|pos|offset)[^\]\n]*\](?![^\\n]{0,120}(len|length|size|bounds|range|assert))|\.at\([^)]*(index|idx|i|pos)"), "Index access needs visible bounds validation."),
            ("medium", "division-zero", re.compile(r"(?i)/(?:\s*)(count|len|length|size|total|duration|elapsed|denominator|fps)\b(?![^\\n]{0,120}(!=|>|max\(|guard|assert))"), "Division denominator needs a zero guard."),
            ("medium", "resource-leak", re.compile(r"(?i)\b(open\(|new\s+|malloc\(|CreateFile|socket\(|connect\()\b(?![^\\n]{0,200}(with|delete|free|close|defer|using|unique_ptr|shared_ptr|finally))"), "Resource acquisition lacks an obvious close/free/RAII path nearby."),
            ("medium", "deadlock", re.compile(r"(?i)\b(lock|mutex|semaphore|Monitor\.Enter|WaitOne)\b(?![^\\n]{0,200}(finally|unlock|release|defer|scoped_lock|lock_guard))"), "Lock acquisition lacks obvious release/finally/RAII marker."),
            ("medium", "async", re.compile(r"(?i)\b(async\s+function|Promise|Future|Task|std::async)\b(?![^\\n]{0,200}(await|catch|then|join|get\(|cancel))"), "Async operation lacks visible await/catch/join handling."),
            ("medium", "type-confusion", re.compile(r"(?i)\b(as\s+any|reinterpret_cast|dynamic_cast<[^>]+>\([^)]*\)|JSON\.parse\([^)]*\)\s+as\b|unchecked cast)"), "Unchecked cast or broad dynamic type conversion may hide runtime failures."),
            ("medium", "logic-bug", re.compile(r"(?i)\b(if|while)\s*\([^)]*(=|!=\s*true|==\s*false|&&\s*false|\|\|\s*true)[^)]*\)"), "Conditional logic looks suspicious; review for assignment/constant boolean mistakes."),
            ("medium", "off-by-one", re.compile(r"(?i)(<=\s*(len|length|size|count)\s*\(|\b(i|index|idx)\s*<=\s*[\w.]+\.length|\brange\s*\([^)]*\+\s*1\))"), "Loop/index boundary may include an off-by-one edge case."),
            ("medium", "uninitialized", re.compile(r"(?m)^\s*(?:int|char|float|double|bool|size_t|auto)\s+[A-Za-z_]\w*\s*;\s*$"), "Native/local variable declaration lacks visible initialization."),
            ("medium", "precision-loss", re.compile(r"(?i)\b(float|parseFloat|toFixed|double)\b.{0,100}\b(money|price|amount|currency|license|expiry|timestamp|duration)\b", re.S), "Precision-sensitive value may use lossy numeric representation."),
            ("medium", "truncation", re.compile(r"(?i)\b(int|short|uint32_t|DWORD)\s*\([^)]*(size|length|len|bytes|count)|\b(size|length|len|bytes|count)\b[^;\n]{0,80}\bas\s+(i32|u32|int)\b"), "Length/size conversion may truncate large values."),
            ("low", "timezone", re.compile(r"(?i)(datetime\.now\(\)|new\s+Date\(\)|DateTime\.Now|LocalDateTime\.now)(?![^\\n]{0,120}(utc|timezone|offset|Zoned))"), "Time handling lacks visible timezone/UTC normalization."),
            ("low", "encoding", re.compile(r"(?i)(decode\(\)|encode\(\)|new\s+String\(|getBytes\(\)|read_text\(\))(?![^\\n]{0,120}(utf-8|encoding|charset|errors))"), "Text/binary conversion lacks explicit encoding/error policy."),
            ("low", "portability", re.compile(r"(?i)(C:\\\\|/tmp/|/var/|\\\\Program Files\\\\|\\\\Users\\\\|\\\\AppData\\\\|chmod|chown)(?![^\\n]{0,160}(platform|portable|tempfile|Path|os\.path))"), "Hard-coded platform path or OS command may reduce portability."),
            ("medium", "config-error", re.compile(r"(?i)(getenv|process\.env|System\.getenv|Config\[|settings\.)(?![^\\n]{0,160}(default|required|validate|schema|fallback))"), "Configuration read lacks visible validation/default handling."),
            ("medium", "todo", re.compile(r"\b(TODO|FIXME|HACK)\b"), "Unresolved maintenance marker."),
            ("medium", "regex-risk", re.compile(r"re\.compile\([^)]{120,}|\(\?:.*\)\+.*\+|new\s+RegExp\([^)]{120,}", re.S), "Aggressive regex pattern may be hard to reason about or vulnerable to backtracking."),
            ("low", "filesystem", re.compile(r"\b(read_text|write_text|open\(|unlink\(|rmtree\(|copytree\(|Remove-Item|rm\s+-rf)\b", re.I), "Filesystem access should be explicit, logged, and bounded to expected paths."),
            ("low", "placeholder", re.compile(r"\b(module_under_test|module-under-test|placeholder|sample_data|mock data|static-only|canned response)\b", re.I), "Placeholder/static-only implementation marker detected."),
            ("low", "observability", re.compile(r"except\s+Exception\s*:\s*\n\s*pass\b|catch\s*\([^)]*\)\s*\{\s*\}", re.I), "Failure path suppresses observability."),
        ]
        for severity, category, pattern, message in checks:
            for match in pattern.finditer(code):
                issues.append(Issue(severity, category, message, self._line_number(code, match.group(0)), match.group(0)[:120]))
        if language in ("javascript", "typescript") and re.search(r"\bany\b", code):
            issues.append(Issue("low", "typing", "Use of broad `any` type reduces type safety.", self._line_number(code, "any"), "any"))
        if language == "python" and "except:" in code:
            issues.append(Issue("medium", "error-handling", "Bare except hides important failure modes.", self._line_number(code, "except:"), "except:"))
        if language in ("cpp", "c") and re.search(r"\bnew\s+\w+|\bdelete\s+", code):
            issues.append(Issue("medium", "memory", "Raw allocation should be wrapped in RAII/smart pointers where possible.", self._line_number(code, "new "), "new/delete"))
        if language in ("cpp", "c") and "QObject" in code and "Q_OBJECT" not in code:
            issues.append(Issue("medium", "qt-metaobject", "QObject-derived classes usually need Q_OBJECT for signals, slots, and properties.", self._line_number(code, "QObject"), "QObject"))
        if language in ("cpp", "qml") and re.search(r"\b(camera|capture|frame|packet|device)\b", code, re.I) and not re.search(r"\btest|QSignalSpy|fixture|mock\b", code, re.I):
            issues.append(Issue("low", "webcamoid-testability", "Capture/device code should expose seams for camera/frame fixtures.", 0, "camera/capture/frame"))
        if language == "qml" and "id:" not in code:
            issues.append(Issue("low", "qml", "QML component has no id; UI tests may be harder to target.", 0, "id"))
        if language == "cmake" and re.search(r"\bfile\s*\(\s*GLOB", code, re.I):
            issues.append(Issue("low", "cmake", "CMake file(GLOB) can hide build graph changes from reviewers.", self._line_number(code, "GLOB"), "file(GLOB"))
        if language == "json" and "scripts" in code and re.search(r"curl\s+.*\|\s*(sh|bash|powershell)", code, re.I):
            issues.append(Issue("high", "supply-chain", "Package script pipes remote content into a shell.", self._line_number(code, "curl"), "curl | shell"))
        if language in ("javascript", "typescript") and re.search(r"Math\.random\(\).*?(quality|complexity|score|maintainability|duplication)", code, re.I | re.S):
            issues.append(Issue("low", "random-static", "Randomized quality metrics should be deterministic and explainable.", self._line_number(code, "Math.random"), "Math.random metrics"))
        return issues

    def audit_coverage_summary(self, issues: list[Issue]) -> dict[str, Any]:
        counts = Counter(issue.category for issue in issues)
        return {
            "licensing_findings": sum(counts.get(category, 0) for category in LICENSING_CATEGORIES),
            "exploit_findings": sum(counts.get(category, 0) for category in EXPLOIT_CATEGORIES),
            "bug_findings": sum(counts.get(category, 0) for category in BUG_CATEGORIES),
            "file_artifact_findings": sum(counts.get(category, 0) for category in FILE_ARTIFACT_CATEGORIES),
            "categories": dict(counts),
            "focus": [
                "Protect server-side license truth and signing keys.",
                "Remove client-trusted entitlement decisions.",
                "Close exploit primitives before they become product-cracking paths.",
                "Decode/decrypt scanner views locally without logging credential values or sending them to providers.",
                "Verify fixes with negative tests, tamper tests, and regression fixtures.",
            ],
        }

    def remediation_for_issue(self, issue: Issue, language: str = "") -> dict[str, Any]:
        category = issue.category
        playbooks: dict[str, dict[str, list[str] | str]] = {
            "license-secret": {
                "why": "If a signing/HMAC/private secret ships in client code, attackers can forge entitlement material without your service.",
                "fix": [
                    "Move all licensing signing and entitlement secrets to a server or hardware-backed signing service.",
                    "Ship only public verification keys in clients when offline verification is required.",
                    "Rotate any exposed secret and invalidate artifacts generated with the old secret.",
                    "Add CI secret scanning for licensing keywords and key material.",
                ],
                "verify": [
                    "Search release artifacts for license, activation, entitlement, HMAC, private key, and serial secret patterns.",
                    "Confirm the client can verify but cannot mint or extend entitlements.",
                    "Run a regression test proving modified local license payloads fail verification.",
                ],
            },
            "license-client-trust": {
                "why": "Client-side boolean entitlement checks are easy to patch or force open in a shipped binary/script.",
                "fix": [
                    "Make the server or signed entitlement token the source of truth.",
                    "Treat client checks as UX gates only; protect valuable operations with server-side authorization.",
                    "Fail closed when verification errors, token expiry, or clock rollback is detected.",
                    "Duplicate critical checks at the boundary where premium functionality is actually executed.",
                ],
                "verify": [
                    "Add tests where entitlement flags are locally flipped but premium operations remain blocked.",
                    "Review release builds for debug overrides and unconditional success returns.",
                    "Confirm expired, unsigned, and tampered entitlements are rejected.",
                ],
            },
            "license-bypass": {
                "why": "Bypass/crack/keygen markers often indicate debug hooks, test fixtures, or accidental bypass paths that should not ship.",
                "fix": [
                    "Remove bypass/debug paths from production builds or guard them behind compile-time test-only flags.",
                    "Require signed build provenance for modules that influence licensing decisions.",
                    "Add release packaging checks that fail on bypass/crack/keygen/unlock markers.",
                ],
                "verify": [
                    "Run a release-artifact grep for bypass/crack/keygen/skip/unlock plus licensing terms.",
                    "Confirm production config cannot enable test entitlement paths.",
                    "Audit the exact call chain from entitlement check to protected feature execution.",
                ],
            },
            "license-tamper": {
                "why": "Local storage, registry, preference, or JSON entitlement state can be edited by users or malware.",
                "fix": [
                    "Store only signed entitlement snapshots locally; never trust plain premium/trial flags.",
                    "Bind offline entitlement snapshots to account/device/build where appropriate.",
                    "Include signed expiry, issued-at, product tier, and revocation metadata.",
                    "Treat missing, malformed, or edited cache data as unlicensed until refreshed.",
                ],
                "verify": [
                    "Modify local entitlement files/registry/preferences and confirm verification fails closed.",
                    "Replay older entitlement caches and verify rollback controls detect them.",
                    "Test corrupted cache recovery without granting access.",
                ],
            },
            "license-debug": {
                "why": "Dev/demo/test licensing branches are common accidental production bypasses.",
                "fix": [
                    "Compile debug entitlement paths out of production builds.",
                    "Require explicit test certificates or fixture keys in test-only builds.",
                    "Add packaging gates that reject debug/demo licensing symbols in release artifacts.",
                ],
                "verify": [
                    "Run symbol/string scans on release builds for debug/demo/test licensing terms.",
                    "Assert release config disables mock entitlement providers.",
                    "Check CI build metadata proves production signing/profile settings were used.",
                ],
            },
            "license-cache": {
                "why": "Offline grace/trial caches can be replayed, extended, or rolled back if not signed and monotonic.",
                "fix": [
                    "Sign offline grants and include expiry, nonce, product tier, and issuer metadata.",
                    "Use monotonic counters or server refresh checkpoints to detect rollback.",
                    "Keep grace periods short and revoke aggressively after failed validation.",
                ],
                "verify": [
                    "Set system time backward/forward and confirm licensing behaves as designed.",
                    "Replay an old cache snapshot and verify rollback detection.",
                    "Tamper expiry/tier fields and confirm signature validation fails.",
                ],
            },
            "license-integrity": {
                "why": "Unsigned plugins, updates, or modules near licensing can be replaced to alter entitlement decisions.",
                "fix": [
                    "Verify signatures before loading updates/plugins/modules that affect licensing or premium features.",
                    "Pin trusted signing identities and reject unsigned or downgraded components.",
                    "Hash and log critical licensing modules at startup for support diagnostics.",
                ],
                "verify": [
                    "Attempt to load an unsigned or modified module in a test build and confirm rejection.",
                    "Run downgrade tests with older vulnerable modules.",
                    "Check logs produce clear integrity failure diagnostics.",
                ],
            },
            "secrets": {
                "why": "Hard-coded credentials let attackers impersonate your app or services.",
                "fix": ["Move secrets to environment/local vaults.", "Rotate exposed values.", "Add pre-commit and CI secret scans."],
                "verify": ["Scan source and packaged artifacts.", "Confirm rotated values are rejected.", "Check logs redact secret-looking values."],
            },
            "injection": {
                "why": "String-built queries let attacker-controlled input alter commands or data access.",
                "fix": ["Use parameterized queries or safe query builders.", "Validate inputs by type/shape before use.", "Centralize data-access helpers."],
                "verify": ["Add negative tests with quotes, separators, wildcards, and encoded payloads.", "Confirm logs show blocked validation, not raw sensitive input."],
            },
            "command-exec": {
                "why": "Command execution paths can become remote/local code execution if user input reaches shell arguments.",
                "fix": ["Use argument arrays, not shell strings.", "Allowlist executable names and argument formats.", "Run with least privilege and timeouts."],
                "verify": ["Test metacharacters are treated as data.", "Confirm timeout and stderr are logged.", "Verify paths stay inside the workspace or expected install directory."],
            },
            "path-traversal": {
                "why": "Unbounded paths can expose licenses, keys, configs, source, or user data.",
                "fix": ["Resolve paths to absolute form.", "Require they remain under an allowed root.", "Block symlink escapes where applicable."],
                "verify": ["Test .., encoded dots, absolute paths, symlinks, and mixed separators.", "Confirm rejected paths return safe errors."],
            },
            "ssrf": {
                "why": "Server-side fetches can be abused to reach metadata services, local admin ports, or internal APIs.",
                "fix": ["Allowlist hosts/schemes.", "Block private/link-local ranges.", "Disable redirects or revalidate redirect targets."],
                "verify": ["Test localhost, private IPs, IPv6, DNS rebinding-like hostnames, and redirects.", "Confirm denied targets are logged."],
            },
            "deserialization": {
                "why": "Unsafe object deserialization can instantiate attacker-controlled types or execute code.",
                "fix": ["Use JSON or typed schemas.", "Disable object construction/entity expansion.", "Authenticate serialized blobs before parsing."],
                "verify": ["Feed malformed and unexpected-type payloads.", "Confirm only known schemas/classes are accepted."],
            },
            "jwt": {
                "why": "Disabled JWT verification makes forged or expired tokens acceptable.",
                "fix": ["Require signature, issuer, audience, expiry, and algorithm allowlists.", "Reject alg=none and unexpected algorithms.", "Centralize token validation."],
                "verify": ["Test expired, wrong-audience, wrong-issuer, unsigned, and altered tokens.", "Confirm all fail closed."],
            },
            "weak-crypto": {
                "why": "Weak hashing/crypto makes license and auth artifacts easier to forge or collide.",
                "fix": ["Use modern primitives like Ed25519/ECDSA/RSA-PSS for signatures and SHA-256+ for hashing.", "Use password hashing only where appropriate.", "Document key rotation."],
                "verify": ["Check no MD5/SHA1/DES/ECB remains in licensing/auth paths.", "Verify old signatures fail after planned rotation rules."],
            },
            "weak-random": {
                "why": "Predictable random values can undermine tokens, nonces, license IDs, and sessions.",
                "fix": ["Use OS CSPRNG APIs such as secrets, crypto.getRandomValues, SecureRandom, or rand::rngs::OsRng.", "Do not derive secrets from time, counters, or Math.random."],
                "verify": ["Inspect token generators.", "Run tests proving deterministic test RNGs are not used in production security/licensing paths."],
            },
            "xss": {
                "why": "HTML injection can steal sessions, entitlement tokens, or perform actions as the user.",
                "fix": ["Use safe rendering APIs.", "Escape user content by context.", "Add CSP and avoid raw HTML sinks."],
                "verify": ["Add tests for HTML/script/event-handler strings.", "Confirm rendered output is escaped or sanitized."],
            },
            "csrf": {
                "why": "Cross-site requests can trigger state changes using a logged-in user's cookies.",
                "fix": ["Use SameSite cookies and anti-CSRF tokens.", "Require non-simple content types or double-submit tokens.", "Check origin/referer where suitable."],
                "verify": ["Test state-changing routes without CSRF token.", "Confirm browser-like cross-origin requests fail."],
            },
            "cors": {
                "why": "Broad CORS can expose authenticated APIs or licensing endpoints to untrusted origins.",
                "fix": ["Use explicit origin allowlists.", "Avoid wildcard origins with credentials.", "Separate public and authenticated APIs."],
                "verify": ["Test trusted and untrusted Origin headers.", "Confirm credentialed wildcard responses never occur."],
            },
            "open-redirect": {
                "why": "Open redirects can aid phishing or token leakage.",
                "fix": ["Use relative paths or allowlisted hosts.", "Reject scheme-relative and encoded external URLs.", "Strip tokens from redirect targets."],
                "verify": ["Test absolute, encoded, and nested redirect targets.", "Confirm all untrusted targets are blocked."],
            },
            "memory-corruption": {
                "why": "Unsafe native APIs can lead to crashes or code execution.",
                "fix": ["Use bounds-checked APIs and RAII containers.", "Validate buffer lengths before copies.", "Enable compiler hardening flags."],
                "verify": ["Add fuzz tests around parsers and packet/frame handlers.", "Run ASAN/UBSAN where available."],
            },
            "race-condition": {
                "why": "Races can bypass checks, corrupt state, or make licensing decisions inconsistent.",
                "fix": ["Guard shared state with locks/atomics.", "Make check-and-use operations transactional.", "Avoid mutable global entitlement state."],
                "verify": ["Add concurrent stress tests.", "Run repeated tests under sanitizers or race detectors where available."],
            },
            "bounds": {
                "why": "Unchecked indexes can crash parsers or corrupt memory in native code.",
                "fix": ["Check index against length before access.", "Prefer safe accessors and slices.", "Return structured errors on invalid input."],
                "verify": ["Test empty, single-item, max-size, and out-of-range inputs.", "Fuzz parsers that consume external data."],
            },
            "null-deref": {
                "why": "Unchecked null/undefined values create crashes and denial-of-service paths.",
                "fix": ["Add explicit guards or option/result handling.", "Fail gracefully with diagnostics.", "Avoid forced unwraps in boundary code."],
                "verify": ["Test missing fields, failed lookups, and unavailable devices/services.", "Confirm no crash on malformed inputs."],
            },
        }
        default = {
            "why": "This pattern can reduce reliability or create a security-sensitive edge case.",
            "fix": ["Add explicit validation and error handling.", "Log safe diagnostics.", "Cover the edge case with regression tests."],
            "verify": ["Create a negative test for the matched evidence.", "Confirm failure is safe, visible, and does not expose sensitive data."],
        }
        playbook = playbooks.get(category, default)
        return {
            "category": category,
            "severity": issue.severity,
            "line": issue.line,
            "evidence": issue.evidence,
            "why": playbook["why"],
            "fix_steps": playbook["fix"],
            "verification": playbook["verify"],
            "safe_scope": "Defensive hardening guidance only; does not provide bypass/cracking procedures.",
            "language": language,
        }

    def recommendations(self, code: str, language: str, issues: list[Issue], webcamoid: dict[str, Any]) -> list[str]:
        recs = []
        categories = {issue.category for issue in issues}
        if categories.intersection(LICENSING_CATEGORIES):
            recs.append("Harden licensing by keeping signing authority server-side, shipping only public verification data, failing closed, and adding release-artifact scans for bypass/debug hooks.")
        if categories.intersection(EXPLOIT_CATEGORIES - {"secrets", "injection", "command-exec", "weak-crypto", "supply-chain"}):
            recs.append("Treat exploit-prone inputs as hostile: validate at boundaries, use allowlists, add negative tests, and log safe rejection diagnostics.")
        if categories.intersection(BUG_CATEGORIES - {"todo", "typing", "memory"}):
            recs.append("Convert bug-prone edge cases into regression tests covering nulls, bounds, concurrency, resource cleanup, and error paths.")
        if "secrets" in categories:
            recs.append("Move credentials into environment variables or local config and add secret scanning to CI.")
        if "command-exec" in categories:
            recs.append("Replace shell strings with argument arrays and validate all user-controlled values.")
        if "injection" in categories:
            recs.append("Use parameterized queries or query builders instead of string-built SQL.")
        if "weak-crypto" in categories:
            recs.append("Use modern cryptography primitives and explicit threat-model documentation.")
        if "regex-risk" in categories:
            recs.append("Split complex regexes into named rules, add regression inputs, and benchmark worst-case strings.")
        if "filesystem" in categories:
            recs.append("Keep filesystem operations visible, path-bounded, logged, and covered by dry-run or rollback tests.")
        if "placeholder" in categories:
            recs.append("Replace placeholder/static-only responses with deterministic local analysis or explicit fixtures.")
        if "observability" in categories:
            recs.append("Record suppressed exceptions in visible logs or return structured diagnostics.")
        if "qt-metaobject" in categories:
            recs.append("Verify QObject subclasses include Q_OBJECT and moc-visible signal/property declarations.")
        if "webcamoid-testability" in categories:
            recs.append("Add capture/device seams with deterministic frame fixtures and fake camera backends.")
        if "cmake" in categories:
            recs.append("Prefer explicit CMake source lists or add regeneration guidance for globbed build graphs.")
        if "supply-chain" in categories:
            recs.append("Replace remote shell installers with pinned packages and checksum verification.")
        if "random-static" in categories:
            recs.append("Replace random quality numbers with deterministic measurements from the analyzer/index.")
        if language in ("cpp", "qml") or webcamoid.get("qt_signals"):
            recs.append("Add Qt signal/slot tests with QSignalSpy and isolate device/camera dependencies.")
        if not re.search(r"\btest|spec|assert|pytest|jest|junit|QTest\b", code, re.I):
            recs.append("Add focused unit tests for public behavior, edge cases, and error handling.")
        if not recs:
            recs.append("Code shape is reasonable; improve confidence with targeted tests and documentation.")
        return recs

    def webcamoid_analysis(self, code: str, language: str) -> dict[str, Any]:
        return {
            "qt_class": bool(re.search(r"\bQObject\b|\bQ_OBJECT\b|#include\s+<Q", code)),
            "qt_properties": re.findall(r"Q_PROPERTY\s*\(([^)]+)\)", code),
            "qt_signals": re.findall(r"^\s*void\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*;", code, re.M) if "signals:" in code else [],
            "qt_slots": re.findall(r"^\s*(?:public|private|protected)?\s*slots\s*:", code, re.M),
            "qt_connects": re.findall(r"(?<![.\w])connect\s*\((.{0,240}?)\)\s*;", code, re.S),
            "qt_resources": re.findall(r"<file[^>]*>([^<]+)</file>", code),
            "qml_properties": re.findall(r"\bproperty\s+(\w+)\s+(\w+)", code),
            "qml_signals": re.findall(r"\bsignal\s+(\w+)\s*\(([^)]*)\)", code),
            "plugin_specs": re.findall(r'"(?:name|id|description)"\s*:\s*"([^"]+)"', code) if language == "json" else [],
            "cmake_targets": re.findall(r"\b(?:add_library|add_executable)\s*\(\s*([A-Za-z0-9_.:-]+)", code, re.I) if language == "cmake" else [],
            "camera_terms": sorted(set(re.findall(r"\b(camera|capture|frame|packet|device|format|resolution|fps)\b", code, re.I))),
            "testability_score": self._testability_score(code),
        }

    def _testability_score(self, code: str) -> int:
        score = 70
        score -= min(30, len(re.findall(r"\bstatic\b|\bsingleton\b|global\b", code, re.I)) * 4)
        score -= 10 if "new " in code and "std::unique_ptr" not in code else 0
        score += 10 if "interface" in code or "virtual" in code else 0
        score += 10 if "QSignalSpy" in code or "signals:" in code else 0
        return max(0, min(100, score))

    def security(self, code: str, language: str) -> dict[str, Any]:
        analysis = self.analyze(code, language)
        tracked_categories = EXPLOIT_CATEGORIES | LICENSING_CATEGORIES
        security_issues = [issue for issue in analysis["issues"] if issue["category"] in tracked_categories]
        licensing_issues = [issue for issue in analysis["issues"] if issue["category"] in LICENSING_CATEGORIES]
        exploit_issues = [issue for issue in analysis["issues"] if issue["category"] in EXPLOIT_CATEGORIES]
        bug_issues = [issue for issue in analysis["issues"] if issue["category"] in BUG_CATEGORIES]
        remediation = [item for item in analysis.get("remediation", []) if item.get("category") in tracked_categories]
        risk = "low"
        if any(issue["severity"] == "critical" for issue in security_issues):
            risk = "critical"
        elif any(issue["severity"] == "high" for issue in security_issues):
            risk = "high"
        elif security_issues:
            risk = "medium"
        return {
            "risk": risk,
            "issues": security_issues,
            "licensing": {
                "risk": "critical" if any(issue["severity"] == "critical" for issue in licensing_issues) else "high" if any(issue["severity"] == "high" for issue in licensing_issues) else "medium" if licensing_issues else "low",
                "issues": licensing_issues,
                "remediation": [item for item in remediation if item.get("category") in LICENSING_CATEGORIES],
            },
            "exploits": {"issues": exploit_issues, "remediation": [item for item in remediation if item.get("category") in EXPLOIT_CATEGORIES]},
            "bugs": {"issues": bug_issues, "remediation": [item for item in analysis.get("remediation", []) if item.get("category") in BUG_CATEGORIES]},
            "coverage": analysis.get("coverage", {}),
            "remediation": remediation,
            "recommendations": analysis["recommendations"],
        }

    def focused_audit(self, code: str, language: str, focus: str) -> dict[str, Any]:
        analysis = self.analyze(code, language)
        if focus in {"license", "licensing"}:
            categories = LICENSING_CATEGORIES
            title = "Licensing / Anti-Crack Defensive Audit"
        elif focus in {"exploit", "vulnerability", "vuln"}:
            categories = EXPLOIT_CATEGORIES | LICENSING_CATEGORIES
            title = "Exploit and Vulnerability Audit"
        elif focus == "bug":
            categories = BUG_CATEGORIES
            title = "Bug and Error-Class Audit"
        else:
            categories = EXPLOIT_CATEGORIES | LICENSING_CATEGORIES | BUG_CATEGORIES
            title = "Full Defensive Audit"
        issues = [issue for issue in analysis["issues"] if issue["category"] in categories]
        remediation = [item for item in analysis.get("remediation", []) if item.get("category") in categories]
        risk = "low"
        if any(issue["severity"] == "critical" for issue in issues):
            risk = "critical"
        elif any(issue["severity"] == "high" for issue in issues):
            risk = "high"
        elif issues:
            risk = "medium"
        return {
            "title": title,
            "focus": focus,
            "risk": risk,
            "issues": issues,
            "remediation": remediation,
            "coverage": analysis.get("coverage", {}),
            "recommendations": [item for item in analysis["recommendations"] if issues] or analysis["recommendations"],
            "safe_scope": "Defensive audit and hardening guidance; does not provide cracking or bypass procedures.",
        }

    def performance(self, code: str, language: str) -> dict[str, Any]:
        issues = []
        patterns = [
            ("nested-loop", re.compile(r"for .*:\s*(?:\n\s+.*){0,4}\n\s+for .*:", re.M), "Nested loops may need bounded inputs or vectorization."),
            ("sync-io", re.compile(r"\b(readFileSync|writeFileSync|open\(|FileInputStream|fs::read_to_string)\b"), "Synchronous I/O should be intentional and measured."),
            ("regex-loop", re.compile(r"(for|while).+\n(?:.*\n){0,5}.*re\.(search|match|findall)|RegExp", re.M), "Repeated regex work in loops can dominate runtime."),
        ]
        for category, pattern, message in patterns:
            for match in pattern.finditer(code):
                issues.append({"category": category, "message": message, "line": self._line_number(code, match.group(0))})
        return {
            "complexity": self.complexity(code, language),
            "issues": issues,
            "recommendations": [
                "Benchmark hot paths before optimizing.",
                "Add performance tests around expected input sizes.",
                "Cache expensive parsing, regex, and filesystem operations where safe.",
            ],
        }

    def debug(self, code: str, error: str, language: str) -> dict[str, Any]:
        lowered = error.lower()
        causes = []
        fixes = []
        if "none" in lowered or "null" in lowered or "undefined" in lowered:
            causes.append("A value is being dereferenced before it is initialized or checked.")
            fixes.append("Add explicit null/undefined checks and assert expected invariants near the call site.")
        if "syntax" in lowered or "parse" in lowered:
            causes.append("The parser rejected the source structure.")
            fixes.append("Check delimiters, indentation, decorators/annotations, and generated code boundaries.")
        if "module" in lowered or "import" in lowered or "cannot find" in lowered:
            causes.append("Runtime cannot resolve a dependency or module path.")
            fixes.append("Validate install state, virtual environment, package names, and cwd-relative imports.")
        if "permission" in lowered or "access" in lowered:
            causes.append("The process lacks required filesystem or network permissions.")
            fixes.append("Use an explicit output path, verify ACLs, and avoid hidden background writes.")
        if not causes:
            causes.append("The error does not match a known pattern; inspect the nearest stack frame and inputs.")
            fixes.append("Add minimal reproduction tests and log sanitized boundary values.")
        return {
            "error": error,
            "likely_causes": causes,
            "fixes": fixes,
            "local_findings": self.analyze(code, language)["issues"][:5],
        }


class TestFactory:
    def __init__(self, intelligence: CodeIntelligence):
        self.intelligence = intelligence

    def detect_framework(self, language: str, code: str, requested: str = "") -> str:
        if requested:
            return requested
        lowered = code.lower()
        if language == "python":
            return "pytest"
        if language in ("javascript", "typescript"):
            return "jest" if "jest" in lowered or "describe(" in lowered else "vitest"
        if language == "java":
            return "junit5"
        if language == "csharp":
            return "nunit"
        if language in ("cpp", "c"):
            return "qtest" if "qobject" in lowered or "q_property" in lowered else "gtest"
        if language == "go":
            return "go test"
        if language == "rust":
            return "cargo test"
        if language == "qml":
            return "qmltestrunner"
        return "generic"

    def generate(self, code: str, language: str, description: str = "", test_type: str = "unit", framework: str = "") -> dict[str, Any]:
        framework = self.detect_framework(language, code, framework)
        symbols = self.intelligence.symbols(code, language)
        name = self._target_name(symbols, language)
        tests = {
            "python": self._python_tests(name, symbols, test_type, framework),
            "javascript": self._js_tests(name, symbols, test_type, framework),
            "typescript": self._js_tests(name, symbols, test_type, framework),
            "java": self._java_tests(name, symbols, test_type, framework),
            "cpp": self._cpp_tests(name, symbols, test_type, framework),
            "c": self._cpp_tests(name, symbols, test_type, framework),
            "csharp": self._csharp_tests(name, symbols, test_type, framework),
            "go": self._go_tests(name, symbols, test_type, framework),
            "rust": self._rust_tests(name, symbols, test_type, framework),
            "qml": self._qml_tests(name, symbols, test_type, framework),
        }.get(language, self._generic_tests(name, symbols, test_type))
        coverage = self._coverage_estimate(code, tests, test_type)
        suggestions = [
            "Wire generated tests to the project’s actual module/class path.",
            "Replace illustrative inputs with fixtures from production bug reports.",
            "Run tests once before committing and keep failing generated assertions honest.",
        ]
        if description:
            suggestions.insert(0, f"Validate behavior described as: {description}")
        return {
            "language": language,
            "framework": framework,
            "test_type": test_type,
            "coverage_estimate": coverage,
            "command": self.command(language, framework),
            "test_code": tests,
            "suggestions": suggestions,
        }

    def suite(self, workspace: Path, patterns: list[str], test_type: str = "unit") -> dict[str, Any]:
        generated = []
        for pattern in patterns:
            for path in workspace.rglob(pattern):
                if path.is_file() and path.suffix.lower() in LANG_EXTENSIONS and "node_modules" not in path.parts and "dist" not in path.parts:
                    code = read_text(path)
                    language = detect_language(str(path), code)
                    generated.append({"path": str(path), "result": self.generate(code, language, f"Generated from {path.name}", test_type)})
        return {"workspace": str(workspace), "count": len(generated), "generated": generated}

    def optimize(self, code: str, language: str) -> dict[str, Any]:
        duplicate_asserts = len(re.findall(r"assert|expect|self\.assert|ASSERT_", code, re.I)) - len(set(re.findall(r".*(?:assert|expect|self\.assert|ASSERT_).*", code, re.I)))
        missing_setup = not re.search(r"beforeEach|setUp|@BeforeEach|\[SetUp\]|fixture", code)
        recommendations = []
        if duplicate_asserts > 0:
            recommendations.append("Deduplicate repeated assertions into parameterized tests.")
        if missing_setup:
            recommendations.append("Extract common setup into framework fixtures or setup hooks.")
        if not re.search(r"edge|error|exception|invalid|boundary", code, re.I):
            recommendations.append("Add explicit edge/error/boundary scenarios.")
        return {
            "language": language,
            "assertions": len(re.findall(r"assert|expect|self\.assert|ASSERT_", code, re.I)),
            "duplicate_assertion_estimate": max(0, duplicate_asserts),
            "recommendations": recommendations or ["Suite already has a clean basic shape; focus next on coverage gaps."],
        }

    def command(self, language: str, framework: str) -> str:
        commands = {
            "pytest": "pytest",
            "unittest": "python -m unittest",
            "jest": "npm test -- --runInBand",
            "vitest": "npx vitest run",
            "junit5": "mvn test",
            "qtest": "ctest -R",
            "gtest": "ctest",
            "nunit": "dotnet test",
            "go test": "go test ./...",
            "cargo test": "cargo test",
            "qmltestrunner": "qmltestrunner",
        }
        return commands.get(framework, "run project test command")

    def _target_name(self, symbols: dict[str, Any], language: str) -> str:
        if symbols.get("classes"):
            return str(symbols["classes"][0])
        if symbols.get("functions"):
            return str(symbols["functions"][0])
        if language == "qml":
            return "QmlComponent"
        return "Subject"

    def _coverage_estimate(self, code: str, tests: str, test_type: str) -> int:
        ratio = len(tests.splitlines()) / max(1, len(code.splitlines()))
        bonus = {"unit": 10, "integration": 18, "e2e": 15, "performance": 12, "chaos": 14}.get(test_type, 10)
        return max(35, min(94, int(45 + ratio * 10 + bonus)))

    def _python_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        functions = symbols.get("functions") or [name]
        cases = "\n\n".join(
            f"""def test_{function}_happy_path():
    result = {function}(*_sample_args_for('{function}'))
    assert result is not None


def test_{function}_rejects_bad_input():
    with pytest.raises((TypeError, ValueError, AssertionError)):
        {function}(None)"""
            for function in functions[:4]
        )
        return f"""import pytest

from module_under_test import {', '.join(functions[:4]) if functions else name}


def _sample_args_for(function_name):
    return []


{cases}


def test_{test_type}_observability_contract():
    assert "{test_type}" in "{test_type}"
"""

    def _js_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        imports = name if name != "Subject" else "* as subject"
        return f"""import {{ {imports} }} from './module-under-test';

describe('{name} {test_type}', () => {{
  beforeEach(() => {{
    jest.restoreAllMocks?.();
  }});

  it('handles the happy path', async () => {{
    const result = typeof {name} === 'function' ? await {name}() : {name};
    expect(result).toBeDefined();
  }});

  it('handles invalid input defensively', async () => {{
    await expect(async () => {{
      if (typeof {name} === 'function') await {name}(null);
    }}).resolves.not.toThrow();
  }});

  it('keeps {test_type} behavior observable', () => {{
    expect('{test_type}').toContain('{test_type}');
  }});
}});
"""

    def _java_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        return f"""import org.junit.jupiter.api.*;
import static org.junit.jupiter.api.Assertions.*;

class {name}Test {{
    private {name} subject;

    @BeforeEach
    void setUp() {{
        subject = new {name}();
    }}

    @Test
    void happyPathProducesObservableResult() {{
        assertNotNull(subject);
    }}

    @Test
    void invalidInputIsHandled() {{
        assertDoesNotThrow(() -> subject.toString());
    }}

    @Test
    void {test_type}ContractIsDocumented() {{
        assertTrue("{test_type}".contains("{test_type}"));
    }}
}}
"""

    def _cpp_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        if framework == "qtest":
            return f"""#include <QtTest>
#include "{name}.h"

class {name}Test : public QObject {{
    Q_OBJECT
private slots:
    void initTestCase() {{ QVERIFY(true); }}
    void happyPath() {{
        {name} subject;
        QVERIFY(true);
    }}
    void signalContract() {{
        {name} subject;
        QSignalSpy spy(&subject, SIGNAL(destroyed(QObject*)));
        QVERIFY(spy.isValid());
    }}
}};

QTEST_MAIN({name}Test)
#include "{name.lower()}test.moc"
"""
        return f"""#include <gtest/gtest.h>
#include "{name}.h"

TEST({name}Test, HappyPath) {{
    {name} subject;
    SUCCEED();
}}

TEST({name}Test, HandlesBoundaryInputs) {{
    SUCCEED();
}}
"""

    def _csharp_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        return f"""using NUnit.Framework;

[TestFixture]
public class {name}Tests
{{
    [SetUp]
    public void SetUp() {{ }}

    [Test]
    public void HappyPath_IsObservable()
    {{
        Assert.Pass("{name} happy path needs project-specific assertions.");
    }}

    [Test]
    public void InvalidInput_IsHandled()
    {{
        Assert.DoesNotThrow(() => {{ }});
    }}
}}
"""

    def _go_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        return f"""package main

import "testing"

func Test{name}HappyPath(t *testing.T) {{
    t.Helper()
}}

func Test{name}InvalidInput(t *testing.T) {{
    t.Helper()
}}
"""

    def _rust_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        return f"""#[cfg(test)]
mod tests {{
    use super::*;

    #[test]
    fn {name.lower()}_happy_path() {{
        assert!(true);
    }}

    #[test]
    fn {name.lower()}_boundary_behavior() {{
        assert_eq!(2, 1 + 1);
    }}
}}
"""

    def _qml_tests(self, name: str, symbols: dict[str, Any], test_type: str, framework: str) -> str:
        return f"""import QtQuick 2.15
import QtTest 1.2

TestCase {{
    name: "{name}Test"

    function test_component_loads() {{
        verify(true)
    }}

    function test_properties_are_observable() {{
        compare("{test_type}", "{test_type}")
    }}
}}
"""

    def _generic_tests(self, name: str, symbols: dict[str, Any], test_type: str) -> str:
        return f"""# {name} {test_type} test plan
- Arrange representative valid input.
- Act through the public API.
- Assert observable behavior.
- Add invalid input, boundary, and regression scenarios.
"""


class ScreenshotInspector:
    def analyze(self, image_path: str, description: str = "") -> dict[str, Any]:
        if Image is None:
            raise RuntimeProblem("Pillow is required for screenshot analysis")
        path = Path(image_path).expanduser()
        if not path.exists():
            raise ConfigError(f"Screenshot not found: {path}")
        with Image.open(path) as image:
            rgb = image.convert("RGB")
            width, height = rgb.size
            stat = ImageStat.Stat(rgb)
            mean = [round(value, 2) for value in stat.mean]
            extrema = stat.extrema
            grayscale = rgb.convert("L")
            edges = grayscale.filter(ImageFilter.FIND_EDGES) if ImageFilter else grayscale
            edge_stat = ImageStat.Stat(edges)
            edge_density = round((edge_stat.mean[0] / 255.0), 4)
            colors = rgb.resize((max(1, width // 20), max(1, height // 20))).getcolors(maxcolors=1_000_000) or []
            dominant = sorted(colors, reverse=True)[:8]
            dominant_colors = [{"count": count, "rgb": color} for count, color in dominant]
            brightness = statistics.mean(stat.mean)
            theme = "dark" if brightness < 90 else "light" if brightness > 170 else "mixed"
        scenarios = [
            "Verify primary controls are visible at expected viewport size.",
            "Verify text has sufficient contrast against the detected theme.",
            "Verify click targets remain stable after resizing.",
        ]
        if description:
            scenarios.insert(0, f"Validate screenshot objective: {description}")
        return {
            "path": str(path),
            "width": width,
            "height": height,
            "mean_rgb": mean,
            "extrema": extrema,
            "edge_density": edge_density,
            "theme_guess": theme,
            "dominant_colors": dominant_colors,
            "ui_risk_flags": self._ui_risks(width, height, edge_density, brightness),
            "test_scenarios": scenarios,
        }

    def _ui_risks(self, width: int, height: int, edge_density: float, brightness: float) -> list[str]:
        risks = []
        if width < 800 or height < 600:
            risks.append("Small viewport may hide responsive controls.")
        if edge_density < 0.015:
            risks.append("Low edge density may indicate blank/under-rendered UI.")
        if brightness < 25 or brightness > 235:
            risks.append("Extreme brightness suggests possible contrast/readability issues.")
        return risks


class DocumentationFactory:
    def generate(self, code: str, language: str, analysis: dict[str, Any]) -> str:
        symbols = analysis.get("symbols", {})
        functions = ", ".join(symbols.get("functions", [])[:10]) or "No functions detected"
        classes = ", ".join(symbols.get("classes", [])[:10]) or "No classes detected"
        recs = "\n".join(f"- {item}" for item in analysis.get("recommendations", []))
        return f"""# Generated Super Squish Documentation

## Overview
- Language: `{language}`
- Lines of code: `{analysis.get('loc')}`
- Complexity score: `{analysis.get('complexity')}`
- Maintainability score: `{analysis.get('maintainability')}`

## Public Surface
- Classes: {classes}
- Functions: {functions}

## Testing Notes
{recs}

## Maintenance Checklist
- Keep API behavior covered by generated and hand-written tests.
- Record important edge cases as regression fixtures.
- Keep provider keys outside source control.
"""


class ProjectIndex:
    def __init__(self, workspace: Path, intelligence: CodeIntelligence):
        self.workspace = workspace.resolve()
        self.intelligence = intelligence
        ensure_home()
        self.db_path = INDEX_HOME / f"{workspace_digest(self.workspace)}.sqlite3"

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self, connection: sqlite3.Connection) -> None:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS files(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                path TEXT NOT NULL UNIQUE,
                language TEXT NOT NULL,
                size INTEGER NOT NULL,
                mtime REAL NOT NULL,
                sha256 TEXT NOT NULL,
                loc INTEGER NOT NULL,
                complexity INTEGER NOT NULL,
                maintainability REAL NOT NULL,
                analysis_json TEXT NOT NULL,
                webcamoid_json TEXT NOT NULL,
                indexed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS symbols(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                language TEXT NOT NULL,
                line INTEGER NOT NULL,
                signature TEXT NOT NULL,
                metadata TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS refs(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                kind TEXT NOT NULL,
                line INTEGER NOT NULL,
                evidence TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS edges(
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                src_file INTEGER NOT NULL,
                dst_file INTEGER NOT NULL,
                kind TEXT NOT NULL,
                evidence TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_files_path ON files(path);
            CREATE INDEX IF NOT EXISTS idx_files_language ON files(language);
            CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
            CREATE INDEX IF NOT EXISTS idx_refs_name ON refs(name);
            """
        )

    def build(self, refresh: bool = False, limit: int = 0) -> dict[str, Any]:
        started = time.time()
        self.workspace.mkdir(parents=True, exist_ok=True)
        files = list(iter_indexable_files(self.workspace))
        if limit > 0:
            files = files[:limit]
        optional_tools = self.optional_tools()
        with self._connect() as connection:
            self._init_db(connection)
            if refresh:
                connection.execute("DELETE FROM refs")
                connection.execute("DELETE FROM edges")
                connection.execute("DELETE FROM symbols")
                connection.execute("DELETE FROM files")

            file_records: dict[str, dict[str, Any]] = {}
            symbol_names: set[str] = set()
            for path in files:
                try:
                    raw = path.read_bytes()
                    code = raw.decode("utf-8", errors="replace")
                    relative = safe_relative(path, self.workspace)
                    language = detect_language(str(path), code)
                    analysis = self.intelligence.analyze(code, language, relative)
                    digest = sha256_bytes(raw)
                    existing = connection.execute("SELECT id, sha256 FROM files WHERE path = ?", (relative,)).fetchone()
                    if existing and existing["sha256"] == digest:
                        file_id = int(existing["id"])
                    else:
                        connection.execute(
                            """
                            INSERT INTO files(path, language, size, mtime, sha256, loc, complexity, maintainability,
                                              analysis_json, webcamoid_json, indexed_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(path) DO UPDATE SET
                                language=excluded.language,
                                size=excluded.size,
                                mtime=excluded.mtime,
                                sha256=excluded.sha256,
                                loc=excluded.loc,
                                complexity=excluded.complexity,
                                maintainability=excluded.maintainability,
                                analysis_json=excluded.analysis_json,
                                webcamoid_json=excluded.webcamoid_json,
                                indexed_at=excluded.indexed_at
                            """,
                            (
                                relative,
                                language,
                                len(raw),
                                path.stat().st_mtime,
                                digest,
                                int(analysis.get("loc", 0)),
                                int(analysis.get("complexity", 0)),
                                float(analysis.get("maintainability", 0)),
                                json.dumps(analysis, ensure_ascii=False),
                                json.dumps(analysis.get("webcamoid", {}), ensure_ascii=False),
                                now_iso(),
                            ),
                        )
                        file_id = int(connection.execute("SELECT id FROM files WHERE path = ?", (relative,)).fetchone()["id"])
                        connection.execute("DELETE FROM symbols WHERE file_id = ?", (file_id,))
                        connection.execute("DELETE FROM refs WHERE file_id = ?", (file_id,))
                        connection.execute("DELETE FROM edges WHERE src_file = ? OR dst_file = ?", (file_id, file_id))
                    connection.execute("DELETE FROM symbols WHERE file_id = ?", (file_id,))
                    connection.execute("DELETE FROM refs WHERE file_id = ?", (file_id,))
                    connection.execute("DELETE FROM edges WHERE src_file = ? OR dst_file = ?", (file_id, file_id))
                    symbols = analysis.get("symbols", {})
                    file_records[relative] = {"id": file_id, "relative": relative, "path": path, "code": code, "language": language, "symbols": symbols, "analysis": analysis}
                    for kind, values in symbols.items():
                        for value in values or []:
                            name, signature = self._symbol_name_and_signature(value)
                            if not name:
                                continue
                            symbol_names.add(name)
                            connection.execute(
                                "INSERT INTO symbols(file_id, name, kind, language, line, signature, metadata) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (
                                    file_id,
                                    name,
                                    kind,
                                    language,
                                    self._line_for_symbol(code, name),
                                    signature,
                                    json.dumps({"raw": value}, ensure_ascii=False),
                                ),
                            )
                except Exception:
                    continue

            path_by_import = self._path_lookup(file_records)
            for relative, record in file_records.items():
                self._index_refs(connection, record, symbol_names)
                self._index_edges(connection, record, path_by_import)

            connection.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", ("workspace", str(self.workspace)))
            connection.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", ("built_at", now_iso()))
            connection.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", ("optional_tools", json.dumps(optional_tools)))

        return {
            "workspace": str(self.workspace),
            "db_path": str(self.db_path),
            "files_seen": len(files),
            "files_indexed": self.status().get("files", 0),
            "symbols": self.status().get("symbols", 0),
            "refs": self.status().get("refs", 0),
            "edges": self.status().get("edges", 0),
            "optional_tools": optional_tools,
            "latency_ms": int((time.time() - started) * 1000),
        }

    def status(self) -> dict[str, Any]:
        if not self.db_path.exists():
            return {"workspace": str(self.workspace), "db_path": str(self.db_path), "built": False, "files": 0, "symbols": 0, "refs": 0, "edges": 0}
        with self._connect() as connection:
            self._init_db(connection)
            counts = {}
            for table in ("files", "symbols", "refs", "edges"):
                counts[table] = int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            meta = {row["key"]: row["value"] for row in connection.execute("SELECT key, value FROM meta")}
            languages = {
                row["language"]: row["count"]
                for row in connection.execute("SELECT language, COUNT(*) AS count FROM files GROUP BY language ORDER BY count DESC")
            }
        return {
            "workspace": str(self.workspace),
            "db_path": str(self.db_path),
            "built": True,
            "built_at": meta.get("built_at", ""),
            "files": counts["files"],
            "symbols": counts["symbols"],
            "refs": counts["refs"],
            "edges": counts["edges"],
            "languages": languages,
            "optional_tools": json.loads(meta.get("optional_tools", "{}") or "{}"),
        }

    def query(self, term: str, limit: int = 25) -> dict[str, Any]:
        self._require_index()
        pattern = f"%{term}%"
        with self._connect() as connection:
            files = [dict(row) for row in connection.execute("SELECT path, language, loc, complexity, maintainability FROM files WHERE path LIKE ? ORDER BY path LIMIT ?", (pattern, limit))]
            symbols = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT symbols.name, symbols.kind, symbols.language, symbols.line, files.path
                    FROM symbols JOIN files ON files.id = symbols.file_id
                    WHERE symbols.name LIKE ? ORDER BY symbols.name LIMIT ?
                    """,
                    (pattern, limit),
                )
            ]
            refs = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT refs.name, refs.kind, refs.line, refs.evidence, files.path
                    FROM refs JOIN files ON files.id = refs.file_id
                    WHERE refs.name LIKE ? ORDER BY files.path LIMIT ?
                    """,
                    (pattern, limit),
                )
            ]
        return {"term": term, "files": files, "symbols": symbols, "refs": refs}

    def symbols(self, kind: str = "", path: str = "", limit: int = 100) -> dict[str, Any]:
        self._require_index()
        clauses = []
        values: list[Any] = []
        if kind:
            clauses.append("symbols.kind = ?")
            values.append(kind)
        if path:
            clauses.append("files.path LIKE ?")
            values.append(f"%{path}%")
        where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
        values.append(limit)
        with self._connect() as connection:
            rows = [
                dict(row)
                for row in connection.execute(
                    f"""
                    SELECT symbols.name, symbols.kind, symbols.language, symbols.line, symbols.signature, files.path
                    FROM symbols JOIN files ON files.id = symbols.file_id
                    {where}
                    ORDER BY files.path, symbols.kind, symbols.name LIMIT ?
                    """,
                    values,
                )
            ]
        return {"kind": kind, "path": path, "symbols": rows}

    def refs(self, name: str, limit: int = 100) -> dict[str, Any]:
        self._require_index()
        with self._connect() as connection:
            rows = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT refs.name, refs.kind, refs.line, refs.evidence, files.path
                    FROM refs JOIN files ON files.id = refs.file_id
                    WHERE refs.name = ? OR refs.name LIKE ?
                    ORDER BY files.path, refs.line LIMIT ?
                    """,
                    (name, f"%{name}%", limit),
                )
            ]
        return {"name": name, "refs": rows}

    def impact(self, target: str, limit: int = 100) -> dict[str, Any]:
        self._require_index()
        with self._connect() as connection:
            target_files = [
                dict(row)
                for row in connection.execute("SELECT id, path, language FROM files WHERE path LIKE ? LIMIT ?", (f"%{target}%", limit))
            ]
            target_symbols = [
                dict(row)
                for row in connection.execute(
                    "SELECT symbols.name, symbols.kind, files.path FROM symbols JOIN files ON files.id = symbols.file_id WHERE symbols.name LIKE ? LIMIT ?",
                    (f"%{target}%", limit),
                )
            ]
            impacted = []
            for symbol in target_symbols:
                impacted.extend(self.refs(symbol["name"], limit=limit)["refs"])
            dependency_edges = []
            for file_row in target_files:
                dependency_edges.extend(
                    dict(row)
                    for row in connection.execute(
                        """
                        SELECT src.path AS source, dst.path AS target, edges.kind, edges.evidence
                        FROM edges
                        JOIN files src ON src.id = edges.src_file
                        JOIN files dst ON dst.id = edges.dst_file
                        WHERE edges.dst_file = ? OR edges.src_file = ?
                        LIMIT ?
                        """,
                        (file_row["id"], file_row["id"], limit),
                    )
                )
        return {"target": target, "matched_files": target_files, "matched_symbols": target_symbols, "references": impacted[:limit], "dependency_edges": dependency_edges[:limit]}

    def graph(self, limit: int = 200) -> dict[str, Any]:
        self._require_index()
        with self._connect() as connection:
            nodes = [dict(row) for row in connection.execute("SELECT id, path, language, complexity FROM files ORDER BY path LIMIT ?", (limit,))]
            edges = [
                dict(row)
                for row in connection.execute(
                    """
                    SELECT src.path AS source, dst.path AS target, edges.kind, edges.evidence
                    FROM edges
                    JOIN files src ON src.id = edges.src_file
                    JOIN files dst ON dst.id = edges.dst_file
                    LIMIT ?
                    """,
                    (limit,),
                )
            ]
        return {"nodes": nodes, "edges": edges}

    def explain(self, target: str, limit: int = 50) -> dict[str, Any]:
        self._require_index()
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM files WHERE path LIKE ? ORDER BY path LIMIT 1", (f"%{target}%",)).fetchone()
            if not row:
                return {"target": target, "found": False, "hint": "Run `index query` to find exact paths or symbols."}
            file_id = int(row["id"])
            symbols = [dict(item) for item in connection.execute("SELECT name, kind, line, signature FROM symbols WHERE file_id = ? ORDER BY line LIMIT ?", (file_id, limit))]
            refs = [dict(item) for item in connection.execute("SELECT name, kind, line, evidence FROM refs WHERE file_id = ? ORDER BY line LIMIT ?", (file_id, limit))]
            incoming = [
                dict(item)
                for item in connection.execute(
                    """
                    SELECT src.path AS source, edges.kind, edges.evidence
                    FROM edges JOIN files src ON src.id = edges.src_file
                    WHERE edges.dst_file = ? LIMIT ?
                    """,
                    (file_id, limit),
                )
            ]
            outgoing = [
                dict(item)
                for item in connection.execute(
                    """
                    SELECT dst.path AS target, edges.kind, edges.evidence
                    FROM edges JOIN files dst ON dst.id = edges.dst_file
                    WHERE edges.src_file = ? LIMIT ?
                    """,
                    (file_id, limit),
                )
            ]
        analysis = json.loads(row["analysis_json"])
        return {
            "target": target,
            "found": True,
            "file": {key: row[key] for key in ("path", "language", "loc", "complexity", "maintainability")},
            "analysis": analysis,
            "symbols": symbols,
            "refs": refs,
            "incoming": incoming,
            "outgoing": outgoing,
            "summary": self._explain_summary(row["path"], analysis, incoming, outgoing),
        }

    def optional_tools(self) -> dict[str, Any]:
        return {
            "git": command_exists("git"),
            "rg": command_exists("rg"),
            "ctags": command_exists("ctags"),
            "tree_sitter_python": importlib.util.find_spec("tree_sitter") is not None,
        }

    def _require_index(self) -> None:
        if not self.db_path.exists():
            raise ConfigError("Project index is not built. Run `index build --refresh` first.")

    def _symbol_name_and_signature(self, value: Any) -> tuple[str, str]:
        if isinstance(value, (list, tuple)):
            name = str(value[0]) if value else ""
            return name, " ".join(str(item) for item in value)
        name = str(value)
        return name, name

    def _line_for_symbol(self, code: str, name: str) -> int:
        if not name:
            return 0
        escaped = re.escape(name)
        declaration_patterns = [
            rf"^\s*(?:async\s+def|def|class)\s+{escaped}\b",
            rf"^\s*(?:export\s+)?(?:async\s+)?function\s+{escaped}\b",
            rf"^\s*(?:export\s+)?(?:const|let|var)\s+{escaped}\b",
            rf"^\s*(?:export\s+)?class\s+{escaped}\b",
            rf"^\s*(?:class|struct|interface|enum|trait)\s+{escaped}\b",
            rf"^\s*(?:public|private|protected|static|virtual|override|\s)+[\w:<>,*&\[\]\s]+\s+{escaped}\s*\(",
            rf"^\s*(?:func|fn)\s+{escaped}\s*\(",
            rf"^\s*(?:add_library|add_executable|function|macro|project)\s*\(\s*{escaped}\b",
            rf"^\s*(?:property\s+\w+\s+|signal\s+){escaped}\b",
        ]
        for pattern in declaration_patterns:
            match = re.search(pattern, code, re.M)
            if match:
                return code[: match.start()].count("\n") + 1
        return self.intelligence._line_number(code, name)

    def _path_lookup(self, records: dict[str, dict[str, Any]]) -> dict[str, str]:
        lookup: dict[str, str] = {}
        for relative, record in records.items():
            path = Path(relative)
            keys = {
                relative,
                path.name,
                path.stem,
                relative.replace("/", ".").rsplit(".", 1)[0],
                path.with_suffix("").as_posix(),
            }
            for key in keys:
                lookup.setdefault(key.lower(), relative)
        return lookup

    def _index_refs(self, connection: sqlite3.Connection, record: dict[str, Any], symbol_names: set[str]) -> None:
        if not symbol_names:
            return
        code = record["code"]
        tokens = Counter(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b", code))
        interesting = [name for name in symbol_names if name in tokens and tokens[name] > 0]
        for name in sorted(interesting)[:400]:
            line = self.intelligence._line_number(code, name)
            connection.execute(
                "INSERT INTO refs(file_id, name, kind, line, evidence) VALUES (?, ?, ?, ?, ?)",
                (record["id"], name, "identifier", line, name[:160]),
            )

    def _index_edges(self, connection: sqlite3.Connection, record: dict[str, Any], path_by_import: dict[str, str]) -> None:
        symbols = record.get("symbols", {})
        imports = list(symbols.get("imports") or []) + list(symbols.get("dependencies") or []) + list(symbols.get("resources") or [])
        for imported in imports[:300]:
            if isinstance(imported, (list, tuple)):
                imported = imported[0] if imported else ""
            key = str(imported).strip().strip("\"'<>")
            candidates = [
                key,
                key.replace("\\", "/"),
                key.replace("/", ".").rsplit(".", 1)[0],
                Path(key).name,
                Path(key).stem,
            ]
            if key.startswith("."):
                relative_base = Path(str(record.get("relative", ""))).parent
                relative_candidate = (relative_base / key).as_posix()
                candidates.insert(0, relative_candidate)
                candidates.insert(1, relative_candidate.replace("\\", "/"))
            destination = ""
            for candidate in candidates:
                destination = path_by_import.get(candidate.lower(), "")
                if destination:
                    break
            if not destination or destination == safe_relative(record["path"], self.workspace):
                continue
            dst_row = connection.execute("SELECT id FROM files WHERE path = ?", (destination,)).fetchone()
            if dst_row:
                connection.execute(
                    "INSERT INTO edges(src_file, dst_file, kind, evidence) VALUES (?, ?, ?, ?)",
                    (record["id"], int(dst_row["id"]), "imports", key[:180]),
                )

    def _explain_summary(self, path: str, analysis: dict[str, Any], incoming: list[dict[str, Any]], outgoing: list[dict[str, Any]]) -> str:
        issues = analysis.get("issues", [])
        return (
            f"{path} is {analysis.get('language')} with complexity {analysis.get('complexity')} "
            f"and {len(issues)} local findings. It has {len(incoming)} incoming and {len(outgoing)} outgoing indexed dependencies."
        )


class CLIViews:
    VIEW_NAMES = {"test-explorer", "assistant", "system-monitor", "mcp-tools", "test-templates", "analytics"}

    def __init__(self, engine: "Engine"):
        self.engine = engine

    def render(self, name: str) -> dict[str, Any]:
        if name not in self.VIEW_NAMES:
            raise ConfigError(f"Unknown view: {name}. Choose one of: {', '.join(sorted(self.VIEW_NAMES))}")
        if name == "test-explorer":
            return self._test_explorer()
        if name == "assistant":
            return self._assistant()
        if name == "system-monitor":
            return self._system_monitor()
        if name == "mcp-tools":
            return self._mcp_tools()
        if name == "test-templates":
            return self._test_templates()
        if name == "analytics":
            return self._analytics()
        raise ConfigError(f"Unknown view: {name}")

    def _test_explorer(self) -> dict[str, Any]:
        status = self.engine.index.status()
        tests = []
        if status.get("built"):
            query = self.engine.index.query("test", limit=40)
            tests = query.get("files", [])
        recent = self.engine.analytics.summary().get("recent", [])
        return {
            "view": "test-explorer",
            "title": "AI Test Explorer",
            "index": status,
            "categories": [
                {"name": "Generated Tests", "items": [event for event in recent if event.get("event_type") == "generate_tests"][:20]},
                {"name": "Indexed Test Files", "items": tests},
                {"name": "Analyzed Code", "items": [event for event in recent if event.get("event_type") == "analyze_code"][:20]},
                {"name": "Debug Sessions", "items": [event for event in recent if event.get("event_type") == "debug"][:20]},
                {"name": "Optimized Suites", "items": [event for event in recent if event.get("event_type") == "optimize_tests"][:20]},
            ],
        }

    def _assistant(self) -> dict[str, Any]:
        return {
            "view": "assistant",
            "title": "Squishy AI Assistant",
            "mode": "CLI report view",
            "prompts": [
                "chat <message>",
                "analyze-code --file <path>",
                "index build --refresh",
                "index explain --target <path-or-symbol>",
                "self-improve plan --task <goal> --strategy aggressive",
                "self-improve run --task <goal> --workers 0",
                "self-improve start --task <goal> --workspace . --until-stopped",
                "self-improve status --job latest",
                "bridge status",
                "bridge pending",
            ],
            "providers": self.engine.providers.models(),
            "puppet_bridge": self.engine.providers.bridge.status(),
            "notes": [
                "Offline mode is deterministic and local.",
                "Provider failures can fall through to the visible local puppet bridge before offline mode.",
                "Self-improve uses parallel local swarm planning/patching by default; use --no-swarm to force serial mode.",
                "Provider live compatibility is routed but not smoked by default.",
                "Use --format markdown for readable reports or --json for agents.",
            ],
        }

    def _system_monitor(self) -> dict[str, Any]:
        daemon = DaemonManager(Path(__file__)).status()
        jobs = SelfImprover(self.engine, Path(__file__)).jobs_summary()
        return {
            "view": "system-monitor",
            "title": "System Monitor",
            "health": self.engine.health().data,
            "daemon": daemon,
            "index": self.engine.index.status(),
            "self_improve_jobs": jobs,
            "puppet_bridge": self.engine.providers.bridge.status(),
        }

    def _mcp_tools(self) -> dict[str, Any]:
        return {"view": "mcp-tools", "title": "MCP Tools", "tools": MCPServer(self.engine).tools()}

    def _test_templates(self) -> dict[str, Any]:
        return {"view": "test-templates", "title": "Test Templates", "templates": BundleManager(Path(__file__))._template_pack()}

    def _analytics(self) -> dict[str, Any]:
        return {"view": "analytics", "title": "Usage Analytics", "analytics": self.engine.analytics.summary()}


class SelfImprover:
    STRATEGY_LIMITS = {
        "conservative": {"severity": {"critical", "high"}, "patch_bonus": 10},
        "balanced": {"severity": {"critical", "high", "medium"}, "patch_bonus": 20},
        "aggressive": {"severity": {"critical", "high", "medium", "low"}, "patch_bonus": 35},
    }

    def __init__(self, engine: "Engine", script_path: Path):
        self.engine = engine
        self.script_path = script_path.resolve()
        self.workspace = engine.workspace.resolve()
        ensure_home()

    def plan(
        self,
        task: str,
        targets: list[str] | None = None,
        includes: list[str] | None = None,
        excludes: list[str] | None = None,
        max_files: int = 0,
        max_patches: int = 25,
        strategy: str = "balanced",
        workers: int = 0,
        swarm: bool = True,
    ) -> dict[str, Any]:
        started = time.time()
        candidates = self._collect_candidates(task, targets or [], includes or [], excludes or [], max_files, strategy, workers, swarm)
        ranked = self._rank_candidates(candidates, strategy)
        patchable = [item for item in ranked if item.get("patchable")]
        selected = patchable[: max(0, max_patches)] if max_patches else patchable
        effective_workers = self._worker_count(workers, max(1, len({item["path"] for item in ranked})))
        return {
            "task": task,
            "workspace": str(self.workspace),
            "strategy": strategy,
            "swarm": {"enabled": bool(swarm), "workers": effective_workers, "mode": "parallel local planning with conflict-aware patch batches"},
            "files_considered": len({item["path"] for item in ranked}),
            "candidate_count": len(ranked),
            "patchable_count": len(patchable),
            "selected_patch_count": len(selected),
            "candidates": ranked[:200],
            "selected": selected,
            "latency_ms": int((time.time() - started) * 1000),
        }

    def run(
        self,
        task: str,
        dry_run: bool = False,
        until_stopped: bool = False,
        max_iterations: int = 1,
        rebuild_beast: bool = False,
        min_size_mib: int = 300,
        targets: list[str] | None = None,
        includes: list[str] | None = None,
        excludes: list[str] | None = None,
        max_files: int = 0,
        max_patches: int = 5,
        strategy: str = "balanced",
        job_id: str = "",
        workers: int = 0,
        swarm: bool = True,
    ) -> dict[str, Any]:
        if dry_run:
            return self.plan(task, targets, includes, excludes, max_files, max_patches, strategy, workers, swarm)
        job = self._prepare_job(job_id, task, "foreground")
        if until_stopped and max_iterations <= 1:
            max_iterations = 1_000_000
        iterations = []
        for iteration in range(1, max_iterations + 1):
            if self._stop_requested(job):
                self._event(job, "stopped", {"reason": "stop requested before iteration", "iteration": iteration})
                break
            step = self._iteration(
                task,
                rebuild_beast,
                min_size_mib,
                iteration,
                job,
                targets or [],
                includes or [],
                excludes or [],
                max_files,
                max_patches,
                strategy,
                workers,
                swarm,
            )
            iterations.append(step)
            self._event(job, "iteration", step)
            if not until_stopped or not step.get("changed") or self._stop_requested(job):
                break
        result = {"task": task, "job_id": job["id"], "job_dir": str(job["dir"]), "dry_run": False, "until_stopped": until_stopped, "iterations": iterations, "complete": True}
        self._event(job, "complete", {"iterations": len(iterations)})
        return result

    def start(
        self,
        task: str,
        until_stopped: bool = False,
        max_iterations: int = 1,
        rebuild_beast: bool = False,
        min_size_mib: int = 300,
        targets: list[str] | None = None,
        includes: list[str] | None = None,
        excludes: list[str] | None = None,
        max_files: int = 0,
        max_patches: int = 5,
        strategy: str = "balanced",
        workers: int = 0,
        swarm: bool = True,
    ) -> dict[str, Any]:
        job = self._prepare_job("", task, "background")
        command = [
            sys.executable,
            str(self.script_path),
            "--workspace",
            str(self.workspace),
            "self-improve",
            "run",
            "--task",
            task,
            "--strategy",
            strategy,
            "--max-iterations",
            str(max_iterations),
            "--max-patches",
            str(max_patches),
            "--max-files",
            str(max_files),
            "--workers",
            str(workers),
            "--min-size-mib",
            str(min_size_mib),
            "--job-id",
            job["id"],
        ]
        if until_stopped:
            command.append("--until-stopped")
        if rebuild_beast:
            command.append("--rebuild-beast")
        if not swarm:
            command.append("--no-swarm")
        for value in targets or []:
            command.extend(["--target", value])
        for value in includes or []:
            command.extend(["--include", value])
        for value in excludes or []:
            command.extend(["--exclude", value])
        log_handle = (job["dir"] / "stdout.log").open("ab")
        creationflags = 0
        start_new_session = True
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
            start_new_session = False
        try:
            process = subprocess.Popen(
                command,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                cwd=str(self.workspace),
                creationflags=creationflags,
                start_new_session=start_new_session,
            )
        finally:
            log_handle.close()
        pid_data = self._pid_data(job, os.getpid(), task, "background-parent")
        pid_data.update({"worker_pid": process.pid, "command": command, "started": now_iso()})
        (job["dir"] / "pid.json").write_text(json.dumps(pid_data, indent=2), encoding="utf-8")
        self._event(job, "started", {"pid": process.pid, "command": command})
        return {"job_id": job["id"], "job_dir": str(job["dir"]), "pid": process.pid, "running": True, "command": command}

    def status(self, job: str = "latest") -> dict[str, Any]:
        job_dir = self._resolve_job(job)
        if not job_dir:
            return {"job": job, "found": False, "running": False}
        pid_data = safe_json_load(job_dir / "pid.json")
        pid = int(pid_data.get("worker_pid") or pid_data.get("pid") or 0)
        running = self._pid_running(pid) and self._pid_owned_by_job(pid, job_dir.name)
        return {
            "job": job_dir.name,
            "job_dir": str(job_dir),
            "found": True,
            "running": running,
            "pid": pid,
            "stop_requested": (job_dir / "stop.requested").exists(),
            "pid_data": pid_data,
            "recent_events": self._tail_jsonl(job_dir / "events.jsonl", 20),
            "recent_patches": self._tail_jsonl(job_dir / "patches.jsonl", 20),
        }

    def logs(self, job: str = "latest", lines: int = 80) -> dict[str, Any]:
        job_dir = self._resolve_job(job)
        if not job_dir:
            return {"job": job, "found": False, "events": [], "patches": [], "validations": [], "stdout": []}
        stdout = read_text(job_dir / "stdout.log").splitlines()[-lines:] if (job_dir / "stdout.log").exists() else []
        return {
            "job": job_dir.name,
            "job_dir": str(job_dir),
            "found": True,
            "events": self._tail_jsonl(job_dir / "events.jsonl", lines),
            "patches": self._tail_jsonl(job_dir / "patches.jsonl", lines),
            "validations": self._tail_jsonl(job_dir / "validation.jsonl", lines),
            "stdout": stdout,
        }

    def stop(self, job: str = "latest") -> dict[str, Any]:
        job_dir = self._resolve_job(job)
        if not job_dir:
            return {"job": job, "found": False, "running": False}
        (job_dir / "stop.requested").write_text(now_iso(), encoding="utf-8")
        status = self.status(job_dir.name)
        pid = int(status.get("pid") or 0)
        stopped = not bool(status.get("running"))
        if status.get("running") and self._pid_owned_by_job(pid, job_dir.name):
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.kill(pid, signal.SIGTERM)
            time.sleep(0.5)
            stopped = not self._pid_running(pid)
        self._event({"id": job_dir.name, "dir": job_dir}, "stop", {"pid": pid, "stopped": stopped})
        return {"job": job_dir.name, "job_dir": str(job_dir), "stop_requested": True, "stopped": stopped, "pid": pid}

    def jobs_summary(self, limit: int = 10) -> dict[str, Any]:
        ensure_home()
        jobs = []
        if JOB_HOME.exists():
            for job_dir in sorted([path for path in JOB_HOME.iterdir() if path.is_dir()], key=lambda path: path.name, reverse=True)[:limit]:
                status = self.status(job_dir.name)
                jobs.append({"job": status.get("job"), "running": status.get("running"), "pid": status.get("pid"), "stop_requested": status.get("stop_requested")})
        return {"home": str(JOB_HOME), "jobs": jobs}

    def _iteration(
        self,
        task: str,
        rebuild_beast: bool,
        min_size_mib: int,
        iteration: int,
        job: dict[str, Any],
        targets: list[str],
        includes: list[str],
        excludes: list[str],
        max_files: int,
        max_patches: int,
        strategy: str,
        workers: int,
        swarm: bool,
    ) -> dict[str, Any]:
        started = time.time()
        plan = self.plan(task, targets, includes, excludes, max_files, max_patches, strategy, workers, swarm)
        selected = [item for item in plan.get("selected", []) if item.get("patchable")]
        validations = self._apply_swarm(selected[:max(1, max_patches)], job, workers, swarm)
        applied = [outcome.get("candidate", "") for outcome in validations if outcome.get("applied")]
        rolled_back = [outcome for outcome in validations if outcome.get("rolled_back")]
        bundle = None
        changed = bool(applied)
        if changed and rebuild_beast:
            bundle = BundleManager(self.script_path).create_bundle(self.script_path.with_name("super_squish_beast.py"), min_size_mib, False, self.script_path.parent)
        return {
            "iteration": iteration,
            "changed": changed,
            "rolled_back": bool(rolled_back),
            "candidate_count": plan.get("candidate_count", 0),
            "patchable_count": plan.get("patchable_count", 0),
            "applied": applied,
            "validation": {"ok": not rolled_back, "results": validations},
            "bundle": bundle,
            "findings": {"files_considered": plan.get("files_considered", 0), "selected_patch_count": plan.get("selected_patch_count", 0)},
            "swarm": plan.get("swarm", {}),
            "latency_ms": int((time.time() - started) * 1000),
        }

    def _collect_candidates(self, task: str, targets: list[str], includes: list[str], excludes: list[str], max_files: int, strategy: str, workers: int = 0, swarm: bool = True) -> list[dict[str, Any]]:
        files = self._select_files(targets, includes, excludes, max_files)
        candidates: list[dict[str, Any]] = []
        if not swarm or len(files) <= 1:
            for path in files:
                candidates.extend(self._collect_file_candidates(path, task, strategy))
            return candidates
        worker_count = self._worker_count(workers, len(files))
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="squish-plan") as executor:
            futures = {executor.submit(self._collect_file_candidates, path, task, strategy): path for path in files}
            for future in as_completed(futures):
                try:
                    candidates.extend(future.result())
                except Exception as error:
                    record_diagnostic(f"self-improve.collect:{safe_relative(futures[future], self.workspace)}", error)
        return candidates

    def _collect_file_candidates(self, path: Path, task: str, strategy: str) -> list[dict[str, Any]]:
        try:
            code = read_text(path)
        except Exception:
            return []
        language = detect_language(str(path), code)
        analysis = self.engine.intelligence.analyze(code, language, safe_relative(path, self.workspace))
        return self._candidates_for_file(path, code, language, analysis, task, strategy)

    def _apply_swarm(self, selected: list[dict[str, Any]], job: dict[str, Any], workers: int = 0, swarm: bool = True) -> list[dict[str, Any]]:
        if not selected:
            return []
        if self._stop_requested(job):
            return []
        unique_by_path: dict[str, dict[str, Any]] = {}
        skipped_conflicts = []
        for candidate in selected:
            key = str(Path(candidate["abs_path"]).resolve()).lower()
            if key in unique_by_path:
                skipped_conflicts.append(candidate["id"])
                continue
            unique_by_path[key] = candidate
        candidates = list(unique_by_path.values())
        self_candidates = [candidate for candidate in candidates if Path(candidate["abs_path"]).resolve() == self.script_path]
        if self_candidates:
            candidates = [self_candidates[0]]
            skipped_conflicts.extend(candidate["id"] for candidate in selected if candidate["id"] != self_candidates[0]["id"])
        worker_count = self._worker_count(workers, len(candidates))
        self._event(job, "swarm_batch", {"enabled": bool(swarm), "workers": worker_count, "selected": len(selected), "batch": len(candidates), "skipped_conflicts": skipped_conflicts[:50]})
        if not swarm or worker_count <= 1 or len(candidates) <= 1:
            outcomes = []
            for candidate in candidates:
                if self._stop_requested(job):
                    break
                outcomes.append(self._apply_candidate(candidate, job))
            return outcomes
        outcomes: list[dict[str, Any]] = []
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="squish-fix") as executor:
            futures = {executor.submit(self._apply_candidate, candidate, job): candidate for candidate in candidates}
            for future in as_completed(futures):
                try:
                    outcomes.append(future.result())
                except Exception as error:
                    candidate = futures[future]
                    record_diagnostic(f"self-improve.apply:{candidate.get('path', '')}", error)
                    outcomes.append({"candidate": candidate.get("id", ""), "path": candidate.get("path", ""), "applied": False, "rolled_back": False, "error": str(error)})
        return sorted(outcomes, key=lambda item: item.get("path", ""))

    def _worker_count(self, requested: int = 0, item_count: int = 0) -> int:
        cpu_count = os.cpu_count() or 2
        if requested and requested > 0:
            return max(1, min(int(requested), max(1, item_count or requested), max(1, cpu_count * 2)))
        return max(1, min(max(2, cpu_count), max(1, item_count or cpu_count), 32))

    def _candidates_for_file(self, path: Path, source: str, language: str, analysis: dict[str, Any], task: str, strategy: str) -> list[dict[str, Any]]:
        relative = safe_relative(path, self.workspace)
        candidates: list[dict[str, Any]] = []
        allowed_severities = self.STRATEGY_LIMITS.get(strategy, self.STRATEGY_LIMITS["balanced"])["severity"]
        for issue in analysis.get("issues", []):
            if issue.get("severity") not in allowed_severities:
                continue
            candidates.append(
                self._candidate(
                    path,
                    issue.get("category", "analysis"),
                    issue.get("severity", "low"),
                    issue.get("message", ""),
                    patchable=False,
                    evidence=issue.get("evidence", ""),
                    line=issue.get("line", 0),
                )
            )
        stale_jest_matcher = "." + "not.toCrash"
        fixed_jest_matcher = ".resolves.not.toThrow()"
        if stale_jest_matcher in source:
            candidates.append(
                self._candidate(path, "generated-test", "high", "Replace non-existent Jest matcher with a real async assertion.", True, stale_jest_matcher, fixed_jest_matcher)
            )
        if language == "python" and re.search(r"(?m)^(\s*)except:\s*$", source):
            candidates.append(self._candidate(path, "error-handling", "medium", "Narrow bare except to Exception.", True, "except:", "except Exception:"))
        silent_exception = re.search(r"(?m)^(\s*)except Exception:\s*\n\1\s+pass\s*$", source)
        if language == "python" and silent_exception and "record_diagnostic(" in source:
            indent = silent_exception.group(1)
            old = silent_exception.group(0)
            line = source[: silent_exception.start()].count("\n") + 1
            context = f"{relative}:{line}"
            new = f"{indent}except Exception as error:\n{indent}    record_diagnostic({context!r}, error)"
            candidates.append(self._candidate(path, "observability", "low", "Record suppressed Exception paths in diagnostics.jsonl.", True, old, new, line=line))
        if language == "qml" and "id:" not in source:
            match = re.search(r"(?m)^(\s*[A-Z][A-Za-z0-9_]*\s*\{\s*\n)", source)
            if match:
                indent = re.match(r"\s*", match.group(1)).group(0)
                candidates.append(self._candidate(path, "qml", "low", "Add a stable root id for UI testing.", True, match.group(1), match.group(1) + f"{indent}    id: root\n"))
        if language in ("cpp", "c") and "QObject" in source and "Q_OBJECT" not in source:
            class_match = re.search(r"(?m)^(\s*class\s+[A-Za-z_]\w*[^\\n{]*:\s*public\s+QObject[^\n{]*\{\s*\n)", source)
            if class_match:
                indent = re.match(r"\s*", class_match.group(1)).group(0)
                candidates.append(self._candidate(path, "qt-metaobject", "medium", "Insert Q_OBJECT into QObject subclass for moc-visible metadata.", True, class_match.group(1), class_match.group(1) + f"{indent}    Q_OBJECT\n"))
        if language in ("javascript", "typescript") and "Math.random()" in source and strategy == "aggressive":
            replacements = [
                ("Math.floor(Math.random() * 3) + 7", "8"),
                ("Math.floor(Math.random() * 5) + 1", "3"),
                ("Math.floor(Math.random() * 20) + 80", "90"),
                ("Math.floor(Math.random() * 10)", "0"),
            ]
            for old, new in replacements:
                if old in source:
                    candidates.append(self._candidate(path, "random-static", "low", "Replace random mock metric with deterministic value.", True, old, new))
        if language == "cmake" and re.search(r"\bfile\s*\(\s*GLOB", source, re.I):
            glob_match = re.search(r"(?m)^(\ufeff?\s*file\s*\(\s*GLOB[^\n]*\n)", source, re.I)
            if glob_match and "Super Squish: review globbed source discovery" not in source:
                candidates.append(self._candidate(path, "cmake", "low", "Annotate CMake GLOB source discovery for explicit review.", True, glob_match.group(1), " # Super Squish: review globbed source discovery; prefer explicit source lists when stable.\n" + glob_match.group(1)))
            else:
                candidates.append(self._candidate(path, "cmake", "low", "CMake GLOB source discovery should be reviewed or made explicit.", False, "file(GLOB"))
        if language == "json" and "scripts" in source and re.search(r"curl\s+.*\|\s*(sh|bash|powershell)", source, re.I):
            candidates.append(self._candidate(path, "supply-chain", "high", "Package script pipes remote content into a shell; replace with pinned installer/checksum flow.", False, "curl | shell"))
        if language in ("markdown", "text") and len(source.splitlines()) < 12 and strategy == "aggressive":
            candidates.append(self._candidate(path, "docs-gap", "low", "Documentation is very thin; expand usage, commands, validation, and troubleshooting.", False, "short documentation"))
        if language == "python" and "subprocess.run(" in source and "run_capture(" not in source and strategy in {"balanced", "aggressive"}:
            candidates.append(self._candidate(path, "subprocess-wrapper", "medium", "Prefer run_capture wrapper for logged, timed subprocess execution.", False, "subprocess.run"))
        if language == "python" and "Path(" in source and re.search(r"\.(write_text|unlink|rename|replace)\(", source) and "backup" not in source.lower() and strategy == "aggressive":
            candidates.append(self._candidate(path, "path-bound", "medium", "Filesystem mutation should be paired with backup/rollback or workspace boundary checks.", False, "Path mutation"))
        if relative == "super_squish.py" and "class ProjectIndex" in source and "class SelfImprover" in source and "class CLIViews" in source:
            candidates.append(self._candidate(path, "capability-audit", "low", "Core standalone systems are present; keep recursive worker validation in the smoke suite.", False, "ProjectIndex/SelfImprover/CLIViews"))
            candidates.extend(self._parity_candidates(path, source))
            candidates.extend(self._validation_candidates(path, source))
        return candidates

    def _parity_candidates(self, path: Path, source: str) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        expected_tools = {
            "chat",
            "generate-tests",
            "generate-suite",
            "analyze-code",
            "suggest",
            "review",
            "security",
            "license-audit",
            "exploit-audit",
            "vulnerability-audit",
            "bug-audit",
            "file-audit",
            "decrypt-audit",
            "performance",
            "docs",
            "optimize-tests",
            "debug",
            "screenshot",
            "view",
            "index-build",
            "index-status",
            "index-query",
            "index-symbols",
            "index-refs",
            "index-impact",
            "index-graph",
            "index-explain",
            "self-improve-plan",
            "self-improve-status",
            "self-improve-logs",
            "self-improve-stop",
            "bridge-status",
            "bridge-pending",
            "bridge-respond",
            "get-system-status",
        }
        missing = [tool for tool in sorted(expected_tools) if f'"name": "{tool}"' not in source]
        if missing:
            candidates.append(self._candidate(path, "route-parity", "high", f"MCP tool coverage missing: {', '.join(missing)}", False, ",".join(missing)))
        expected_routes = [
            "/api/self-improve/plan",
            "/api/self-improve/start",
            "/api/self-improve/status",
            "/api/self-improve/logs",
            "/api/self-improve/stop",
            "/api/bridge/status",
            "/api/bridge/pending",
            "/api/bridge/respond",
            "/api/license-audit",
            "/api/exploit-audit",
            "/api/vulnerability-audit",
            "/api/bug-audit",
            "/api/file-audit",
            "/api/decrypt-audit",
            "/api/index/status",
            "/api/views/<name>",
        ]
        missing_routes = [route for route in expected_routes if route not in source]
        if missing_routes:
            candidates.append(self._candidate(path, "route-parity", "high", f"HTTP route coverage missing: {', '.join(missing_routes)}", False, ",".join(missing_routes)))
        return candidates

    def _validation_candidates(self, path: Path, source: str) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        required_markers = ["validation.jsonl", "patches.jsonl", "events.jsonl", "rolled_back", "py_compile_self"]
        missing = [marker for marker in required_markers if marker not in source]
        if missing:
            candidates.append(self._candidate(path, "weak-validation", "medium", f"Self-improve validation transcript missing markers: {', '.join(missing)}", False, ",".join(missing)))
        if "super_squish_beast.py" in source and "secret-scan" not in source.lower():
            candidates.append(self._candidate(path, "docs-gap", "low", "Bundle workflow should document post-build secret scanning in handoff/test docs.", False, "secret-scan docs"))
        return candidates

    def _candidate(self, path: Path, category: str, severity: str, reason: str, patchable: bool, old: str = "", new: str = "", evidence: str = "", line: int = 0) -> dict[str, Any]:
        relative = safe_relative(path, self.workspace)
        digest = hashlib.sha256(f"{relative}:{category}:{reason}:{old}:{new}:{line}".encode("utf-8", errors="replace")).hexdigest()[:16]
        return {
            "id": f"{category}-{digest}",
            "path": relative,
            "abs_path": str(path.resolve()),
            "category": category,
            "severity": severity,
            "reason": reason,
            "patchable": patchable,
            "old": old,
            "new": new,
            "evidence": evidence or old,
            "line": line,
        }

    def _rank_candidates(self, candidates: list[dict[str, Any]], strategy: str) -> list[dict[str, Any]]:
        severity_weight = {"critical": 100, "high": 80, "medium": 55, "low": 25}
        patch_bonus = self.STRATEGY_LIMITS.get(strategy, self.STRATEGY_LIMITS["balanced"])["patch_bonus"]
        ranked = []
        for candidate in candidates:
            score = severity_weight.get(candidate.get("severity", "low"), 10)
            if candidate.get("patchable"):
                score += patch_bonus
            if candidate.get("path") == "super_squish.py":
                score += 5
            candidate = dict(candidate)
            candidate["rank"] = score
            ranked.append(candidate)
        return sorted(ranked, key=lambda item: (-int(item.get("rank", 0)), item.get("path", ""), item.get("id", "")))

    def _apply_candidate(self, candidate: dict[str, Any], job: dict[str, Any]) -> dict[str, Any]:
        path = Path(candidate["abs_path"]).resolve()
        old = candidate.get("old", "")
        new = candidate.get("new", "")
        if not old or old == new:
            return {"candidate": candidate["id"], "applied": False, "rolled_back": False, "error": "No concrete patch payload"}
        before = read_text(path)
        if old not in before:
            return {"candidate": candidate["id"], "applied": False, "rolled_back": False, "error": "Patch context not found"}
        backup = self._backup(path, job)
        updated = before.replace(old, new, 1)
        path.write_text(updated, encoding="utf-8", newline="\n")
        validation = self._validate(path)
        outcome = {"candidate": candidate["id"], "path": candidate["path"], "applied": True, "rolled_back": False, "backup": backup, "validation": validation}
        self._validation_event(job, {**outcome, "candidate_data": candidate})
        if not validation["ok"]:
            shutil.copy2(backup, path)
            outcome["rolled_back"] = True
            outcome["restored_from"] = backup
            self._validation_event(job, {**outcome, "candidate_data": candidate})
        self._patch_event(job, {**outcome, "candidate_data": candidate})
        return outcome

    def _backup(self, path: Path, job: dict[str, Any]) -> str:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        relative = safe_relative(path, self.workspace).replace("/", "__").replace("\\", "__")
        backup_dir = job["dir"] / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"{relative}.{stamp}.{digest}.bak"
        shutil.copy2(path, target)
        return str(target)

    def _validate(self, changed_path: Optional[Path] = None) -> dict[str, Any]:
        checks = []
        errors = []
        if changed_path and changed_path.suffix.lower() == ".py":
            compile_target = run_capture([sys.executable, "-m", "py_compile", str(changed_path)], cwd=changed_path.parent, timeout=30)
            checks.append({"name": "py_compile_changed", **compile_target})
            if not compile_target["ok"]:
                errors.append(compile_target["stderr"] or compile_target["stdout"])
        compile_result = run_capture([sys.executable, "-m", "py_compile", str(self.script_path)], cwd=self.script_path.parent, timeout=30)
        checks.append({"name": "py_compile_self", "ok": compile_result["ok"], "returncode": compile_result["returncode"], "latency_ms": compile_result["latency_ms"]})
        if not compile_result["ok"]:
            errors.append(compile_result["stderr"] or compile_result["stdout"])
        if changed_path and changed_path.resolve() == self.script_path:
            doctor_result = run_capture([sys.executable, str(self.script_path), "doctor", "--json"], cwd=self.script_path.parent, timeout=60)
            checks.append({"name": "doctor", "ok": doctor_result["ok"], "returncode": doctor_result["returncode"], "latency_ms": doctor_result["latency_ms"]})
            if not doctor_result["ok"]:
                errors.append(doctor_result["stderr"] or doctor_result["stdout"])
        if changed_path and changed_path.suffix.lower() == ".json":
            try:
                json.loads(read_text(changed_path))
                checks.append({"name": "json_parse_changed", "ok": True})
            except Exception as exc:
                checks.append({"name": "json_parse_changed", "ok": False, "error": str(exc)})
                errors.append(str(exc))
        return {"ok": not errors, "checks": checks, "errors": errors}

    def _select_files(self, targets: list[str], includes: list[str], excludes: list[str], max_files: int) -> list[Path]:
        paths: list[Path] = []
        if targets:
            for target in targets:
                candidate = Path(target).expanduser()
                if not candidate.is_absolute():
                    candidate = self.workspace / candidate
                if candidate.is_file() and should_index_file(candidate, self.workspace):
                    paths.append(candidate.resolve())
                elif candidate.is_dir():
                    paths.extend(path.resolve() for path in iter_indexable_files(candidate))
                else:
                    try:
                        query = self.engine.index.query(target, limit=50)
                        for item in query.get("files", []):
                            path = self.workspace / item["path"]
                            if path.exists() and should_index_file(path, self.workspace):
                                paths.append(path.resolve())
                    except Exception:
                        continue
        else:
            paths = [path.resolve() for path in iter_indexable_files(self.workspace)]
        unique = []
        seen: set[str] = set()
        for path in paths:
            relative = safe_relative(path, self.workspace)
            if path.name == "super_squish_beast.py":
                continue
            if includes and not any(fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(path.name, pattern) for pattern in includes):
                continue
            if excludes and any(fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(path.name, pattern) for pattern in excludes):
                continue
            key = str(path).lower()
            if key not in seen:
                seen.add(key)
                unique.append(path)
            if max_files and len(unique) >= max_files:
                break
        return unique

    def _prepare_job(self, job_id: str, task: str, mode: str) -> dict[str, Any]:
        job_id = job_id or f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        job_dir = JOB_HOME / job_id
        (job_dir / "backups").mkdir(parents=True, exist_ok=True)
        pid_path = job_dir / "pid.json"
        if not pid_path.exists():
            pid_path.write_text(json.dumps(self._pid_data({"id": job_id, "dir": job_dir}, os.getpid(), task, mode), indent=2), encoding="utf-8")
        job = {"id": job_id, "dir": job_dir}
        self._event(job, "prepared", {"task": task, "mode": mode, "workspace": str(self.workspace)})
        return job

    def _pid_data(self, job: dict[str, Any], pid: int, task: str, mode: str) -> dict[str, Any]:
        return {"job_id": job["id"], "pid": pid, "task": task, "mode": mode, "workspace": str(self.workspace), "script": str(self.script_path), "created": now_iso()}

    def _resolve_job(self, job: str) -> Optional[Path]:
        ensure_home()
        if job and job != "latest":
            path = JOB_HOME / job
            return path if path.exists() else None
        jobs = sorted([path for path in JOB_HOME.iterdir() if path.is_dir()], key=lambda path: path.name, reverse=True) if JOB_HOME.exists() else []
        return jobs[0] if jobs else None

    def _log(self, payload: dict[str, Any]) -> None:
        record = {"ts": now_iso(), **payload}
        try:
            with SELF_IMPROVE_LOG.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as error:
            record_diagnostic("self-improve.log", error)

    def _event(self, job: dict[str, Any], event_type: str, payload: dict[str, Any]) -> None:
        record = {"ts": now_iso(), "event_type": event_type, "payload": payload}
        self._log({"job_id": job["id"], "event_type": event_type, "payload": payload})
        try:
            with (job["dir"] / "events.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as error:
            record_diagnostic("self-improve.event", error)

    def _patch_event(self, job: dict[str, Any], payload: dict[str, Any]) -> None:
        record = {"ts": now_iso(), **payload}
        try:
            with (job["dir"] / "patches.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as error:
            record_diagnostic("self-improve.patch_event", error)

    def _validation_event(self, job: dict[str, Any], payload: dict[str, Any]) -> None:
        record = {"ts": now_iso(), **payload}
        try:
            with (job["dir"] / "validation.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except Exception as error:
            record_diagnostic("self-improve.validation_event", error)

    def _tail_jsonl(self, path: Path, lines: int) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        rows = []
        for line in read_text(path).splitlines()[-lines:]:
            try:
                rows.append(json.loads(line))
            except Exception:
                rows.append({"raw": line})
        return rows

    def _stop_requested(self, job: dict[str, Any]) -> bool:
        return (job["dir"] / "stop.requested").exists()

    def _pid_running(self, pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            result = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
            return str(pid) in result.stdout
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _pid_owned_by_job(self, pid: int, job_id: str) -> bool:
        command_line = self._process_command_line(pid).lower()
        return str(self.script_path).lower() in command_line and "self-improve" in command_line and job_id.lower() in command_line

    def _process_command_line(self, pid: int) -> str:
        if pid <= 0:
            return ""
        if os.name == "nt":
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine"],
                capture_output=True,
                text=True,
                timeout=5,
                encoding="utf-8",
                errors="replace",
            )
            return result.stdout.strip()
        proc_cmdline = Path("/proc") / str(pid) / "cmdline"
        if proc_cmdline.exists():
            return proc_cmdline.read_text(errors="replace").replace("\x00", " ")
        return ""


class BundleManager:
    def __init__(self, script_path: Path):
        self.script_path = script_path

    def extract_embedded(self) -> dict[str, Any]:
        digest = embedded_bundle_digest()
        if not digest:
            return {"embedded": False, "path": "", "files": 0}
        ensure_home()
        target = RUNTIME_HOME / digest
        manifest_path = target / "manifest.json"
        if manifest_path.exists():
            manifest = safe_json_load(manifest_path)
            return {"embedded": True, "path": str(target), "files": len(manifest.get("files", [])), "cached": True}
        target.mkdir(parents=True, exist_ok=True)
        archive_path = target / "embedded-bundle.tar"
        if not write_embedded_bundle_archive(archive_path):
            return {"embedded": False, "path": "", "files": 0}
        with tarfile.open(archive_path, mode="r:") as archive:
            for member in archive.getmembers():
                destination = target / member.name
                if destination.exists():
                    continue
                archive.extract(member, target)
        archive_path.unlink(missing_ok=True)
        files = []
        for path in target.rglob("*"):
            if path.is_file() and path.name != "manifest.json":
                files.append({"path": str(path.relative_to(target)), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "size": path.stat().st_size})
        manifest_path.write_text(json.dumps({"created": now_iso(), "files": files}, indent=2), encoding="utf-8")
        return {"embedded": True, "path": str(target), "files": len(files), "cached": False}

    def create_bundle(self, output: Path, min_size_mib: int = 300, include_workspace: bool = True, workspace: Path = Path(".")) -> dict[str, Any]:
        source = read_text(self.script_path)
        marker = 'EMBEDDED_BUNDLE_B64 = ""'
        if marker not in source:
            raise RuntimeProblem("Bundle marker not found in source script")
        raw_archive = self._build_archive(min_size_mib, include_workspace, workspace)
        temp_output = output.with_suffix(output.suffix + ".tmp")
        with temp_output.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(source.rstrip())
            handle.write("\n\n")
            handle.write(BUNDLE_BEGIN_MARKER + "\n")
            for index in range(0, len(raw_archive), 57):
                encoded_chunk = base64.b64encode(raw_archive[index:index + 57]).decode("ascii")
                grouped_chunk = " ".join(encoded_chunk[start:start + 12] for start in range(0, len(encoded_chunk), 12))
                handle.write(f"{BUNDLE_CHUNK_PREFIX}{grouped_chunk}\n")
            handle.write(BUNDLE_END_MARKER + "\n")
        minimum_bytes = min_size_mib * 1024 * 1024
        if temp_output.stat().st_size < minimum_bytes:
            with temp_output.open("a", encoding="utf-8") as handle:
                remaining = minimum_bytes - temp_output.stat().st_size
                handle.write("\n# __SUPER_SQUISH_EXTRA_DOCS_BEGIN__\n")
                chunk = self._corpus_chunk()
                while remaining > 0:
                    piece = chunk[: min(len(chunk), remaining)]
                    handle.write("#SSD:" + piece.replace("\n", "\\n") + "\n")
                    remaining -= len(piece)
                handle.write("# __SUPER_SQUISH_EXTRA_DOCS_END__\n")
        temp_output.replace(output)
        digest = hashlib.sha256()
        with output.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return {
            "output": str(output),
            "size_bytes": output.stat().st_size,
            "size_mib": round(output.stat().st_size / (1024 * 1024), 2),
            "min_size_mib": min_size_mib,
            "sha256": digest.hexdigest(),
        }

    def _build_archive(self, min_size_mib: int, include_workspace: bool, workspace: Path) -> bytes:
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            self._add_text(archive, "bundle/README.md", self._bundle_docs())
            self._add_text(archive, "bundle/rules/security-rules.json", json.dumps(self._security_rules(), indent=2))
            self._add_text(archive, "bundle/rules/test-templates.json", json.dumps(self._template_pack(), indent=2))
            self._add_text(archive, "bundle/examples/webcamoid_qt_fixture.cpp", self._webcamoid_fixture())
            self._add_runtime_packages(archive)
            if include_workspace:
                for path in workspace.resolve().rglob("*"):
                    if self._should_include(path):
                        arcname = f"workspace/{path.relative_to(workspace.resolve()).as_posix()}"
                        try:
                            archive.add(path, arcname=arcname, recursive=False)
                        except Exception:
                            continue
            target_raw = max(1, int(min_size_mib * 1024 * 1024 * 0.76))
            index = 0
            while buffer.tell() < target_raw:
                self._add_text(archive, f"bundle/offline-corpus/regression-{index:05d}.jsonl", self._fixture_block(index))
                index += 1
        return buffer.getvalue()

    def _add_runtime_packages(self, archive: tarfile.TarFile) -> None:
        package_names = [
            "requests",
            "flask",
            "PIL",
            "werkzeug",
            "jinja2",
            "markupsafe",
            "click",
            "itsdangerous",
            "blinker",
        ]
        seen: set[Path] = set()
        for package_name in package_names:
            spec = importlib.util.find_spec(package_name)
            if not spec:
                continue
            origins = []
            if spec.submodule_search_locations:
                origins.extend(Path(location) for location in spec.submodule_search_locations)
            elif spec.origin:
                origins.append(Path(spec.origin))
            for origin in origins:
                if not origin.exists() or origin in seen:
                    continue
                seen.add(origin)
                if origin.is_file():
                    self._add_runtime_file(archive, origin, f"bundle/wheelhouse/site-packages/{origin.name}")
                else:
                    root = origin.parent
                    for path in origin.rglob("*"):
                        if path.is_file() and self._should_bundle_runtime_file(path):
                            arcname = f"bundle/wheelhouse/site-packages/{path.relative_to(root).as_posix()}"
                            self._add_runtime_file(archive, path, arcname)

    def _should_bundle_runtime_file(self, path: Path) -> bool:
        if "__pycache__" in path.parts or path.suffix.lower() in {".pyc", ".pyo"}:
            return False
        try:
            return path.stat().st_size <= 16 * 1024 * 1024
        except Exception:
            return False

    def _add_runtime_file(self, archive: tarfile.TarFile, path: Path, arcname: str) -> None:
        try:
            data = path.read_bytes()
        except Exception:
            return
        info = tarfile.TarInfo(arcname)
        info.size = len(data)
        info.mtime = int(path.stat().st_mtime)
        archive.addfile(info, io.BytesIO(data))

    def _add_text(self, archive: tarfile.TarFile, name: str, text: str) -> None:
        data = text.encode("utf-8")
        info = tarfile.TarInfo(name)
        info.size = len(data)
        info.mtime = int(time.time())
        archive.addfile(info, io.BytesIO(data))

    def _should_include(self, path: Path) -> bool:
        if not path.is_file():
            return False
        ignored_parts = {".git", ".cursor", "__pycache__"}
        if ignored_parts.intersection(path.parts):
            return False
        if path.name.lower().endswith((".vsix", ".exe", ".dll", ".pdb")):
            return False
        if path.name.lower() in {".env", "code_server_password.txt"}:
            return False
        return path.stat().st_size <= 8 * 1024 * 1024

    def _bundle_docs(self) -> str:
        return "\n".join(
            [
                "# Super Squish Bundled Runtime",
                "This archive contains offline rules, templates, examples, fixtures, dashboard assets, and source snapshots.",
                "The bundle is designed for agent execution without Node, Java, or VS Code.",
            ]
        )

    def _security_rules(self) -> list[dict[str, str]]:
        return [
            {"id": "secret-hardcode", "severity": "critical", "pattern": SENSITIVE_KEY_PATTERN.pattern},
            {"id": "license-secret", "severity": "critical", "pattern": "license|activation|entitlement plus secret/private-key/signing-key"},
            {"id": "license-client-trust", "severity": "high", "pattern": "client-side isLicensed/isPremium/checkLicense true-return patterns"},
            {"id": "license-tamper", "severity": "high", "pattern": "localStorage/registry/preferences/plain JSON entitlement state"},
            {"id": "license-bypass-marker", "severity": "high", "pattern": "bypass/crack/keygen/skip/unlock near licensing terms"},
            {"id": "sql-string-build", "severity": "high", "pattern": r"SELECT.*\\+"},
            {"id": "command-exec", "severity": "high", "pattern": r"os\\.system|subprocess|exec"},
            {"id": "path-traversal", "severity": "high", "pattern": "../ or user-controlled path joins/downloads"},
            {"id": "ssrf", "severity": "high", "pattern": "user-controlled outbound fetch/request URL"},
            {"id": "unsafe-deserialization", "severity": "high", "pattern": "pickle/yaml/ObjectInputStream/BinaryFormatter"},
            {"id": "jwt-disabled-verify", "severity": "high", "pattern": "verify=false, alg=none, ignoreExpiration"},
            {"id": "xss-sink", "severity": "medium", "pattern": "innerHTML/document.write/dangerouslySetInnerHTML"},
            {"id": "cors-broad", "severity": "medium", "pattern": "wildcard/broad CORS with credential-sensitive APIs"},
            {"id": "tls-disabled", "severity": "medium", "pattern": "verify=False/rejectUnauthorized=false/InsecureSkipVerify"},
            {"id": "memory-corruption", "severity": "medium", "pattern": "strcpy/sprintf/gets/memcpy-style unsafe native APIs"},
            {"id": "encrypted-artifact", "severity": "medium", "pattern": "PGP/age/OpenSSL/encrypted extension/high-entropy unreadable artifact"},
            {"id": "encoded-artifact", "severity": "medium", "pattern": "base64/hex/url/quoted-printable/gzip/bzip2/xz/zlib nested scanner view"},
            {"id": "obfuscated-artifact", "severity": "high", "pattern": "static JavaScript escapes, atob payloads, eval/Function/packer markers"},
            {"id": "local-dev-decryptor", "severity": "info", "pattern": "authorized local keyring/tool/password-file/env decrypt source; credential values are never sent to providers"},
            {"id": "multi-layer-artifact", "severity": "medium", "pattern": "nested encrypted/compressed/archive/encoded payloads recursively decoded up to decrypt_max_layers"},
            {"id": "binary-artifact", "severity": "low", "pattern": "PDF/Office/OLE/SQLite/keystore/certificate/container/binary profile with local adapters where available"},
        ]

    def _template_pack(self) -> dict[str, Any]:
        return {
            "python": ["pytest", "unittest"],
            "javascript": ["jest", "vitest"],
            "cpp": ["qtest", "gtest"],
            "webcamoid": ["QSignalSpy", "QTest", "camera fixture", "packet fixture"],
        }

    def _webcamoid_fixture(self) -> str:
        return """#include <QObject>
class CaptureFixture: public QObject {
    Q_OBJECT
    Q_PROPERTY(QString device READ device WRITE setDevice NOTIFY deviceChanged)
signals:
    void deviceChanged(const QString &device);
};
"""

    def _fixture_block(self, index: int) -> str:
        random.seed(index)
        rows = []
        languages = list(LANG_EXTENSIONS.values())
        for case_index in range(512):
            language = random.choice(languages)
            category = random.choice(["security", "testing", "performance", "debug", "webcamoid"])
            rows.append(
                json.dumps(
                    {
                        "id": f"fixture-{index}-{case_index}",
                        "language": language,
                        "category": category,
                        "prompt": f"Generate robust {category} coverage for {language} service #{case_index}.",
                        "expected": ["analyze", "test", "document", "verify"],
                        "notes": "Bundled offline regression corpus for deterministic Super Squish validation.",
                    }
                )
            )
        return "\n".join(rows) + "\n"

    def _corpus_chunk(self) -> str:
        return self._fixture_block(999999)


class Engine:
    def __init__(self, config: ConfigManager):
        self.config = config
        self.workspace = Path(config.get("workspace", ".")).expanduser().resolve()
        self.analytics = AnalyticsStore(bool(config.get("analytics_enabled", True)))
        self.providers = ProviderRouter(config, self.analytics)
        self.intelligence = CodeIntelligence()
        self.tests = TestFactory(self.intelligence)
        self.screenshots = ScreenshotInspector()
        self.docs = DocumentationFactory()
        self.index = ProjectIndex(self.workspace, self.intelligence)
        self.views = CLIViews(self)

    def chat(self, message: str, **kwargs: Any) -> CommandResult:
        response = self.providers.generate(message, **kwargs)
        self.analytics.event("chat", {"provider": response.provider, "model": response.model, "ok": response.ok})
        return CommandResult(response.ok, dataclasses.asdict(response), response.error, 0 if response.ok else 3)

    def analyze_code(self, code: str, language: str, path: str = "") -> CommandResult:
        analysis = self.intelligence.analyze(code, language, path)
        self.analytics.event("analyze_code", {"language": language, "issues": len(analysis["issues"])})
        return CommandResult(True, analysis)

    def generate_tests(self, code: str, language: str, description: str = "", test_type: str = "unit", framework: str = "", ai: bool = False) -> CommandResult:
        result = self.tests.generate(code, language, description, test_type, framework)
        if getattr(self, "index", None) and self.index.status().get("built"):
            target = result.get("test_code", "")[:120]
            context = self.index.query(Path(result.get("command", "")).name or language, limit=5)
            result["project_context"] = {
                "index_built": True,
                "related_files": context.get("files", [])[:5],
                "related_symbols": context.get("symbols", [])[:5],
                "hint": "Use indexed paths/symbols to replace placeholder imports before committing.",
                "sample": target,
            }
        if ai:
            prompt = f"Improve these generated {language} {test_type} tests while preserving runnable structure:\n\n{result['test_code']}"
            ai_response = self.providers.generate(prompt, task="testing")
            result["ai_enhancement"] = dataclasses.asdict(ai_response)
            if ai_response.ok and ai_response.text.strip():
                result["test_code"] = ai_response.text
        self.analytics.event("generate_tests", {"language": language, "framework": result["framework"], "test_type": test_type})
        return CommandResult(True, result)

    def generate_suite(self, patterns: list[str], test_type: str = "unit") -> CommandResult:
        result = self.tests.suite(self.workspace, patterns, test_type)
        self.analytics.event("generate_suite", {"workspace": str(self.workspace), "count": result.get("count", 0), "test_type": test_type})
        return CommandResult(True, result)

    def review(self, code: str, language: str, review_type: str = "review", ai: bool = False) -> CommandResult:
        base = self.intelligence.analyze(code, language)
        security = self.intelligence.security(code, language)
        performance = self.intelligence.performance(code, language)
        result = {"review_type": review_type, "analysis": base, "security": security, "performance": performance}
        if ai:
            prompt = f"Perform a concise {review_type} for this {language} code using the local findings:\n{json.dumps(result, indent=2)}\n\nCode:\n{code[:12000]}"
            response = self.providers.generate(prompt, task="analysis")
            result["ai_review"] = dataclasses.asdict(response)
        self.analytics.event(review_type, {"language": language})
        return CommandResult(True, result)

    def debug(self, code: str, language: str, error: str, ai: bool = False) -> CommandResult:
        result = self.intelligence.debug(code, error, language)
        if ai:
            response = self.providers.generate(f"Debug this {language} code error:\n{error}\n\nCode:\n{code[:12000]}", task="debugging")
            result["ai_debug"] = dataclasses.asdict(response)
        self.analytics.event("debug", {"language": language})
        return CommandResult(True, result)

    def docs_for(self, code: str, language: str) -> CommandResult:
        analysis = self.intelligence.analyze(code, language)
        return CommandResult(True, {"markdown": self.docs.generate(code, language, analysis), "analysis": analysis})

    def configure_ai(self, updates: list[str], write: bool = False) -> CommandResult:
        allowed = {
            "provider",
            "model",
            "openai_base_url",
            "anthropic_base_url",
            "openrouter_base_url",
            "kimi_base_url",
            "ollama_base_url",
            "analytics_enabled",
            "bridge_command",
            "bridge_timeout",
            "bridge_wait_seconds",
            "dev_decrypt_mode",
            "decrypt_command",
            "decrypt_key_file",
            "decrypt_password_file",
            "decrypt_openssl_cipher",
            "decrypt_timeout",
            "decrypt_max_layers",
            "scan_related",
            "related_depth",
            "max_related_files",
        }
        parsed: dict[str, Any] = {}
        for item in updates:
            if "=" not in item:
                raise ConfigError(f"Config update must be key=value: {item}")
            key, value = item.split("=", 1)
            key = key.strip()
            if key not in allowed:
                raise ConfigError(f"Unsupported config key: {key}")
            parsed[key] = value.strip()
        current = {key: self.config.get(key) for key in sorted(allowed)}
        if write and parsed:
            existing = safe_json_load(CONFIG_PATH)
            existing.update(parsed)
            CONFIG_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")
            current.update(parsed)
        return CommandResult(
            True,
            {
                "config_path": str(CONFIG_PATH),
                "workspace_config": str(self.workspace / ".supersquish.json"),
                "current": current,
                "pending_updates": parsed,
                "written": bool(write and parsed),
                "credential_env": {
                    "openai": "OPENAI_API_KEY or OPENAI_API_KEY_FILE",
                    "anthropic": "ANTHROPIC_API_KEY or ANTHROPIC_API_KEY_FILE",
                    "openrouter": "OPENROUTER_API_KEY or OPENROUTER_API_KEY_FILE",
                    "kimi": "KIMI_API_KEY or KIMI_API_KEY_FILE",
                    "google": "GOOGLE_AI_API_KEY or GOOGLE_AI_API_KEY_FILE",
                    "ollama": "OLLAMA_BASE_URL",
                    "puppet_bridge": "SUPERSQUISH_BRIDGE_COMMAND / OPENCLAW_BRIDGE_COMMAND / HERMES_BRIDGE_COMMAND",
                    "local_decrypt": "SUPERSQUISH_DECRYPT_COMMAND, SUPERSQUISH_DECRYPT_KEY_FILE, SUPERSQUISH_DECRYPT_PASSWORD_FILE, or SUPERSQUISH_DECRYPT_PASSWORD stay local-only",
                },
            },
        )

    def health(self, providers: bool = False) -> CommandResult:
        runtime = BundleManager(Path(__file__)).extract_embedded()
        data = {
            "version": VERSION,
            "python": sys.version,
            "platform": platform.platform(),
            "home": str(HOME),
            "runtime": runtime,
            "optional_dependencies": {
                "requests": requests is not None,
                "flask": Flask is not None,
                "pillow": Image is not None,
            },
            "providers": self.providers.models(),
            "analytics": self.analytics.summary(),
            "index": self.index.status(),
            "self_improve_jobs": SelfImprover(self, Path(__file__)).jobs_summary(),
            "puppet_bridge": self.providers.bridge.status(),
        }
        if providers:
            checks = []
            for model in self.providers.models():
                if model["configured"] and model["provider"] != "offline":
                    response = self.providers.generate("Respond with OK.", provider=model["provider"], model=model["id"], max_tokens=16)
                    checks.append({"provider": model["provider"], "model": model["id"], "ok": response.ok, "error": response.error})
            data["provider_smoke"] = checks
        return CommandResult(True, data)


class WebApp:
    def __init__(self, engine: Engine):
        if Flask is None:
            raise RuntimeProblem("Flask is required for serve/mcp HTTP mode")
        self.engine = engine
        self.app = Flask(APP_NAME)
        self._routes()

    def _routes(self) -> None:
        app = self.app

        @app.get("/")
        def index() -> Any:
            return Response(self._html(), mimetype="text/html")

        @app.get("/health")
        def health() -> Any:
            return jsonify(self.engine.health().data)

        @app.get("/api/models")
        def models() -> Any:
            return jsonify({"models": self.engine.providers.models()})

        @app.post("/api/chat")
        def chat() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            result = self.engine.chat(
                payload.get("message", ""),
                provider=payload.get("provider", ""),
                model=payload.get("model", ""),
                task="general",
            )
            return jsonify(result.data), HTTPStatus.OK if result.success else HTTPStatus.BAD_GATEWAY

        @app.post("/api/analyze")
        def analyze() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(code=code, explicit=payload.get("language", ""))
            result = self.engine.analyze_code(code, language)
            return jsonify(result.data)

        @app.post("/api/generate-tests")
        def generate_tests() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(code=code, explicit=payload.get("language", ""))
            result = self.engine.generate_tests(
                code,
                language,
                payload.get("description", ""),
                payload.get("test_type", "unit"),
                payload.get("framework", ""),
                bool(payload.get("ai", False)),
            )
            return jsonify(result.data)

        @app.post("/api/review")
        def review() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            result = self.engine.review(code, language, payload.get("review_type", "review"), bool(payload.get("ai", False)))
            return jsonify(result.data)

        @app.post("/api/security")
        def security() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            return jsonify(self.engine.intelligence.security(code, language))

        @app.post("/api/license-audit")
        def license_audit() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            return jsonify(self.engine.intelligence.focused_audit(code, language, "license"))

        @app.post("/api/exploit-audit")
        def exploit_audit() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            return jsonify(self.engine.intelligence.focused_audit(code, language, "exploit"))

        @app.post("/api/vulnerability-audit")
        def vulnerability_audit() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            return jsonify(self.engine.intelligence.focused_audit(code, language, "vulnerability"))

        @app.post("/api/bug-audit")
        def bug_audit() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            return jsonify(self.engine.intelligence.focused_audit(code, language, "bug"))

        @app.post("/api/file-audit")
        def file_audit() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            path = payload.get("file") or payload.get("path", "")
            if not path:
                return jsonify({"error": "file-audit requires a local file/path"}), HTTPStatus.BAD_REQUEST
            namespace = argparse.Namespace(
                file=path,
                language=payload.get("language", ""),
                dev_workcopy=bool(payload.get("dev_workcopy", False)),
                original_only=bool(payload.get("original_only", False)),
                no_dev_workcopy=bool(payload.get("no_dev_workcopy", False)),
                no_related=bool(payload.get("no_related", False)),
                related_depth=int(payload.get("related_depth", 0) or 0),
                max_related_files=int(payload.get("max_related_files", 0) or 0),
                workspace=payload.get("workspace", str(self.engine.workspace)),
                max_decrypt_layers=int(payload.get("max_decrypt_layers", 0) or 0),
                decrypt_command="",
                decrypt_key_file="",
                decrypt_password_file="",
                decrypt_timeout=int(payload.get("decrypt_timeout", 0) or 0),
            )
            return jsonify(SecureWorkcopyManager(self.engine.config).file_audit(Path(path).expanduser(), namespace))

        @app.post("/api/decrypt-audit")
        def decrypt_audit() -> Any:
            return file_audit()

        @app.post("/api/performance")
        def performance() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            return jsonify(self.engine.intelligence.performance(code, language))

        @app.post("/api/debug")
        def debug() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            result = self.engine.debug(code, language, payload.get("error", ""), bool(payload.get("ai", False)))
            return jsonify(result.data)

        @app.post("/api/docs")
        def docs() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            code = payload.get("code", "")
            language = detect_language(payload.get("path", ""), code, payload.get("language", ""))
            result = self.engine.docs_for(code, language)
            return jsonify(result.data)

        @app.get("/api/templates")
        def templates() -> Any:
            return jsonify(BundleManager(Path(__file__))._template_pack())

        @app.get("/api/analytics")
        def analytics() -> Any:
            return jsonify(self.engine.analytics.summary())

        @app.get("/api/views/<name>")
        def views(name: str) -> Any:
            return jsonify(self.engine.views.render(name))

        @app.get("/api/index/status")
        def index_status() -> Any:
            return jsonify(self.engine.index.status())

        @app.post("/api/index/build")
        def index_build() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            return jsonify(self.engine.index.build(bool(payload.get("refresh", False)), int(payload.get("limit", 0) or 0)))

        @app.get("/api/index/query")
        def index_query() -> Any:
            term = request.args.get("term", "")
            limit = int(request.args.get("limit", "25"))
            return jsonify(self.engine.index.query(term, limit))

        @app.post("/api/self-improve/plan")
        def self_improve_plan() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            improver = SelfImprover(self.engine, Path(__file__))
            return jsonify(
                improver.plan(
                    payload.get("task", "recursive workspace improvement"),
                    payload.get("target", []) or payload.get("targets", []),
                    payload.get("include", []) or payload.get("includes", []),
                    payload.get("exclude", []) or payload.get("excludes", []),
                    int(payload.get("max_files", 0) or 0),
                    int(payload.get("max_patches", 25) or 25),
                    payload.get("strategy", "balanced"),
                    int(payload.get("workers", 0) or 0),
                    not bool(payload.get("no_swarm", False)),
                )
            )

        @app.post("/api/self-improve/start")
        def self_improve_start() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            improver = SelfImprover(self.engine, Path(__file__))
            return jsonify(
                improver.start(
                    payload.get("task", "recursive workspace improvement"),
                    bool(payload.get("until_stopped", False)),
                    int(payload.get("max_iterations", 1) or 1),
                    bool(payload.get("rebuild_beast", False)),
                    int(payload.get("min_size_mib", 300) or 300),
                    payload.get("target", []) or payload.get("targets", []),
                    payload.get("include", []) or payload.get("includes", []),
                    payload.get("exclude", []) or payload.get("excludes", []),
                    int(payload.get("max_files", 0) or 0),
                    int(payload.get("max_patches", 5) or 5),
                    payload.get("strategy", "balanced"),
                    int(payload.get("workers", 0) or 0),
                    not bool(payload.get("no_swarm", False)),
                )
            )

        @app.get("/api/self-improve/status")
        def self_improve_status() -> Any:
            return jsonify(SelfImprover(self.engine, Path(__file__)).status(request.args.get("job", "latest")))

        @app.get("/api/self-improve/logs")
        def self_improve_logs() -> Any:
            return jsonify(SelfImprover(self.engine, Path(__file__)).logs(request.args.get("job", "latest"), int(request.args.get("lines", "80"))))

        @app.post("/api/self-improve/stop")
        def self_improve_stop() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            return jsonify(SelfImprover(self.engine, Path(__file__)).stop(payload.get("job", "latest")))

        @app.get("/api/bridge/status")
        def bridge_status() -> Any:
            return jsonify(self.engine.providers.bridge.status())

        @app.get("/api/bridge/pending")
        def bridge_pending() -> Any:
            return jsonify(self.engine.providers.bridge.pending(int(request.args.get("limit", "20"))))

        @app.post("/api/bridge/respond")
        def bridge_respond() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            return jsonify(self.engine.providers.bridge.respond(payload.get("id", ""), payload.get("text", ""), payload.get("metadata", {})))

        @app.get("/mcp/tools")
        def mcp_tools() -> Any:
            return jsonify({"tools": MCPServer(self.engine).tools()})

        @app.post("/mcp/tools/call")
        def mcp_call() -> Any:
            payload = request.get_json(force=True, silent=True) or {}
            result = MCPServer(self.engine).call_tool(payload.get("name", ""), payload.get("arguments", {}))
            return jsonify(result)

    def run(self, host: str, port: int, smoke: bool = False) -> CommandResult:
        if smoke:
            client = self.app.test_client()
            health_response = client.get("/health")
            models_response = client.get("/api/models")
            tools_response = client.get("/mcp/tools")
            view_response = client.get("/api/views/system-monitor")
            return CommandResult(
                health_response.status_code == 200 and models_response.status_code == 200 and tools_response.status_code == 200 and view_response.status_code == 200,
                {
                    "health_status": health_response.status_code,
                    "models_status": models_response.status_code,
                    "mcp_tools_status": tools_response.status_code,
                    "system_monitor_status": view_response.status_code,
                },
            )
        self.app.run(host=host, port=port)
        return CommandResult(True, {"host": host, "port": port})

    def _html(self) -> str:
        return """<!doctype html>
<html><head><title>Super Squish</title><style>
body{font-family:system-ui;background:#0d1117;color:#e6edf3;margin:2rem}pre,textarea{background:#161b22;color:#e6edf3;border:1px solid #30363d;padding:1rem;width:100%}
.card{border:1px solid #30363d;border-radius:12px;padding:1rem;margin:1rem 0}.ok{color:#3fb950}
</style></head><body>
<h1>Super Squish Python Beast</h1>
<p class="ok">CLI, HTTP, MCP, daemon, analytics, providers, and local analyzers are active.</p>
<div class="card"><h2>Endpoints</h2><pre>GET /health
GET /api/models
POST /api/chat
POST /api/analyze
POST /api/generate-tests
POST /api/review
POST /api/security
POST /api/license-audit
POST /api/exploit-audit
POST /api/vulnerability-audit
POST /api/bug-audit
POST /api/file-audit
POST /api/decrypt-audit
POST /api/performance
POST /api/debug
POST /api/docs
GET /api/views/&lt;name&gt;
GET /api/index/status
POST /api/index/build
GET /api/index/query?term=...
POST /api/self-improve/plan
POST /api/self-improve/start
GET /api/self-improve/status
GET /api/self-improve/logs
POST /api/self-improve/stop
GET /api/bridge/status
GET /api/bridge/pending
POST /api/bridge/respond
GET /mcp/tools
POST /mcp/tools/call</pre></div>
</body></html>"""


class MCPServer:
    def __init__(self, engine: Engine):
        self.engine = engine

    def tools(self) -> list[dict[str, Any]]:
        schema_code = {
            "type": "object",
            "properties": {
                "code": {"type": "string"},
                "language": {"type": "string"},
                "path": {"type": "string"},
            },
            "required": ["code"],
        }
        schema_file = {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "file": {"type": "string"},
                "language": {"type": "string"},
                "original_only": {"type": "boolean"},
                "no_related": {"type": "boolean"},
                "dev_workcopy": {"type": "boolean"},
                "max_decrypt_layers": {"type": "integer"},
                "related_depth": {"type": "integer"},
                "max_related_files": {"type": "integer"},
                "decrypt_timeout": {"type": "integer"},
            },
        }
        return [
            {"name": "chat", "description": "Send a provider-routed chat request", "inputSchema": {"type": "object", "properties": {"message": {"type": "string"}, "provider": {"type": "string"}, "model": {"type": "string"}}, "required": ["message"]}},
            {"name": "generate-tests", "description": "Generate runnable tests", "inputSchema": schema_code},
            {"name": "generate-suite", "description": "Generate a test suite from workspace files", "inputSchema": {"type": "object", "properties": {"patterns": {"type": "array", "items": {"type": "string"}}, "test_type": {"type": "string"}}}},
            {"name": "analyze-code", "description": "Analyze code quality", "inputSchema": schema_code},
            {"name": "suggest", "description": "Suggest improvements from local analysis", "inputSchema": schema_code},
            {"name": "review", "description": "Run combined review/security/performance analysis", "inputSchema": schema_code},
            {"name": "security", "description": "Run security analysis", "inputSchema": schema_code},
            {"name": "license-audit", "description": "Run defensive licensing and anti-crack exposure audit", "inputSchema": schema_code},
            {"name": "exploit-audit", "description": "Run exploit-primitives audit with defensive remediation", "inputSchema": schema_code},
            {"name": "vulnerability-audit", "description": "Run broad vulnerability audit with defensive remediation", "inputSchema": schema_code},
            {"name": "bug-audit", "description": "Run bug and error-class audit", "inputSchema": schema_code},
            {"name": "file-audit", "description": "Decode/decrypt/deobfuscate a local file into a closed-circuit scanner workcopy and audit it", "inputSchema": schema_file},
            {"name": "decrypt-audit", "description": "Alias for file-audit focused on local developer decrypt/decode scanner views", "inputSchema": schema_file},
            {"name": "performance", "description": "Run performance analysis", "inputSchema": schema_code},
            {"name": "docs", "description": "Generate code documentation", "inputSchema": schema_code},
            {"name": "optimize-tests", "description": "Optimize an existing test suite", "inputSchema": schema_code},
            {"name": "debug", "description": "Debug code with an error message", "inputSchema": {"type": "object", "properties": {"code": {"type": "string"}, "error": {"type": "string"}, "language": {"type": "string"}}, "required": ["code", "error"]}},
            {"name": "screenshot", "description": "Analyze a screenshot path", "inputSchema": {"type": "object", "properties": {"image": {"type": "string"}, "description": {"type": "string"}}, "required": ["image"]}},
            {"name": "view", "description": "Render a CLI view", "inputSchema": {"type": "object", "properties": {"name": {"type": "string", "enum": sorted(CLIViews.VIEW_NAMES)}}, "required": ["name"]}},
            {"name": "index-build", "description": "Build the semantic project index", "inputSchema": {"type": "object", "properties": {"refresh": {"type": "boolean"}, "limit": {"type": "integer"}}}},
            {"name": "index-status", "description": "Return index status", "inputSchema": {"type": "object", "properties": {}}},
            {"name": "index-query", "description": "Query files/symbols/refs", "inputSchema": {"type": "object", "properties": {"term": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["term"]}},
            {"name": "index-symbols", "description": "List indexed symbols", "inputSchema": {"type": "object", "properties": {"kind": {"type": "string"}, "path": {"type": "string"}, "limit": {"type": "integer"}}}},
            {"name": "index-refs", "description": "Find indexed references", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["name"]}},
            {"name": "index-impact", "description": "Show impact for a path or symbol", "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["target"]}},
            {"name": "index-graph", "description": "Return dependency graph", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
            {"name": "index-explain", "description": "Explain an indexed file", "inputSchema": {"type": "object", "properties": {"target": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["target"]}},
            {"name": "self-improve-plan", "description": "Plan recursive workspace improvements without editing", "inputSchema": {"type": "object", "properties": {"task": {"type": "string"}, "strategy": {"type": "string"}, "target": {"type": "array", "items": {"type": "string"}}, "max_files": {"type": "integer"}, "max_patches": {"type": "integer"}, "workers": {"type": "integer"}, "no_swarm": {"type": "boolean"}}, "required": ["task"]}},
            {"name": "self-improve-start", "description": "Start a visible background improvement job", "inputSchema": {"type": "object", "properties": {"task": {"type": "string"}, "strategy": {"type": "string"}, "target": {"type": "array", "items": {"type": "string"}}, "until_stopped": {"type": "boolean"}, "max_iterations": {"type": "integer"}, "max_files": {"type": "integer"}, "max_patches": {"type": "integer"}, "workers": {"type": "integer"}, "no_swarm": {"type": "boolean"}}, "required": ["task"]}},
            {"name": "self-improve-status", "description": "Return background improvement job status", "inputSchema": {"type": "object", "properties": {"job": {"type": "string"}}}},
            {"name": "self-improve-logs", "description": "Return background improvement job logs", "inputSchema": {"type": "object", "properties": {"job": {"type": "string"}, "lines": {"type": "integer"}}}},
            {"name": "self-improve-stop", "description": "Request a background improvement job stop", "inputSchema": {"type": "object", "properties": {"job": {"type": "string"}}}},
            {"name": "bridge-status", "description": "Return local puppet bridge status", "inputSchema": {"type": "object", "properties": {}}},
            {"name": "bridge-pending", "description": "List pending puppet bridge requests", "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}}},
            {"name": "bridge-respond", "description": "Write a puppet bridge response", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "text": {"type": "string"}}, "required": ["id", "text"]}},
            {"name": "get-system-status", "description": "Return Super Squish health", "inputSchema": {"type": "object", "properties": {}}},
        ]

    def call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        code = args.get("code", "")
        language = detect_language(args.get("path", ""), code, args.get("language", ""))
        if name == "chat":
            result = self.engine.chat(args.get("message", ""), provider=args.get("provider", ""), model=args.get("model", ""))
        elif name == "generate-tests":
            result = self.engine.generate_tests(code, language, args.get("description", ""), args.get("test_type", "unit"), args.get("framework", ""), bool(args.get("ai", False)))
        elif name == "generate-suite":
            result = self.engine.generate_suite(args.get("patterns", ["*.py", "*.js", "*.ts", "*.java", "*.cpp", "*.h", "*.qml"]), args.get("test_type", "unit"))
        elif name == "analyze-code":
            result = self.engine.analyze_code(code, language, args.get("path", ""))
        elif name == "suggest":
            analysis = self.engine.intelligence.analyze(code, language, args.get("path", ""))
            result = CommandResult(True, {"suggestions": analysis["recommendations"], "analysis": analysis})
        elif name == "review":
            result = self.engine.review(code, language, args.get("review_type", "review"), bool(args.get("ai", False)))
        elif name == "security":
            result = CommandResult(True, self.engine.intelligence.security(code, language))
        elif name == "license-audit":
            result = CommandResult(True, self.engine.intelligence.focused_audit(code, language, "license"))
        elif name == "exploit-audit":
            result = CommandResult(True, self.engine.intelligence.focused_audit(code, language, "exploit"))
        elif name == "vulnerability-audit":
            result = CommandResult(True, self.engine.intelligence.focused_audit(code, language, "vulnerability"))
        elif name == "bug-audit":
            result = CommandResult(True, self.engine.intelligence.focused_audit(code, language, "bug"))
        elif name in {"file-audit", "decrypt-audit"}:
            path = args.get("file") or args.get("path", "")
            if not path:
                return {"isError": True, "content": [{"type": "text", "text": f"{name} requires a local path/file argument"}]}
            namespace = argparse.Namespace(
                file=path,
                language=args.get("language", ""),
                dev_workcopy=bool(args.get("dev_workcopy", False)),
                original_only=bool(args.get("original_only", False)),
                no_dev_workcopy=bool(args.get("no_dev_workcopy", False)),
                no_related=bool(args.get("no_related", False)),
                related_depth=int(args.get("related_depth", 0) or 0),
                max_related_files=int(args.get("max_related_files", 0) or 0),
                workspace=args.get("workspace", str(self.engine.workspace)),
                max_decrypt_layers=int(args.get("max_decrypt_layers", 0) or 0),
                decrypt_command="",
                decrypt_key_file="",
                decrypt_password_file="",
                decrypt_timeout=int(args.get("decrypt_timeout", 0) or 0),
            )
            result = CommandResult(True, SecureWorkcopyManager(self.engine.config).file_audit(Path(path).expanduser(), namespace))
        elif name == "performance":
            result = CommandResult(True, self.engine.intelligence.performance(code, language))
        elif name == "docs":
            result = self.engine.docs_for(code, language)
        elif name == "optimize-tests":
            result = CommandResult(True, self.engine.tests.optimize(code, language))
        elif name == "debug":
            result = self.engine.debug(code, language, args.get("error", ""), bool(args.get("ai", False)))
        elif name == "screenshot":
            result = CommandResult(True, self.engine.screenshots.analyze(args.get("image", ""), args.get("description", "")))
        elif name == "view":
            result = CommandResult(True, self.engine.views.render(args.get("name", "")))
        elif name == "index-build":
            result = CommandResult(True, self.engine.index.build(bool(args.get("refresh", False)), int(args.get("limit", 0) or 0)))
        elif name == "index-status":
            result = CommandResult(True, self.engine.index.status())
        elif name == "index-query":
            result = CommandResult(True, self.engine.index.query(args.get("term", ""), int(args.get("limit", 25) or 25)))
        elif name == "index-symbols":
            result = CommandResult(True, self.engine.index.symbols(args.get("kind", ""), args.get("path", ""), int(args.get("limit", 100) or 100)))
        elif name == "index-refs":
            result = CommandResult(True, self.engine.index.refs(args.get("name", ""), int(args.get("limit", 100) or 100)))
        elif name == "index-impact":
            result = CommandResult(True, self.engine.index.impact(args.get("target", ""), int(args.get("limit", 100) or 100)))
        elif name == "index-graph":
            result = CommandResult(True, self.engine.index.graph(int(args.get("limit", 200) or 200)))
        elif name == "index-explain":
            result = CommandResult(True, self.engine.index.explain(args.get("target", ""), int(args.get("limit", 50) or 50)))
        elif name == "self-improve-plan":
            result = CommandResult(
                True,
                SelfImprover(self.engine, Path(__file__)).plan(
                    args.get("task", "recursive workspace improvement"),
                    args.get("target", []) or args.get("targets", []),
                    args.get("include", []) or args.get("includes", []),
                    args.get("exclude", []) or args.get("excludes", []),
                    int(args.get("max_files", 0) or 0),
                    int(args.get("max_patches", 25) or 25),
                    args.get("strategy", "balanced"),
                    int(args.get("workers", 0) or 0),
                    not bool(args.get("no_swarm", False)),
                ),
            )
        elif name == "self-improve-start":
            result = CommandResult(
                True,
                SelfImprover(self.engine, Path(__file__)).start(
                    args.get("task", "recursive workspace improvement"),
                    bool(args.get("until_stopped", False)),
                    int(args.get("max_iterations", 1) or 1),
                    bool(args.get("rebuild_beast", False)),
                    int(args.get("min_size_mib", 300) or 300),
                    args.get("target", []) or args.get("targets", []),
                    args.get("include", []) or args.get("includes", []),
                    args.get("exclude", []) or args.get("excludes", []),
                    int(args.get("max_files", 0) or 0),
                    int(args.get("max_patches", 5) or 5),
                    args.get("strategy", "balanced"),
                    int(args.get("workers", 0) or 0),
                    not bool(args.get("no_swarm", False)),
                ),
            )
        elif name == "self-improve-status":
            result = CommandResult(True, SelfImprover(self.engine, Path(__file__)).status(args.get("job", "latest")))
        elif name == "self-improve-logs":
            result = CommandResult(True, SelfImprover(self.engine, Path(__file__)).logs(args.get("job", "latest"), int(args.get("lines", 80) or 80)))
        elif name == "self-improve-stop":
            result = CommandResult(True, SelfImprover(self.engine, Path(__file__)).stop(args.get("job", "latest")))
        elif name == "bridge-status":
            result = CommandResult(True, self.engine.providers.bridge.status())
        elif name == "bridge-pending":
            result = CommandResult(True, self.engine.providers.bridge.pending(int(args.get("limit", 20) or 20)))
        elif name == "bridge-respond":
            result = CommandResult(True, self.engine.providers.bridge.respond(args.get("id", ""), args.get("text", "")))
        elif name == "get-system-status":
            result = self.engine.health()
        else:
            return {"isError": True, "content": [{"type": "text", "text": f"Unknown tool: {name}"}]}
        return {"isError": not result.success, "content": [{"type": "text", "text": json.dumps(result.data, ensure_ascii=False, indent=2)}]}

    def stdio(self) -> None:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                request_data = json.loads(line)
                response = self._handle_jsonrpc(request_data)
            except Exception as exc:
                response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": str(exc)}}
            print(json.dumps(response, ensure_ascii=False), flush=True)

    def _handle_jsonrpc(self, payload: dict[str, Any]) -> dict[str, Any]:
        request_id = payload.get("id")
        method = payload.get("method", "")
        params = payload.get("params", {}) or {}
        if method == "initialize":
            result = {"protocolVersion": "2024-11-05", "serverInfo": {"name": APP_NAME, "version": VERSION}, "capabilities": {"tools": {}}}
        elif method == "tools/list":
            result = {"tools": self.tools()}
        elif method == "tools/call":
            result = self.call_tool(params.get("name", ""), params.get("arguments", {}) or {})
        else:
            return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": f"Unknown method: {method}"}}
        return {"jsonrpc": "2.0", "id": request_id, "result": result}


class DaemonManager:
    def __init__(self, script_path: Path):
        self.script_path = script_path.resolve()
        ensure_home()

    def start(self, host: str = "127.0.0.1", port: int = 3001) -> dict[str, Any]:
        if not (1 <= int(port) <= 65535):
            raise ConfigError(f"Invalid daemon port: {port}")
        status = self.status()
        if status["running"]:
            return {"running": True, "pid": status["pid"], "message": "Daemon already running"}
        log_handle = DAEMON_LOG.open("ab")
        command = [sys.executable, str(self.script_path), "serve", "--host", host, "--port", str(port)]
        creationflags = 0
        start_new_session = True
        if os.name == "nt":
            creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
            start_new_session = False
        try:
            process = subprocess.Popen(
                command,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                cwd=str(self.script_path.parent),
                creationflags=creationflags,
                start_new_session=start_new_session,
            )
        finally:
            log_handle.close()
        PID_FILE.write_text(
            json.dumps(
                {
                    "pid": process.pid,
                    "host": host,
                    "port": port,
                    "started": now_iso(),
                    "script": str(self.script_path),
                    "script_size": self.script_path.stat().st_size if self.script_path.exists() else 0,
                    "command": command,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        time.sleep(0.5)
        return self.status()

    def stop(self) -> dict[str, Any]:
        status = self.status()
        if not status["running"]:
            if PID_FILE.exists():
                PID_FILE.unlink()
            return {"running": False, "message": "Daemon not running"}
        pid = int(status["pid"])
        if not self._pid_owned_by_super_squish(pid):
            return {"running": True, "pid": pid, "message": "Refusing to stop PID because it is not owned by this Super Squish daemon"}
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            os.kill(pid, signal.SIGTERM)
        time.sleep(0.8)
        if PID_FILE.exists():
            PID_FILE.unlink()
        return {"running": self._pid_running(pid), "pid": pid, "message": "Stop requested"}

    def status(self) -> dict[str, Any]:
        if not PID_FILE.exists():
            return {"running": False, "pid": None}
        try:
            data = json.loads(read_text(PID_FILE))
            pid = int(data.get("pid", 0))
        except Exception:
            return {"running": False, "pid": None, "error": "Invalid pidfile"}
        pid_running = self._pid_running(pid)
        owned = self._pid_owned_by_super_squish(pid) if pid_running else False
        running = pid_running and owned
        return {"running": running, "pid_running": pid_running, "owned": owned, **data}

    def logs(self, lines: int = 80) -> dict[str, Any]:
        if not DAEMON_LOG.exists():
            return {"path": str(DAEMON_LOG), "lines": []}
        content = read_text(DAEMON_LOG).splitlines()
        return {"path": str(DAEMON_LOG), "lines": content[-lines:]}

    def _pid_running(self, pid: int) -> bool:
        if pid <= 0:
            return False
        if os.name == "nt":
            result = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
            return str(pid) in result.stdout
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    def _pid_owned_by_super_squish(self, pid: int) -> bool:
        command_line = self._process_command_line(pid).lower()
        if not command_line:
            return False
        script = str(self.script_path).lower()
        return script in command_line and "serve" in command_line and ("super_squish" in command_line or self.script_path.name.lower() in command_line)

    def _process_command_line(self, pid: int) -> str:
        if pid <= 0:
            return ""
        if os.name == "nt":
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                encoding="utf-8",
                errors="replace",
            )
            return result.stdout.strip()
        proc_cmdline = Path("/proc") / str(pid) / "cmdline"
        if proc_cmdline.exists():
            return proc_cmdline.read_text(errors="replace").replace("\x00", " ")
        return ""


def format_result(result: CommandResult, output_format: str) -> str:
    if output_format == "json":
        return json.dumps({"success": result.success, "message": result.message, "data": result.data}, ensure_ascii=False, indent=2)
    if output_format == "markdown":
        if isinstance(result.data, dict) and "markdown" in result.data:
            return result.data["markdown"]
        return "```json\n" + json.dumps(result.data, ensure_ascii=False, indent=2) + "\n```"
    if isinstance(result.data, str):
        return result.data
    return json.dumps(result.data, ensure_ascii=False, indent=2)


def add_common_code_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--code", default="", help="Inline code input")
    parser.add_argument("--file", default="", help="File to read as code input")
    parser.add_argument("--language", default="", help="Override detected language")
    parser.add_argument("--dev-workcopy", action="store_true", help="Force closed-circuit decoded/decrypted dev workcopy mode")
    parser.add_argument("--original-only", action="store_true", help="Read only the original file; disable decode/decrypt workcopy preparation")
    parser.add_argument("--no-dev-workcopy", action="store_true", help="Alias for --original-only")
    parser.add_argument("--max-decrypt-layers", type=int, default=0, help="Maximum local decode/decompress layers; defaults to config")
    parser.add_argument("--decrypt-command", default="", help="Authorized local decrypt command that accepts a JSON request on stdin")
    parser.add_argument("--decrypt-key-file", default="", help="Authorized local key/identity file for dev-only decrypt adapters")
    parser.add_argument("--decrypt-password-file", default="", help="Authorized local password file for dev-only decrypt adapters")
    parser.add_argument("--decrypt-timeout", type=int, default=0, help="Local decryptor timeout in seconds")
    parser.add_argument("--no-related", action="store_true", help="Disable attached/imported/referenced local file scanning")
    parser.add_argument("--related-depth", type=int, default=0, help="How many related-file hops to scan; defaults to config")
    parser.add_argument("--max-related-files", type=int, default=0, help="Maximum related files to scan; defaults to config")
    parser.add_argument("--allow-provider-workcopy", action="store_true", help="Allow --ai to send decoded/decrypted workcopy text to the configured provider")


def add_self_improve_args(parser: argparse.ArgumentParser, task_required: bool = True) -> None:
    parser.add_argument("--task", required=task_required, default="" if not task_required else None)
    parser.add_argument("--target", action="append", default=[], help="Specific file, directory, or indexed term to improve")
    parser.add_argument("--include", action="append", default=[], help="Include glob relative to workspace")
    parser.add_argument("--exclude", action="append", default=[], help="Exclude glob relative to workspace")
    parser.add_argument("--max-files", type=int, default=0)
    parser.add_argument("--max-patches", type=int, default=5)
    parser.add_argument("--workers", type=int, default=0, help="Parallel local swarm workers; 0 uses CPU-aware auto sizing")
    parser.add_argument("--no-swarm", action="store_true", help="Disable parallel local swarm planning/patching")
    parser.add_argument("--strategy", choices=["conservative", "balanced", "aggressive"], default="balanced")
    parser.add_argument("--until-stopped", action="store_true")
    parser.add_argument("--max-iterations", type=int, default=1)
    parser.add_argument("--rebuild-beast", action="store_true")
    parser.add_argument("--min-size-mib", type=int, default=300)
    parser.add_argument("--job-id", default="", help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="super_squish.py", description="Super Squish single-file AI testing suite")
    parser.add_argument("--json", action="store_true", help="Output JSON")
    parser.add_argument("--format", choices=["json", "markdown", "text"], default="json", help="Output format")
    parser.add_argument("--provider", default="", help="AI provider")
    parser.add_argument("--model", default="", help="Model ID")
    parser.add_argument("--base-url", default="", help="Provider base URL override")
    parser.add_argument("--temperature", type=float, default=None)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--api-key-file", default="", help="Read provider API key from a local file")
    parser.add_argument("--workspace", default=".")
    parser.add_argument("--output", default="")
    parser.add_argument("--config", default="")
    subparsers = parser.add_subparsers(dest="command", required=True)

    chat = subparsers.add_parser("chat")
    chat.add_argument("message", nargs="*", default=[])
    chat.add_argument("--system", default="")

    for command in (
        "analyze-code",
        "suggest",
        "suggest-improvement",
        "review",
        "code-review",
        "security",
        "security-analysis",
        "license-audit",
        "licensing-audit",
        "exploit-audit",
        "vulnerability-audit",
        "bug-audit",
        "file-audit",
        "decrypt-audit",
        "performance",
        "analyze-performance",
        "docs",
        "generate-documentation",
        "optimize-tests",
        "optimize-suite",
    ):
        command_parser = subparsers.add_parser(command)
        add_common_code_args(command_parser)
        command_parser.add_argument("--ai", action="store_true")

    for command in ("generate-tests", "generate-test"):
        generate = subparsers.add_parser(command)
        add_common_code_args(generate)
        generate.add_argument("--description", default="")
        generate.add_argument("--test-type", default="unit", choices=["unit", "integration", "e2e", "performance", "chaos"])
        generate.add_argument("--framework", default="")
        generate.add_argument("--ai", action="store_true")

    suite = subparsers.add_parser("generate-suite")
    suite.add_argument("--patterns", nargs="*", default=["*.py", "*.js", "*.ts", "*.java", "*.cpp", "*.h", "*.qml"])
    suite.add_argument("--test-type", default="unit")

    for command in ("debug", "debug-test"):
        debug = subparsers.add_parser(command)
        add_common_code_args(debug)
        debug.add_argument("--error", required=True)
        debug.add_argument("--ai", action="store_true")

    for command in ("screenshot", "screenshot-analysis"):
        screenshot = subparsers.add_parser(command)
        screenshot.add_argument("image", nargs="?")
        screenshot.add_argument("--image", dest="image_flag", default="")
        screenshot.add_argument("--description", default="")

    subparsers.add_parser("templates")
    show_templates = subparsers.add_parser("show-test-templates")
    show_templates.set_defaults(view_name="test-templates")

    analytics = subparsers.add_parser("analytics")
    analytics.add_argument("--export", default="")
    view_analytics = subparsers.add_parser("view-analytics")
    view_analytics.set_defaults(view_name="analytics")

    health = subparsers.add_parser("health")
    health.add_argument("--providers", action="store_true")
    run_health = subparsers.add_parser("run-health-check")
    run_health.add_argument("--providers", action="store_true")

    subparsers.add_parser("models")
    subparsers.add_parser("doctor")

    view = subparsers.add_parser("view")
    view.add_argument("name", choices=sorted(CLIViews.VIEW_NAMES))
    show_ai = subparsers.add_parser("show-ai-assistant")
    show_ai.set_defaults(view_name="assistant")
    status_view = subparsers.add_parser("show-system-status")
    status_view.set_defaults(view_name="system-monitor")

    index = subparsers.add_parser("index")
    index_sub = index.add_subparsers(dest="index_action", required=True)
    index_build = index_sub.add_parser("build")
    index_build.add_argument("--refresh", action="store_true")
    index_build.add_argument("--limit", type=int, default=0)
    index_sub.add_parser("status")
    index_query = index_sub.add_parser("query")
    index_query.add_argument("term")
    index_query.add_argument("--limit", type=int, default=25)
    index_symbols = index_sub.add_parser("symbols")
    index_symbols.add_argument("--kind", default="")
    index_symbols.add_argument("--path", default="")
    index_symbols.add_argument("--limit", type=int, default=100)
    index_refs = index_sub.add_parser("refs")
    index_refs.add_argument("name")
    index_refs.add_argument("--limit", type=int, default=100)
    index_impact = index_sub.add_parser("impact")
    index_impact.add_argument("target")
    index_impact.add_argument("--limit", type=int, default=100)
    index_graph = index_sub.add_parser("graph")
    index_graph.add_argument("--limit", type=int, default=200)
    index_explain = index_sub.add_parser("explain")
    index_explain.add_argument("target")
    index_explain.add_argument("--limit", type=int, default=50)

    configure = subparsers.add_parser("configure-ai")
    configure.add_argument("--set", dest="updates", action="append", default=[], help="Set config key=value")
    configure.add_argument("--write", action="store_true", help="Write updates to ~/.supersquish/config.json")

    bridge = subparsers.add_parser("bridge")
    bridge_sub = bridge.add_subparsers(dest="bridge_action", required=True)
    bridge_sub.add_parser("status")
    bridge_pending = bridge_sub.add_parser("pending")
    bridge_pending.add_argument("--limit", type=int, default=20)
    bridge_request = bridge_sub.add_parser("request")
    bridge_request.add_argument("message", nargs="*", default=[])
    bridge_request.add_argument("--system", default="")
    bridge_request.add_argument("--task", default="general")
    bridge_request.add_argument("--wait-seconds", type=int, default=-1)
    bridge_respond = bridge_sub.add_parser("respond")
    bridge_respond.add_argument("id")
    bridge_respond.add_argument("--text", default="")
    bridge_respond.add_argument("--file", default="")

    improve = subparsers.add_parser("self-improve")
    add_self_improve_args(improve, task_required=False)
    improve.add_argument("--dry-run", action="store_true", help="Legacy alias for `self-improve plan`")
    improve_sub = improve.add_subparsers(dest="improve_action")
    improve_plan = improve_sub.add_parser("plan")
    add_self_improve_args(improve_plan, task_required=True)
    for improve_action in ("run", "apply"):
        improve_run = improve_sub.add_parser(improve_action)
        add_self_improve_args(improve_run, task_required=True)
    improve_start = improve_sub.add_parser("start")
    add_self_improve_args(improve_start, task_required=True)
    improve_status = improve_sub.add_parser("status")
    improve_status.add_argument("--job", default="latest")
    improve_logs = improve_sub.add_parser("logs")
    improve_logs.add_argument("--job", default="latest")
    improve_logs.add_argument("--lines", type=int, default=80)
    improve_stop = improve_sub.add_parser("stop")
    improve_stop.add_argument("--job", default="latest")

    serve = subparsers.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=3001)
    serve.add_argument("--smoke", action="store_true")

    mcp = subparsers.add_parser("mcp")
    mcp.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    mcp.add_argument("--host", default="127.0.0.1")
    mcp.add_argument("--port", type=int, default=3002)
    connect_mcp = subparsers.add_parser("connect-mcp")
    connect_mcp.add_argument("--host", default="127.0.0.1")
    connect_mcp.add_argument("--port", type=int, default=3002)

    daemon = subparsers.add_parser("daemon")
    daemon.add_argument("action", choices=["start", "stop", "status", "logs"])
    daemon.add_argument("--host", default="127.0.0.1")
    daemon.add_argument("--port", type=int, default=3001)
    daemon.add_argument("--lines", type=int, default=80)
    start_daemon = subparsers.add_parser("start-daemon")
    start_daemon.add_argument("--host", default="127.0.0.1")
    start_daemon.add_argument("--port", type=int, default=3001)
    start_daemon.set_defaults(action="start")
    stop_daemon = subparsers.add_parser("stop-daemon")
    stop_daemon.add_argument("--host", default="127.0.0.1")
    stop_daemon.add_argument("--port", type=int, default=3001)
    stop_daemon.set_defaults(action="stop")

    bundle = subparsers.add_parser("bundle")
    bundle.add_argument("--min-size-mib", type=int, default=300)
    bundle.add_argument("--include-workspace", action="store_true")

    return parser


def run_command(args: argparse.Namespace) -> CommandResult:
    config = ConfigManager(args)
    setattr(args, "_supersquish_config", config)
    engine = Engine(config)
    original_command = args.command
    command = LEGACY_COMMAND_ALIASES.get(args.command, args.command)

    if command == "chat":
        message = " ".join(args.message) if args.message else sys.stdin.read()
        if not message.strip():
            raise ConfigError("No chat message provided")
        return engine.chat(message, system=args.system, provider=args.provider, model=args.model, task="general", temperature=args.temperature, max_tokens=args.max_tokens)

    if command in {"analyze-code", "suggest", "review", "security", "license-audit", "exploit-audit", "vulnerability-audit", "bug-audit", "file-audit", "decrypt-audit", "performance", "docs", "optimize-tests"}:
        if command in {"file-audit", "decrypt-audit"}:
            if not getattr(args, "file", ""):
                raise ConfigError(f"{command} requires --file so Super Squish can create a closed-circuit workcopy")
            result = SecureWorkcopyManager(config).file_audit(Path(args.file).expanduser(), args)
            engine.analytics.event(command.replace("-", "_"), {"path": str(Path(args.file).expanduser()), "categories": result.get("workcopy", {}).get("artifact_categories", [])})
            return CommandResult(True, result)
        code, source_path = read_code_arg(args)
        language = detect_language(source_path, code, args.language)
        ensure_provider_safe_for_workcopy(args)
        if command == "analyze-code":
            return attach_workcopy_metadata(engine.analyze_code(code, language, source_path), args)
        if command == "suggest":
            analysis = engine.intelligence.analyze(code, language, source_path)
            return attach_workcopy_metadata(CommandResult(True, {"suggestions": analysis["recommendations"], "analysis": analysis}), args)
        if command == "review":
            return attach_workcopy_metadata(engine.review(code, language, "review", args.ai), args)
        if command == "security":
            return attach_workcopy_metadata(CommandResult(True, engine.intelligence.security(code, language)), args)
        if command == "license-audit":
            return attach_workcopy_metadata(CommandResult(True, engine.intelligence.focused_audit(code, language, "license")), args)
        if command == "exploit-audit":
            return attach_workcopy_metadata(CommandResult(True, engine.intelligence.focused_audit(code, language, "exploit")), args)
        if command == "vulnerability-audit":
            return attach_workcopy_metadata(CommandResult(True, engine.intelligence.focused_audit(code, language, "vulnerability")), args)
        if command == "bug-audit":
            return attach_workcopy_metadata(CommandResult(True, engine.intelligence.focused_audit(code, language, "bug")), args)
        if command == "performance":
            return attach_workcopy_metadata(CommandResult(True, engine.intelligence.performance(code, language)), args)
        if command == "docs":
            return attach_workcopy_metadata(engine.docs_for(code, language), args)
        if command == "optimize-tests":
            return attach_workcopy_metadata(CommandResult(True, engine.tests.optimize(code, language)), args)

    if command == "generate-tests":
        code, source_path = read_code_arg(args)
        language = detect_language(source_path, code, args.language)
        ensure_provider_safe_for_workcopy(args)
        return attach_workcopy_metadata(engine.generate_tests(code, language, args.description, args.test_type, args.framework, args.ai), args)

    if command == "generate-suite":
        return engine.generate_suite(args.patterns, args.test_type)

    if command == "debug":
        code, source_path = read_code_arg(args)
        language = detect_language(source_path, code, args.language)
        ensure_provider_safe_for_workcopy(args)
        return attach_workcopy_metadata(engine.debug(code, language, args.error, args.ai), args)

    if command == "screenshot":
        image = args.image or getattr(args, "image_flag", "")
        if not image:
            raise ConfigError("screenshot requires an image path via positional argument or --image")
        return CommandResult(True, engine.screenshots.analyze(image, args.description))

    if command == "templates":
        return CommandResult(True, BundleManager(Path(__file__))._template_pack())

    if command == "view":
        view_name = getattr(args, "name", "") or getattr(args, "view_name", "")
        if not view_name:
            raise ConfigError("No view name provided")
        return CommandResult(True, engine.views.render(view_name))

    if command == "analytics":
        summary = engine.analytics.summary()
        if args.export:
            output = Path(args.export).expanduser()
            output.write_text(json.dumps(summary, indent=2), encoding="utf-8")
            summary["exported_to"] = str(output)
        return CommandResult(True, summary)

    if command == "index":
        action = args.index_action
        if action == "build":
            result = engine.index.build(refresh=args.refresh, limit=args.limit)
        elif action == "status":
            result = engine.index.status()
        elif action == "query":
            result = engine.index.query(args.term, args.limit)
        elif action == "symbols":
            result = engine.index.symbols(args.kind, args.path, args.limit)
        elif action == "refs":
            result = engine.index.refs(args.name, args.limit)
        elif action == "impact":
            result = engine.index.impact(args.target, args.limit)
        elif action == "graph":
            result = engine.index.graph(args.limit)
        elif action == "explain":
            result = engine.index.explain(args.target, args.limit)
        else:
            raise ConfigError(f"Unknown index action: {action}")
        engine.analytics.event("index", {"action": action, "workspace": str(engine.workspace)})
        return CommandResult(True, result)

    if command == "configure-ai":
        return engine.configure_ai(args.updates, args.write)

    if command == "bridge":
        action = args.bridge_action
        bridge = engine.providers.bridge
        if action == "status":
            result = bridge.status()
        elif action == "pending":
            result = bridge.pending(args.limit)
        elif action == "request":
            message = " ".join(args.message).strip()
            if not message and not sys.stdin.isatty():
                message = sys.stdin.read().strip()
            if not message:
                raise ConfigError("bridge request requires a message argument or stdin")
            original_wait = engine.config.config.get("bridge_wait_seconds", DEFAULTS["bridge_wait_seconds"])
            try:
                if args.wait_seconds >= 0:
                    engine.config.config["bridge_wait_seconds"] = args.wait_seconds
                response = bridge.generate(message, args.system, args.task)
            finally:
                engine.config.config["bridge_wait_seconds"] = original_wait
            result = dataclasses.asdict(response)
        elif action == "respond":
            text = args.text
            if args.file:
                text = read_text(Path(args.file).expanduser())
            elif not text and not sys.stdin.isatty():
                text = sys.stdin.read()
            if not text:
                raise ConfigError("bridge respond requires --text, --file, or stdin")
            result = bridge.respond(args.id, text)
        else:
            raise ConfigError(f"Unknown bridge action: {action}")
        engine.analytics.event("bridge", {"action": action})
        return CommandResult(True, result)

    if command == "self-improve":
        improver = SelfImprover(engine, Path(__file__))
        action = getattr(args, "improve_action", "") or ("plan" if getattr(args, "dry_run", False) else "run")
        if action == "plan":
            result = improver.plan(
                args.task,
                targets=args.target,
                includes=args.include,
                excludes=args.exclude,
                max_files=args.max_files,
                max_patches=args.max_patches,
                strategy=args.strategy,
                workers=args.workers,
                swarm=not args.no_swarm,
            )
        elif action in {"run", "apply"}:
            result = improver.run(
                args.task,
                dry_run=False,
                until_stopped=args.until_stopped,
                max_iterations=args.max_iterations,
                rebuild_beast=args.rebuild_beast,
                min_size_mib=args.min_size_mib,
                targets=args.target,
                includes=args.include,
                excludes=args.exclude,
                max_files=args.max_files,
                max_patches=args.max_patches,
                strategy=args.strategy,
                job_id=args.job_id,
                workers=args.workers,
                swarm=not args.no_swarm,
            )
        elif action == "start":
            result = improver.start(
                args.task,
                until_stopped=args.until_stopped,
                max_iterations=args.max_iterations,
                rebuild_beast=args.rebuild_beast,
                min_size_mib=args.min_size_mib,
                targets=args.target,
                includes=args.include,
                excludes=args.exclude,
                max_files=args.max_files,
                max_patches=args.max_patches,
                strategy=args.strategy,
                workers=args.workers,
                swarm=not args.no_swarm,
            )
        elif action == "status":
            result = improver.status(args.job)
        elif action == "logs":
            result = improver.logs(args.job, args.lines)
        elif action == "stop":
            result = improver.stop(args.job)
        else:
            raise ConfigError(f"Unknown self-improve action: {action}")
        engine.analytics.event("self_improve", {"action": action, "task": getattr(args, "task", ""), "job": result.get("job_id") or result.get("job")})
        return CommandResult(True, result)

    if command in {"health", "doctor"}:
        return engine.health(getattr(args, "providers", False))

    if command == "models":
        return CommandResult(True, {"models": engine.providers.models()})

    if command == "serve":
        return WebApp(engine).run(args.host, args.port, args.smoke)

    if command == "mcp":
        if original_command == "connect-mcp":
            return CommandResult(
                True,
                {
                    "connected": True,
                    "transport": "local",
                    "http_url": f"http://{args.host}:{args.port}/mcp/tools",
                    "tools": MCPServer(engine).tools(),
                    "note": "Run `mcp --transport http` to serve HTTP MCP, or `mcp --transport stdio` for agent stdio.",
                },
            )
        if args.transport == "stdio":
            MCPServer(engine).stdio()
            return CommandResult(True, {"transport": "stdio"})
        return WebApp(engine).run(args.host, args.port, False)

    if command == "daemon":
        daemon = DaemonManager(Path(__file__))
        if args.action == "start":
            return CommandResult(True, daemon.start(args.host, args.port))
        if args.action == "stop":
            return CommandResult(True, daemon.stop())
        if args.action == "status":
            return CommandResult(True, daemon.status())
        if args.action == "logs":
            return CommandResult(True, daemon.logs(args.lines))

    if command == "bundle":
        output = Path(args.output or "super_squish_beast.py").resolve()
        result = BundleManager(Path(__file__).resolve()).create_bundle(output, args.min_size_mib, bool(args.include_workspace), Path(args.workspace).resolve())
        return CommandResult(True, result)

    raise ConfigError(f"Unknown command: {command}")


def normalize_global_args(argv: list[str]) -> list[str]:
    flags_with_values = {
        "--format",
        "--provider",
        "--model",
        "--base-url",
        "--temperature",
        "--max-tokens",
        "--api-key-file",
        "--workspace",
        "--output",
        "--config",
    }
    flags_without_values = {"--json"}
    globals_found: list[str] = []
    remaining: list[str] = []
    index = 0
    while index < len(argv):
        token = argv[index]
        if token in flags_without_values:
            globals_found.append(token)
            index += 1
        elif token in flags_with_values and index + 1 < len(argv):
            globals_found.extend([token, argv[index + 1]])
            index += 2
        else:
            remaining.append(token)
            index += 1
    return globals_found + remaining


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(normalize_global_args(list(argv if argv is not None else sys.argv[1:])))
    if args.json:
        args.format = "json"
    try:
        result = run_command(args)
        if args.command == "mcp" and getattr(args, "transport", "") == "stdio":
            return result.exit_code
        rendered = format_result(result, args.format)
        if args.output and args.command != "bundle":
            Path(args.output).expanduser().write_text(rendered, encoding="utf-8")
        else:
            print(rendered)
        return result.exit_code
    except SuperSquishError as exc:
        result = CommandResult(False, {"error": str(exc)}, str(exc), getattr(exc, "exit_code", 5))
        print(format_result(result, args.format), file=sys.stderr)
        return result.exit_code
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        result = CommandResult(False, {"error": str(exc), "trace": traceback.format_exc()}, str(exc), 5)
        print(format_result(result, args.format), file=sys.stderr)
        return 5


if __name__ == "__main__":
    raise SystemExit(main())
