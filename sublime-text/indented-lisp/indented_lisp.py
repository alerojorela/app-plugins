"""Indented LISP — Sublime Text plugin.

Converts LISP code between parenthesized syntax and an indentation-based
format, and optionally executes it via Racket or SBCL.

SETUP
    # Install a LISP runtime
    sudo apt-get install racket        # Racket
    sudo apt-get install sbcl          # Common Lisp (SBCL)

    # Copy this file into your Sublime Text User package:
    #   Linux:   ~/.config/sublime-text/Packages/User/
    #   macOS:   ~/Library/Application Support/Sublime Text/Packages/User/
    #   Windows: %APPDATA%/Sublime Text/Packages/User/

    # Add key bindings (Preferences > Key Bindings):
    { "keys": ["ctrl+l"],       "command": "run_lisp" }
    { "keys": ["ctrl+shift+l"], "command": "transform_lisp" }

INDENTATION FORMAT

    Parenthesized              Indented
    ─────────────              ────────
    (pred a1 a2 ...)      →   pred a1 a2 ...
    (pred (sub ...) ...)  →   pred
                                   sub ...
                                   ...

    Special markers:
    ·                     →   Empty wrapper ().  Children indented below
                              become wrapped in an extra ().
    '(...)                →   Opaque quoted expression (kept as one token).
    ; comment             →   Preserved in indented form, stripped on
                              reconversion to parenthesized.

KNOWN LIMITATIONS

    1. COMMENTS: Preserved in indented form but stripped when converting
       back to parenthesized (because ; comments out the rest of the line,
       which breaks single-line output).

    2. INLINE SUB-EXPRESSIONS: (pred arg1 (sub arg2) arg3) forces the
       sub-expression onto its own indented line.

    3. READER MACROS: Only ' (quote) is handled as an opaque prefix.
       Other reader macros (`, ,, ,@, #', #(, etc.) are treated as
       separate atoms.
"""

import re
import shutil
import subprocess

import sublime
import sublime_plugin

# LISP dialect used for code execution: "racket" or "CL" (SBCL).
LISP_DIALECT = "racket"

# Indentation style for render_indent output:
#   "expanded" — one element per line (predicate alone on head line)
#   "compact"  — atoms share the head line until the first sub-expression
INDENT_STYLE = "expanded"


# ---------------------------------------------------------------------------
# AST types
# ---------------------------------------------------------------------------

class BracketList(list):
    """A [...] expression in the AST.  Behaves like list but is
    distinguishable from tuple (which represents parenthesized exprs)."""
    pass


class Comment(str):
    """A ;-comment in the AST.  Behaves like str but is distinguishable
    from atoms so render/serialize can handle it specially."""
    pass


def _is_collection(node):
    """True if *node* is a paren-expr (tuple) or bracket-expr (BracketList)."""
    return isinstance(node, (tuple, BracketList))


def _render_sexpr(node):
    """Render any AST node as a flat parenthesized string."""
    if isinstance(node, Comment):
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, BracketList):
        inner = [_render_sexpr(c) for c in node if not isinstance(c, Comment)]
        return "[" + " ".join(inner) + "]"
    if isinstance(node, tuple):
        inner = [_render_sexpr(c) for c in node if not isinstance(c, Comment)]
        return "(" + " ".join(inner) + ")"
    return str(node)


# ---------------------------------------------------------------------------
# Tokenizer
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"""
    "(?:\\.|[^\\"])*"       # string literal (with escape handling)
    |;.*                    # comment (to end of line)
    |[()\[\]]               # parenthesis or bracket
    |[^\s;()\[\]"]+         # symbol / number / everything else
""", re.VERBOSE)


def _reconstruct(tokens):
    """Join tokens into a source-like string with correct spacing."""
    parts = []
    for tok in tokens:
        if parts:
            prev = parts[-1]
            # no space after openers or quote prefix
            if prev[-1] in ("(", "[", "'"):
                pass
            # no space before closers
            elif tok in (")", "]"):
                pass
            else:
                parts.append(" ")
        parts.append(tok)
    return "".join(parts)


