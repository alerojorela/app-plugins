import sublime
import sublime_plugin
import json
import threading
from urllib.request import Request, urlopen
from urllib.error import URLError

# Ollama API endpoints. Change the host/port if Ollama runs elsewhere.
OLLAMA_BASE = "http://localhost:11434"
OLLAMA_URL = f"{OLLAMA_BASE}/api/generate"
OLLAMA_TAGS_URL = f"{OLLAMA_BASE}/api/tags"
OLLAMA_PS_URL = f"{OLLAMA_BASE}/api/ps"

# Maximum seconds to wait for a response before giving up.
# The first query is slower because Ollama needs to load the model into RAM.
TIMEOUT_COLD = 240
TIMEOUT_WARM = 120

# Markers used to wrap the AI response in the buffer.
RESPONSE_PREFIX = "\n\n<!-- ai:start -->\n**AI** (`{model}`):\n\n"
RESPONSE_SUFFIX = "\n<!-- ai:end -->\n"

# Session state: selected model and request guard.
_selected_model = None
_busy = False


def get_available_models():
    """Fetch the list of available model names from Ollama.

    Returns a list of model name strings.
    Raises URLError if the server is unreachable.
    """
    req = Request(OLLAMA_TAGS_URL, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=6) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        return [m["name"] for m in body.get("models", [])]


def is_model_loaded(model):
    """Check whether a model is currently loaded in RAM via /api/ps.

    Returns True if loaded, False otherwise (including on connection errors).
    """
    try:
        req = Request(OLLAMA_PS_URL, headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=4) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            loaded = [m["name"] for m in body.get("models", [])]
            base_names = [n.split(":")[0] for n in loaded]
            return model in loaded or model in base_names
    except Exception:
        return False


def format_response(text, model):
    """Wrap the AI response in HTML comment delimiters.

    The block is delimited by <!-- ai:start --> / <!-- ai:end --> for easy
    programmatic removal.
    """
    return RESPONSE_PREFIX.format(model=model) + text.strip() + RESPONSE_SUFFIX


def query_ollama(prompt, model, callback, on_error):
    """Send a prompt to the Ollama REST API in a background thread.

    Calls `callback` with the response text on success, or `on_error`
    with a message on failure. Both callbacks are scheduled on the main
    thread via sublime.set_timeout.
    """
    global _busy

    timeout = TIMEOUT_WARM if is_model_loaded(model) else TIMEOUT_COLD

    payload = json.dumps({
        "model": model,
        "prompt": prompt,
        "stream": False,
    }).encode("utf-8")

    req = Request(OLLAMA_URL, data=payload, headers={"Content-Type": "application/json"})

    try:
        with urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            text = body.get("response", "").strip()
            if text:
                sublime.set_timeout(lambda: callback(text), 0)
            else:
                sublime.set_timeout(lambda: on_error("Ollama returned an empty response."), 0)
    except URLError as e:
        msg = f"Could not reach Ollama at {OLLAMA_URL}.\n{e}"
        sublime.set_timeout(lambda: on_error(msg), 0)
    except json.JSONDecodeError:
        sublime.set_timeout(lambda: on_error("Ollama returned invalid JSON."), 0)
    except Exception as e:
        sublime.set_timeout(lambda: on_error(str(e)), 0)
    finally:
        _busy = False


class AskOllamaCommand(sublime_plugin.TextCommand):
    """Query Ollama about the selected text and insert the response below.

    On first invocation per session, shows a quick panel to pick a model
    from the ones installed in Ollama. The choice persists until Sublime
    Text is restarted.
    """

    def run(self, edit):
        if _busy:
            sublime.error_message(
                "A request to Ollama is already in progress.\n"
                "Please wait for it to finish."
            )
            return

        if _selected_model is None:
            self._select_model()
        else:
            self._prompt_and_query()

    # -- Model selection (first run only) ---------------------------------

    def _select_model(self):
        """Fetch available models in background, then show quick panel."""
        view = self.view
        window = view.window()
        if not window:
            return
        view.set_status("ollama", "Ollama: fetching models\u2026")
        cmd = self

        def fetch():
            models = None
            error = None
            try:
                models = get_available_models()
            except URLError as e:
                error = f"Could not reach Ollama at {OLLAMA_BASE}.\n{e}"
            except Exception as e:
                error = str(e)

            def on_main_thread():
                view.erase_status("ollama")
                if error:
                    sublime.error_message(f"Ollama error:\n\n{error}")
                    return
                if not models:
                    sublime.error_message(
                        "Ollama error:\n\n"
                        "No models available in Ollama.\n"
                        "Install one with:  ollama pull <model>"
                    )
                    return

                def on_select(index):
                    if index == -1:
                        return  # user cancelled
                    global _selected_model
                    _selected_model = models[index]
                    cmd._prompt_and_query()

                window.show_quick_panel(models, on_select)

            sublime.set_timeout(on_main_thread, 0)

        threading.Thread(target=fetch, daemon=True).start()

    # -- Query flow -------------------------------------------------------

    def _prompt_and_query(self):
        """Gather selected text or open an input panel, then query."""
        sel = self.view.sel()
        regions = list(sel)
        selected = "\n".join(self.view.substr(r) for r in regions if not r.empty())

        if selected.strip():
            self._query(selected.strip(), regions[-1])
        else:
            self.view.window().show_input_panel(
                "Ask Ollama:",
                "",
                lambda prompt: self._query(prompt, regions[-1]),
                None,
                None,
            )

    def _query(self, prompt, insert_after_region):
        """Send the prompt and schedule response insertion."""
        global _busy
        _busy = True
        model = _selected_model
        self.view.set_status("ollama", f"Ollama ({model}): thinking\u2026")

        insert_pt = insert_after_region.end()

        def on_success(response_text):
            self.view.erase_status("ollama")
            formatted = format_response(response_text, model)
            self.view.run_command("ask_ollama_insert", {
                "position": insert_pt,
                "text": formatted,
            })

        def on_error(msg):
            self.view.erase_status("ollama")
            sublime.error_message(f"Ollama error:\n\n{msg}")

        thread = threading.Thread(
            target=query_ollama,
            args=(prompt, model, on_success, on_error),
            daemon=True,
        )
        thread.start()


class AskOllamaInsertCommand(sublime_plugin.TextCommand):
    """Internal command to insert text at a given position.

    Sublime Text requires a TextCommand (with an `edit` token) to modify
    a buffer. This is invoked programmatically by AskOllamaCommand after
    the background HTTP call completes.
    """

    def run(self, edit, position, text):
        self.view.insert(edit, position, text)
