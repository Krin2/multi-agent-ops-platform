"""Escáner de secretos sin dependencias externas.

Uso:
    python scripts/check_secrets.py --staged    # archivos en el índice (hook de pre-commit)
    python scripts/check_secrets.py --tracked   # todos los archivos versionados
    python scripts/check_secrets.py --history   # todo el historial de commits

Termina con código 1 si encuentra algo que parece una credencial.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys

SELF = "scripts/check_secrets.py"

# Patrones de credenciales con formato reconocible.
PATTERNS: dict[str, re.Pattern[str]] = {
    "clave estilo OpenAI/Anthropic": re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    "clave de Pinecone": re.compile(r"\bpcsk_[A-Za-z0-9_]{20,}"),
    "clave de Tavily": re.compile(r"\btvly-[A-Za-z0-9_-]{16,}"),
    "clave de Google": re.compile(r"\bAIza[0-9A-Za-z_-]{35}"),
    "token de GitHub": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}"),
    "clave de AWS": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "JWT": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    "clave privada": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----"),
}

# Variables que no deben tener valor en archivos versionados.
SENSITIVE_ASSIGN = re.compile(
    r"^[ \t]*([A-Z0-9_]*(?:API_KEY|SECRET|TOKEN|PASSWORD)(?:_[A-Z0-9_]+)?)[ \t]*=[ \t]*([^\s#]+)",
    re.MULTILINE,
)
# Excepciones documentadas: cuentas demo locales de .env.example.
ALLOWED_ASSIGN = {"DEMO_ADMIN_PASSWORD", "DEMO_USER_PASSWORD"}

FORBIDDEN_NAME = re.compile(r"(^|/)\.env(\.(?!example$)[^/]+)?$")
BINARY_EXT = (".png", ".jpg", ".jpeg", ".gif", ".pdf", ".ico", ".woff", ".woff2")


def git(*args: str) -> str:
    out = subprocess.run(
        ["git", *args], capture_output=True, check=True, encoding="utf-8", errors="replace"
    )
    return out.stdout


def scan_text(label: str, text: str) -> list[str]:
    found = []
    for name, rx in PATTERNS.items():
        if rx.search(text):
            found.append(f"{label}: parece una {name}")
    for m in SENSITIVE_ASSIGN.finditer(text):
        var, value = m.group(1), m.group(2).strip("\"'")
        is_call = "(" in value and not m.group(2).startswith(("'", '"'))  # p. ej. re.compile(...)
        if (
            var not in ALLOWED_ASSIGN
            and value
            and not is_call
            and not value.startswith(("<", "$", "${"))
        ):
            found.append(f"{label}: la variable {var} tiene un valor asignado")
    return found


def scan_files(paths: list[str], reader) -> list[str]:
    problems = []
    for path in paths:
        if path == SELF or path.lower().endswith(BINARY_EXT):
            continue
        if FORBIDDEN_NAME.search(path):
            problems.append(f"{path}: los archivos .env no se versionan (solo .env.example)")
            continue
        problems += scan_text(path, reader(path))
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--staged", action="store_true")
    g.add_argument("--tracked", action="store_true")
    g.add_argument("--history", action="store_true")
    args = ap.parse_args()

    if args.history:
        problems = []
        for commit in git("rev-list", "--all").split():
            paths = git("ls-tree", "-r", "--name-only", commit).splitlines()
            problems += [
                f"[{commit[:8]}] {p}"
                for p in scan_files(paths, lambda p, c=commit: git("show", f"{c}:{p}"))
            ]
        problems = sorted(set(problems))
    elif args.staged:
        paths = git("diff", "--cached", "--name-only", "--diff-filter=ACM").splitlines()
        problems = scan_files(paths, lambda p: git("show", f":{p}"))
    else:
        paths = git("ls-files").splitlines()
        problems = scan_files(paths, lambda p: git("show", f":{p}"))

    if problems:
        print("Posibles secretos detectados:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    print("Sin secretos detectados.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