def _merge_quoted(tokens):
    """Merge ``'`` followed by ``(...)`` or ``[...]`` into one opaque token.
    Also merges ``'symbol`` when ``'`` is a standalone token."""
    result = []
    i = 0
    while i < len(tokens):
        if (tokens[i] == "'" and i + 1 < len(tokens)
                and tokens[i + 1] in ("(", "[")):
            # Collect '(...) or '[...] respecting depth
            depth = 0
            j = i + 1
            has_comment = False
            while j < len(tokens):
                if tokens[j].startswith(";"):
                    has_comment = True
                if tokens[j] in ("(", "["):
                    depth += 1
                elif tokens[j] in (")", "]"):
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                j += 1
            if has_comment:
                # comment inside quoted expr — can't merge safely
                result.append(tokens[i])
                i += 1
            else:
                result.append(_reconstruct(tokens[i:j]))
                i = j
        elif (tokens[i] == "'" and i + 1 < len(tokens)
              and tokens[i + 1] not in ("(", "[", ")", "]")
              and not tokens[i + 1].startswith(";")):
            # 'symbol
            result.append("'" + tokens[i + 1])
            i += 2
        else:
            result.append(tokens[i])
            i += 1
    return result


def tokenize(code, strip_comments=True):
    """Tokenize LISP source into a flat list of strings.

    Handles string literals (kept with quotes), comments, parentheses,
    brackets, and arbitrary symbols.  Comments are stripped by default;
    pass *strip_comments=False* to keep them.  Quoted expressions like
    ``'(1 2 3)`` are merged into single opaque tokens.
    """
    tokens = []
    has_comments = False
    for m in _TOKEN_RE.finditer(code):
        tok = m.group(0)
        if tok.startswith(";"):
            has_comments = True
            if not strip_comments:
                tokens.append(tok)
            continue
        tokens.append(tok)
    tokens = _merge_quoted(tokens)
    return tokens, has_comments


# ---------------------------------------------------------------------------
# Parser — tokens → AST
# ---------------------------------------------------------------------------

def parse_lisp(code):
    """Parse parenthesized LISP *code* into a nested AST.

    Returns a tuple of top-level expressions.  Each ``(...)`` becomes a
    ``tuple``, each ``[...]`` becomes a `BracketList`, atoms remain
    ``str``, and comments become ``Comment``.
    """
    tokens, has_comments = tokenize(code, strip_comments=False)

    def parse(tokens):
        if not tokens:
            raise SyntaxError("Unexpected end of input")
        tok = tokens.pop(0)

        if tok.startswith(";"):
            return Comment(tok)

        if tok in ("(", "["):
            closer = ")" if tok == "(" else "]"
            children = []
            while True:
                if not tokens:
                    raise SyntaxError(f"Unclosed '{tok}'")
                if tokens[0] == closer:
                    tokens.pop(0)
                    break
                children.append(parse(tokens))
            return tuple(children) if tok == "(" else BracketList(children)

        if tok in (")", "]"):
            raise SyntaxError(f"Unexpected '{tok}'")

        return tok  # atom (string literals keep their quotes)

    ast = []
    while tokens:
        ast.append(parse(tokens))
    return tuple(ast), has_comments


# ---------------------------------------------------------------------------
# AST → indented text
# ---------------------------------------------------------------------------

def _bracket_inline(node):
    """If *node* is a BracketList, return its inline ``[a b]`` or
    ``[(pred x) y]`` representation.  Otherwise return None."""
    if isinstance(node, BracketList):
        inner = [_render_sexpr(c) for c in node if not isinstance(c, Comment)]
        return "[" + " ".join(inner) + "]"
    return None


