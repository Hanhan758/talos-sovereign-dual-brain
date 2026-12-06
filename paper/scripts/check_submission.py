"""Static checks for the TeX dialect used by this paper; no TeX engine required."""
import argparse
from pathlib import Path
import re
import sys

PAPER = Path(__file__).resolve().parents[1]
COMMAND = re.compile(r"\\(?:[A-Za-z@]+|[^\n])")
CITE_NAME = re.compile(r"\\(?:nocite|[cC]ite(?:alt|alp|author|yearpar|year|num|[tp])?)$")
CITE_ARGS = re.compile(r"\*?\s*(?:\[[^\]]*\]\s*)*\{([^{}]*)\}", re.S)
ENV = re.compile(r"\\(begin|end)\s*\{\s*([\w*@.-]+)\s*\}")
COND = re.compile(r"\\(?:ifdefined\s*\\(\w+)|(iftrue|iffalse|else|fi)\b)")
BIBKEY = re.compile(r"^\s*@(?!(?:string|comment|preamble)\b)[a-zA-Z]+\s*[({]\s*([^\s,]+)\s*,", re.M | re.I)
IDENTITY = re.compile(r"\b(?:TALOS(?:[\s~{}\\]+Research)?|Hanhan758|Han[\s~{}\\]+Haaper|Haaper)\b|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", re.I)
REPOSITORY = re.compile(r"(?:github\.com|gitlab\.com|bitbucket\.org|codeberg\.org|github\.io|"
                        r"(?:git|ssh)://|https?://[^\s{}]+\.git\b)", re.I)
LOCAL_PATH = re.compile(r"(?<![\w/:])/(?:Users|home|private|tmp|mnt|Volumes|var|opt|root|"
                        r"usr|etc|workspace|workspaces|data|srv|Applications)/|(?<!\w)[A-Za-z]:[\\/]|file://",
                        re.I)


def blank(text):
    return re.sub(r"[^\n]", " ", text)


def syntax_text(source):
    """Mask comments and literal bodies, retaining line numbers and verbatim environment names."""
    parts = []
    pos = 0
    while pos < len(source):
        char = source[pos]
        if char == "%":
            end = source.find("\n", pos)
            if end < 0:
                end = len(source)
            parts.append(blank(source[pos:end]))
            pos = end
        elif char == "\\":
            token = COMMAND.match(source, pos)
            if not token:
                parts.append(char)
                pos += 1
                continue
            env = ENV.match(source, pos)
            if env and env.group(1) == "begin" and env.group(2) in {"verbatim", "verbatim*"}:
                parts.append(env.group())
                pos = env.end()
                marker = "\\end{" + env.group(2) + "}"
                end = source.find(marker, pos)
                end = len(source) if end < 0 else end
                parts.append(blank(source[pos:end]))
                pos = end
                continue
            if token.group() == r"\verb":
                start = token.end()
                if source[start:start + 1] == "*":
                    start += 1
                if start < len(source) and not source[start].isspace():
                    end = source.find(source[start], start + 1)
                    if end >= 0 and "\n" not in source[start:end]:
                        parts.append(blank(source[pos:end + 1]))
                        pos = end + 1
                        continue
            parts.append(token.group())
            pos = token.end()
        else:
            parts.append(char)
            pos += 1
    return "".join(parts)


def project(text, mode, payload=None):
    """Select the same edition switches used in main.tex; preserve source locations."""
    if payload is None:
        payload = text
    switches = {"ISANONYMOUS": mode == "anonymous", "ISARXIV": mode == "arxiv"}
    stack, parts, errors = [], [], []
    active, pos = True, 0
    for token in COMMAND.finditer(text):
        if token.start() < pos:
            continue
        match = COND.match(text, token.start())
        if not match:
            continue
        chunk = payload[pos:match.start()]
        parts.extend([chunk if active else blank(chunk), blank(match.group())])
        symbol, op = match.groups()
        if symbol or op in ("iftrue", "iffalse"):
            if symbol and symbol not in switches:
                errors.append((match.start(), "unknown edition switch " + symbol))
            condition = switches.get(symbol, op == "iftrue")
            stack.append((active, condition, False, match.start()))
            active = active and condition
        elif not stack:
            errors.append((match.start(), "unmatched " + op))
        elif op == "else":
            parent, condition, seen_else, at = stack[-1]
            if seen_else:
                errors.append((match.start(), "duplicate else"))
            stack[-1] = (parent, condition, True, at)
            active = parent and not condition
        else:
            active = stack.pop()[0]
        pos = match.end()
    parts.append(payload[pos:] if active else blank(payload[pos:]))
    errors.extend((at, "unclosed conditional") for _, _, _, at in stack)
    return "".join(parts), errors


