# Sublime Text Plugins

Custom plugins for Sublime Text (compatible with ST3 and ST4).

## Installation

Copy the `.py` files into your Sublime Text **User** package folder:

| OS      | Path                                                              |
|---------|-------------------------------------------------------------------|
| Linux   | `~/.config/sublime-text/Packages/User/`                           |
| macOS   | `~/Library/Application Support/Sublime Text/Packages/User/`       |
| Windows | `%APPDATA%\Sublime Text\Packages\User\`                           |

Sublime Text loads plugins automatically — no restart needed.

### Key bindings

Open **Preferences > Key Bindings** and add entries to the user keymap file
(`Default (Linux).sublime-keymap` or equivalent for your OS).

---

## swap_words.py — Swap adjacent words

Swaps the word under the cursor with its left or right neighbor.
Supports multiple cursors.

### Suggested key bindings

```json
[
    { "keys": ["ctrl+shift+left"],  "command": "move_word_left" },
    { "keys": ["ctrl+shift+right"], "command": "move_word_right" }
]
```

### Configuration

Edit the variables at the top of the file:

| Variable                     | Default | Description                                                    |
|------------------------------|---------|----------------------------------------------------------------|
| `punctuation_moves_with_word`| `True`  | Treat attached punctuation as part of the word (e.g. `"word,"` moves as one unit). When `False`, only `\w` characters swap and punctuation stays in place. |
| `allow_cross_line`           | `True`  | Allow swapping across line boundaries. When `False`, both words must be on the same line. |
| `debug`                      | `False` | Highlight the affected region instead of performing the swap.  |

---

## ask_ollama.py — Query Ollama from the editor

Select text and ask a locally-running [Ollama](https://ollama.com/) model
about it. The AI response is inserted right below the selection as a
markdown blockquote wrapped in `<!-- ai:start -->` / `<!-- ai:end -->`
comment delimiters.

If nothing is selected, an input panel opens for a free-form question.

### Requirements

- [Ollama](https://ollama.com/) running locally (default `http://localhost:11434`)
- A pulled model (e.g. `ollama pull qwen3.5`).
  Browse the [Ollama model library](https://ollama.com/library) to find one
  that fits your GPU. Model sizes range from ~1 GB (small/quantized) to 50+ GB.
  On first use, a quick panel lists the installed models for you to choose one;
  the selection persists until Sublime Text is restarted.

**Firewall note:** the plugin connects to `localhost`. Some firewalls block
localhost connections (not just external traffic). If the plugin hangs on
"fetching models" or the query never completes, check that your firewall
allows connections to `127.0.0.1:11434`.

### Suggested key bindings

```json
[
    { "keys": ["ctrl+alt+a"], "command": "ask_ollama" }
]
```

### Configuration

Edit the variables at the top of the file:

| Variable       | Default                              | Description                                            |
|----------------|--------------------------------------|--------------------------------------------------------|
| `OLLAMA_BASE`  | `http://localhost:11434`             | Ollama server address.                                 |
| `TIMEOUT_COLD` | `240`                                | Timeout (seconds) when the model is not loaded in RAM. |
| `TIMEOUT_WARM` | `120`                                | Timeout (seconds) when the model is already loaded.    |

### Response format

```markdown
<!-- ai:start -->
**AI** (`qwen3.5`):

The response text appears here.
<!-- ai:end -->
```

The HTML comment delimiters make it easy to search for or programmatically
strip AI responses.

---

## indented_lisp.py — Convert LISP between parenthesized and indented syntax

Converts LISP code between standard parenthesized syntax and an
indentation-based format. Can also execute code via Racket or SBCL.

See [indented-lisp/README.md](indented-lisp/README.md) for detailed
conversion examples and edge cases.

### Requirements

- [Racket](https://racket-lang.org/) (`sudo apt install racket`) or
  [SBCL](http://www.sbcl.org/) (`sudo apt install sbcl`) for code execution.
  Conversion between formats works without a runtime.

### Installation

Copy `indented-lisp/indented_lisp.py` into your Sublime Text **User**
package folder (see table at the top of this README).

### Suggested key bindings

```json
[
    { "keys": ["ctrl+shift+l"],       "command": "run_lisp" },
    { "keys": ["ctrl+alt+l"], "command": "transform_lisp" }
]
```

### Commands

| Command          | Description                                                         |
|------------------|---------------------------------------------------------------------|
| `run_lisp`       | Execute selected LISP code (auto-converts from indented if needed). |
| `transform_lisp` | Toggle between parenthesized and indented form (with roundtrip check). |
| `ast_lisp`       | Show tokenized form and AST of the selection (debug).               |

### Configuration

Edit the variable at the top of the file:

| Variable       | Default    | Description                          |
|----------------|------------|--------------------------------------|
| `LISP_DIALECT` | `"racket"` | LISP runtime: `"racket"` or `"CL"`. |

### Quick example

```lisp
(let ((x 1) (y 2)) (+ x y))
```

```
let
    ·
        x 1
        y 2
    + x y
```

### Tests

```bash
cd indented-lisp/
python3 test_indented_lisp.py
```