def render_indent(ast):
    """Render a parsed AST as indentation-based text.

    Rules:
    * Atoms on the head line until the first sub-expression.
    * After the first sub-expression, each remaining atom gets its own line.
    * BracketLists always render inline as ``[x 1]`` or ``[(pred x) y]``.
    * Sub-expressions (tuple) recurse one level deeper.
    * ``·`` marks wrapper-only nodes (no atoms, only collection children).
    * Single-atom tuples like ``(x)`` render as ``·`` + ``x``.
    * Comments are appended to the previous output line.
    """
    lines = []

    def render_node(node, level=0):
        if isinstance(node, str):
            # bare atom or comment at top level
            lines.append("\t" * level + node)
            return

        children = list(node)

        # Structural children (non-comment) for analysis
        structural = [c for c in children if not isinstance(c, Comment)]

        if not structural:
            # Empty expression () or only comments → emit ·
            lines.append("\t" * level + "·")
            for c in children:
                if isinstance(c, Comment):
                    lines[-1] += "   " + c
            return

        # -- All inline brackets --
        inlines = [_bracket_inline(c) for c in structural]
        if all(i is not None for i in inlines):
            if len(structural) > 1:
                # Multiple brackets → one line (reconversion wraps in ())
                lines.append("\t" * level + " ".join(inlines))
            else:
                # Single bracket → needs · wrapper
                lines.append("\t" * level + "·")
                lines.append("\t" * (level + 1) + inlines[0])
            for c in children:
                if isinstance(c, Comment):
                    lines[-1] += "   " + c
            return

        has_atoms = any(isinstance(c, str) and not isinstance(c, Comment)
                        for c in structural)

        # -- Single-atom tuple: (x) → · + x --
        if (isinstance(node, tuple) and len(structural) == 1
                and isinstance(structural[0], str)):
            lines.append("\t" * level + "·")
            lines.append("\t" * (level + 1) + structural[0])
            for c in children:
                if isinstance(c, Comment):
                    lines[-1] += "   " + c
            return

        # -- Wrapper-only: all children are collections, no atoms → · --
        if not has_atoms:
            lines.append("\t" * level + "·")
            for child in children:
                if isinstance(child, Comment):
                    lines[-1] += "   " + child
                    continue
                inline = _bracket_inline(child)
                if inline is not None:
                    lines.append("\t" * (level + 1) + inline)
                else:
                    render_node(child, level + 1)
            return

        # -- Normal flow: mix of atoms and collections --
        line = []
        shifted = 0
        expanded = (INDENT_STYLE == "expanded")

        for child in children:
            if isinstance(child, Comment):
                if lines:
                    lines[-1] += "   " + child
                continue

            inline = _bracket_inline(child)
            if inline is not None:
                if shifted:
                    if line:
                        lines.append("\t" * (level + 1) + " ".join(line))
                        line = []
                    lines.append("\t" * (level + 1) + inline)
                else:
                    line.append(inline)
                    if expanded:
                        lines.append("\t" * level + " ".join(line))
                        line = []
                        shifted = 1
                continue

            if _is_collection(child):
                if line:
                    lines.append("\t" * (level + shifted) + " ".join(line))
                    line = []
                render_node(child, level + 1)
                shifted = 1
            else:
                if shifted:
                    if line:
                        lines.append("\t" * (level + 1) + " ".join(line))
                        line = []
                    lines.append("\t" * (level + 1) + child)
                else:
                    line.append(child)
                    if expanded:
                        lines.append("\t" * level + " ".join(line))
                        line = []
                        shifted = 1

        if line:
            lines.append("\t" * (level + shifted) + " ".join(line))

    for expr in ast:
        render_node(expr)

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Indented text → parenthesized LISP
# ---------------------------------------------------------------------------

def _parse_line_tokens(content):
    """Split an indented-format line into tokens, preserving ``[...]``
    groups, quoted expressions ``'(...)``, strings, and comments."""
    result = []
    i = 0
    while i < len(content):
        ch = content[i]
        if ch.isspace():
            i += 1
        elif ch == ";":
            # comment: capture rest of line
            result.append(content[i:])
            break
        elif ch == "'" and i + 1 < len(content) and content[i + 1] in ("(", "["):
            # quoted expression: '(...) or '[...]
            opener = content[i + 1]
            closer = ")" if opener == "(" else "]"
            depth = 0
            j = i + 1
            while j < len(content):
                if content[j] == opener:
                    depth += 1
                elif content[j] == closer:
                    depth -= 1
                    if depth == 0:
                        j += 1
                        break
                elif content[j] == '"':
                    # skip string literal inside quoted expr
                    j += 1
                    while j < len(content) and content[j] != '"':
                        if content[j] == '\\' and j + 1 < len(content):
                            j += 1
                        j += 1
                j += 1
            result.append(content[i:j])
            i = j
        elif ch == "[":
            depth, j = 1, i + 1
            while j < len(content) and depth > 0:
                if content[j] == "[":
                    depth += 1
                elif content[j] == "]":
                    depth -= 1
                j += 1
            result.append(content[i:j])
            i = j
        elif ch == '"':
            j = i + 1
            while j < len(content):
                if content[j] == "\\" and j + 1 < len(content):
                    j += 2
                    continue
                if content[j] == '"':
                    j += 1
                    break
                j += 1
            result.append(content[i:j])
            i = j
        else:
            j = i
            while j < len(content) and not content[j].isspace() and content[j] not in '[";':
                j += 1
            result.append(content[i:j])
            i = j
    return result


def _indent_level(line):
    """Return the indentation depth of *line* (tab-aware: 1 tab = 1 level,
    spaces are counted by character)."""
    raw = len(line) - len(line.lstrip())
    # if the line uses tabs, count tabs; otherwise count spaces
    tabs = len(line) - len(line.lstrip("\t"))
    if tabs:
        return tabs
    return raw