def structure(text):
    errors, stack = [], []
    for token in re.finditer(r"\\(?:[A-Za-z@]+|[^\n])|[{}]", text):
        cmd = token.group()
        if cmd == "{":
            stack.append(("brace", token.start()))
        elif cmd == "}":
            if stack and stack[-1][0] == "brace":
                stack.pop()
            else:
                errors.append((token.start(), "unmatched closing brace"))
        elif cmd in (r"\begin", r"\end"):
            env = ENV.match(text, token.start())
            if not env:
                errors.append((token.start(), "missing environment name"))
            elif cmd == r"\begin":
                stack.append(("environment " + env.group(2), token.start()))
            elif stack and stack[-1][0] == "environment " + env.group(2):
                stack.pop()
            else:
                errors.append((token.start(), "unexpected end of " + env.group(2)))
    errors.extend((at, "unclosed " + name) for name, at in stack)
    return errors


def anonymity(text):
    errors = []
    for pattern, label in ((IDENTITY, "author identity"), (REPOSITORY, "repository link"),
                           (LOCAL_PATH, "local path")):
        errors.extend((m.start(), label + " in anonymous edition") for m in pattern.finditer(text))
    for match in re.finditer(r"\\author\s*\{", text):
        # Any nested command or additional author also fails this conservative whitelist.
        if not re.match(r"(?:anonymous(?:\s+(?:authors?|submission))?\s*)?\}", text[match.end():].lstrip(), re.I):
            errors.append((match.start(), "named or malformed author in anonymous edition"))
    for match in re.finditer(r"\bpdfauthor\s*=\s*(?:\{([^{}]*)\}|([^,}\n]+))", text, re.I):
        name = (match.group(1) or match.group(2) or "").strip().casefold()
        if name not in ("", "anonymous", "anonymous authors", "anonymous submission"):
            errors.append((match.start(), "identifying PDF author metadata"))
    return errors


def check(paper, mode):
    keys = set(BIBKEY.findall((paper / "references.bib").read_text(encoding="utf-8")))
    diagnostics = []
    if not (paper / "main.tex").is_file():
        diagnostics.append("main.tex: missing submission entry point")
    for path in sorted(paper.rglob("*.tex")):
        raw = path.read_text(encoding="utf-8")
        text = syntax_text(raw)
        active, errors = project(text, mode)
        errors += structure(text)
        if active != text:
            errors += structure(active)
        for token in COMMAND.finditer(text):
            if not CITE_NAME.fullmatch(token.group()):
                continue
            args = CITE_ARGS.match(text, token.end())
            if not args:
                errors.append((token.start(), "malformed citation"))
                continue
            for key in map(str.strip, args.group(1).split(",")):
                if key not in keys and not (token.group() == r"\nocite" and key == "*"):
                    errors.append((token.start(), "unknown citation " + (key or "(empty)")))
        for m in re.finditer(r"\\(?:input|include)\s*\{([^{}]+)\}", active):
            target = paper / m.group(1)
            if not target.suffix:
                target = target.with_suffix(".tex")
            if not target.resolve().is_relative_to(paper.resolve()) or not target.is_file():
                errors.append((m.start(), "missing or external TeX input"))
        if mode == "anonymous":
            # Comments and verbatim text can identify authors in distributed sources.
            # Only actual TeX conditionals may select an edition.
            visible, _ = project(text, mode, raw)
            errors += anonymity(visible)
        for at, reason in sorted(set(errors)):
            line = raw.count("\n", 0, at) + 1
            diagnostics.append(f"{path.relative_to(paper)}:{line}: {reason}")
    return diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", required=True, choices=("arxiv", "anonymous"))
    mode = parser.parse_args().mode
    errors = check(PAPER, mode)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print(f"{mode}: {sum(1 for _ in PAPER.rglob('*.tex'))} TeX files checked.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