def convert_to_parentheses(text):
    """Convert indentation-based LISP text back to parenthesized form.

    Algorithm:
    1. Parse lines into a tree based on indentation depth.
    2. Serialize the tree with rules:
       - ``·`` token → wrap children in ``()`` (empty wrapper)
       - Single bracket token, no children → pass through
       - Single non-bracket token, no children → bare atom
       - Everything else → ``(tokens children...)``
       - Comment tokens are stripped.
    """
    raw_lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped:
            raw_lines.append((_indent_level(line), stripped))

    if not raw_lines:
        return ""

    # -- Phase 1: build tree from indentation --
    root_children = []
    stack = [(root_children, -1)]

    for indent, content in raw_lines:
        node = {"tokens": _parse_line_tokens(content), "children": []}

        # pop back to the parent level
        while len(stack) > 1 and stack[-1][1] >= indent:
            stack.pop()

        stack[-1][0].append(node)
        stack.append((node["children"], indent))

    # -- Phase 2: serialize tree → parenthesized LISP --
    def serialize(node):
        tokens = node["tokens"]
        # Separate code tokens from comments
        code_tokens = [t for t in tokens if not t.startswith(";")]
        child_strs = [s for s in (serialize(c) for c in node["children"]) if s]

        # Comment-only node → skip
        if not code_tokens and not child_strs:
            return ""

        # · wrapper: wrap children in () without including ·
        if code_tokens == ["\u00b7"]:
            inner = " ".join(child_strs)
            return "(" + inner + ")"

        # Single bracket token, no children → pass through
        if len(code_tokens) == 1 and code_tokens[0].startswith("[") and not child_strs:
            return code_tokens[0]

        # Single non-bracket token, no children → bare atom
        if len(code_tokens) == 1 and not child_strs:
            return code_tokens[0]

        # Multi-token or has children → wrap in ()
        token_str = " ".join(code_tokens)
        inner = token_str
        if child_strs:
            if inner:
                inner += " " + " ".join(child_strs)
            else:
                inner = " ".join(child_strs)
        return "(" + inner + ")"

    parts = [s for s in (serialize(n) for n in root_children) if s]
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Normalization (for roundtrip comparison)
# ---------------------------------------------------------------------------

def normalize(code):
    """Normalize LISP code for comparison.

    Tokenizes (stripping comments, merging quotes), converts brackets
    to parens, strips single-atom wrappers ``(x)`` → ``x``, and
    reconstructs with correct spacing.
    """
    tokens, _ = tokenize(code)
    # Convert brackets to parens
    tokens = ["(" if t == "[" else ")" if t == "]" else t for t in tokens]
    # Strip single-atom paren wrappers on the token list
    changed = True
    while changed:
        changed = False
        new_tokens = []
        i = 0
        while i < len(tokens):
            if (i + 2 < len(tokens)
                    and tokens[i] == "("
                    and tokens[i + 2] == ")"
                    and tokens[i + 1] not in ("(", ")")):
                new_tokens.append(tokens[i + 1])
                i += 3
                changed = True
            else:
                new_tokens.append(tokens[i])
                i += 1
        tokens = new_tokens
    return _reconstruct(tokens)


# ---------------------------------------------------------------------------
# Detection helper
# ---------------------------------------------------------------------------

def is_parenthesized(text):
    """Return True if *text* looks like parenthesized LISP (starts with
    ``(`` or ``[``), False if it looks like indented format."""
    first = text.strip()
    if not first:
        return False
    return first[0] in "(["


def _has_comments(text):
    """Return True if *text* contains LISP comments (``;``)."""
    for line in text.split("\n"):
        stripped = line.lstrip()
        if stripped.startswith(";"):
            return True
        # inline comment (not inside a string)
        in_string = False
        for ch in stripped:
            if ch == '"':
                in_string = not in_string
            elif ch == ";" and not in_string:
                return True
    return False


# ---------------------------------------------------------------------------
# Sublime Text commands
# ---------------------------------------------------------------------------

class RunLispCommand(sublime_plugin.TextCommand):
    """Execute selected LISP code via Racket or SBCL and insert output.

    Auto-detects the dialect from keywords in the code.  If execution
    fails, retries with the other dialect (when available).
    """

    def run(self, edit):
        for region in reversed(list(self.view.sel())):
            if region.empty():
                region = self.view.line(region)
            text = self.view.substr(region)
            if not text.strip():
                continue

            # auto-convert from indented form if needed
            code = text
            if not is_parenthesized(code):
                code = convert_to_parentheses(code)

            dialect = detect_dialect(code) or LISP_DIALECT
            stdout, stderr = self._execute(code, dialect)

            # If failed, try the other dialect
            if stderr:
                other = "CL" if dialect == "racket" else "racket"
                if _runtime_available(other):
                    alt_out, alt_err = self._execute(code, other)
                    if alt_out and not alt_err:
                        stdout, stderr = alt_out, alt_err
                        dialect = other

            # Build result as comments — inserted after the original code
            insert_pt = region.end()
            if stderr:
                label = f"; error ({dialect}):"
                body = "\n".join("; " + l for l in stderr.strip().splitlines())
                msg = f"\n{label}\n{body}"
            elif stdout:
                label = "" if dialect == LISP_DIALECT else f"  ({dialect})"
                body = "\n".join("; " + l for l in stdout.splitlines())
                msg = f"\n{body}{label}"
            else:
                msg = "\n; (no output)"

            self.view.insert(edit, insert_pt, msg)

    @staticmethod
    def _execute(code, dialect):
        if dialect == "CL":
            code = f"(progn {code})"
        return run_code(code, dialect)


class TransformLispCommand(sublime_plugin.TextCommand):
    """Toggle selected code between parenthesized and indented form.

    The replacement is only performed if the conversion is reversible
    (roundtrip check).  If the source contains comments, a warning is
    shown because they are stripped during reconversion.
    """

    def run(self, edit):
        for region in reversed(list(self.view.sel())):
            if region.empty():
                region = self.view.line(region)
            text = self.view.substr(region)
            if not text.strip():
                continue

            warn_comments = _has_comments(text)

            if is_parenthesized(text):
                ast, _ = parse_lisp(text)
                output = render_indent(ast)
                norm1 = normalize(text)
                norm2 = normalize(convert_to_parentheses(output))
            else:
                output = convert_to_parentheses(text)
                norm1 = normalize(output)
                ast, _ = parse_lisp(output)
                norm2 = normalize(convert_to_parentheses(render_indent(ast)))

            if norm1 == norm2:
                commented = "\n".join(";; " + l for l in text.splitlines())
                self.view.replace(edit, region, commented + "\n" + output)
                if warn_comments:
                    sublime.status_message(
                        "indented-lisp: comments were stripped during conversion"
                    )
            else:
                self.view.insert(
                    edit, region.end(),
                    f"\n; mismatch\n;\t{norm1}\n;\t{norm2}",
                )


class AstLispCommand(sublime_plugin.TextCommand):
    """Show tokenized form and AST of the selected LISP code (debug)."""

    def run(self, edit):
        for region in self.view.sel():
            if region.empty():
                region = self.view.line(region)
            text = self.view.substr(region)
            if not text.strip():
                continue
            try:
                tokens, _ = tokenize(text)
                ast, _ = parse_lisp(text)
                indented = render_indent(ast)
                out = f"\n{tokens}\n{ast}\n{indented}\n"
            except Exception as e:
                out = f"\n{e}\n"
            self.view.insert(edit, region.end(), out)


# ---------------------------------------------------------------------------
# LISP execution
# ---------------------------------------------------------------------------

_CL_KEYWORDS = re.compile(
    r'\b(?:defun|defvar|defparameter|setf|setq|progn|dotimes|dolist'
    r'|funcall|princ|prin1|terpri)\b|format\s+t\b'
)
_RACKET_KEYWORDS = re.compile(
    r'\b(?:define|for/list|for/fold|for/vector|in-range|in-list'
    r'|displayln|println|require|provide|struct)\b|#lang\b'
)


def detect_dialect(code):
    """Guess dialect from keywords.  Returns "racket", "CL", or None."""
    has_cl = bool(_CL_KEYWORDS.search(code))
    has_rkt = bool(_RACKET_KEYWORDS.search(code))
    if has_cl and not has_rkt:
        return "CL"
    if has_rkt and not has_cl:
        return "racket"
    return None


def _runtime_available(dialect):
    """Check whether the runtime binary is on PATH."""
    binary = "racket" if dialect == "racket" else "sbcl"
    return shutil.which(binary) is not None


def run_code(code, dialect=None):
    """Execute LISP *code* as a string and return (stdout, stderr)."""
    dialect = dialect or LISP_DIALECT
    if dialect == "racket":
        cmd = ["racket", "-e", code]
    else:
        cmd = ["sbcl", "--noinform", "--non-interactive", "--eval", code]
    result = subprocess.run(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    return result.stdout, result.stderr


def eval_expression(expression, dialect=None):
    """Evaluate a single LISP expression and return (stdout, stderr)."""
    dialect = dialect or LISP_DIALECT
    if dialect == "racket":
        code = expression
    else:
        code = f"(progn (write {expression}))"
    return run_code(code, dialect)
