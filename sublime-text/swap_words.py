import sublime
import sublime_plugin
import re

debug = False
# debug = True

# Punctuation attached to a word moves with it as a single unit (e.g. "word,"
# swaps as "word,"). When False, only word characters (\w) are swapped and
# surrounding punctuation stays in place.
punctuation_moves_with_word = True

# Allow swapping words across line boundaries. When False, the swap is
# restricted to the same line.
allow_cross_line = True


def find_backward(view, pattern, from_pt, min_pt=0):
    """Find the last match of `pattern` in the range [min_pt, from_pt).

    Replaces the undocumented sublime.REVERSE flag — which is not part of
    Sublime Text's public API (ST2, ST3 nor ST4) — with a portable approach
    based on the standard re module.
    """
    text = view.substr(sublime.Region(min_pt, from_pt))
    match = None
    for m in re.finditer(pattern, text):
        match = m
    if match is None:
        return None
    return sublime.Region(min_pt + match.start(), min_pt + match.end())


def get_token_at(view, region):
    """Return the swappable token at the cursor position.

    When punctuation_moves_with_word is True, expands to include all adjacent
    non-whitespace characters (e.g. "word," becomes one token).
    When False, uses Sublime's word() boundaries (only \\w characters).
    Returns None if the cursor is over whitespace.
    """
    word_region = view.word(region)
    word = view.substr(word_region)
    if not word.strip():
        return None
    if not punctuation_moves_with_word:
        return word_region
    begin = word_region.begin()
    end = word_region.end()
    while begin > 0 and not view.substr(begin - 1).isspace():
        begin -= 1
    while end < view.size() and not view.substr(end).isspace():
        end += 1
    return sublime.Region(begin, end)


def backward_search_limit(view, pt):
    """Return the minimum position for backward searches.

    Skips past empty lines so words can swap across blank-line gaps.
    """
    line = view.line(pt)
    if not allow_cross_line:
        return line.begin()
    prev_pt = line.begin() - 1
    while prev_pt >= 0:
        prev_line = view.line(prev_pt)
        if view.substr(prev_line).strip():
            return prev_line.begin()
        prev_pt = prev_line.begin() - 1
    return 0


def same_line(view, pt1, pt2):
    """Check whether two positions are on the same line."""
    return view.rowcol(pt1)[0] == view.rowcol(pt2)[0]


class MoveWordLeftCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        new_selections = []
        # Process cursors bottom-to-top so earlier edits don't shift later positions
        for region in reversed(list(self.view.sel())):
            original_cursor = sublime.Region(region.begin())
            cursor_pt = region.begin()

            # Not implemented for non-empty selections
            if not region.empty():
                new_selections.append(region)
                continue

            token = get_token_at(self.view, region)
            if token is None:
                new_selections.append(original_cursor)
                continue

            min_pt = backward_search_limit(self.view, token.begin())
            adj_pattern = r'\S+' if punctuation_moves_with_word else r'\w+'

            # Find whitespace immediately before current token
            space_before = find_backward(self.view, r'\s+', token.begin(), min_pt)
            if space_before is None:
                new_selections.append(original_cursor)
                continue

            # Find the previous token beyond that whitespace
            prev_token = find_backward(self.view, adj_pattern, space_before.begin(), min_pt)
            if prev_token is None:
                new_selections.append(original_cursor)
                continue

            if not allow_cross_line and not same_line(self.view, token.begin(), prev_token.begin()):
                new_selections.append(original_cursor)
                continue

            if punctuation_moves_with_word:
                full_region = sublime.Region(prev_token.begin(), token.end())

                if debug:
                    self.view.replace(edit, full_region,
                                      f">{self.view.substr(full_region)}<")
                    continue

                parts = re.split(r'(\s+)', self.view.substr(full_region))
                self.view.replace(edit, full_region, ''.join(reversed(parts)))

                # Token moved left by the length of the previous token + whitespace
                new_position = cursor_pt - len(parts[0]) - len(parts[1])
            else:
                prev_text = self.view.substr(prev_token)
                curr_text = self.view.substr(token)

                if debug:
                    full_region = sublime.Region(prev_token.begin(), token.end())
                    self.view.replace(edit, full_region,
                                      f">{self.view.substr(full_region)}<")
                    continue

                # Swap only word content; replace right first to preserve left positions
                self.view.replace(edit, token, prev_text)
                self.view.replace(edit, prev_token, curr_text)

                new_position = prev_token.begin() + (cursor_pt - token.begin())

            new_selections.append(sublime.Region(new_position))

        self.view.sel().clear()
        for selection in new_selections:
            self.view.sel().add(selection)


class MoveWordRightCommand(sublime_plugin.TextCommand):
    def run(self, edit):
        new_selections = []
        for region in reversed(list(self.view.sel())):
            original_cursor = sublime.Region(region.begin())
            cursor_pt = region.begin()

            if not region.empty():
                new_selections.append(region)
                continue

            token = get_token_at(self.view, region)
            if token is None:
                new_selections.append(original_cursor)
                continue

            adj_pattern = r'\S+' if punctuation_moves_with_word else r'\w+'

            # Find whitespace after current token
            right_space = self.view.find(r'\s+', token.end())
            if not right_space:
                new_selections.append(original_cursor)
                continue

            # Find the next token beyond that whitespace
            next_token = self.view.find(adj_pattern, right_space.end())
            if not next_token:
                new_selections.append(original_cursor)
                continue

            if not allow_cross_line and not same_line(self.view, token.begin(), next_token.begin()):
                new_selections.append(original_cursor)
                continue

            if punctuation_moves_with_word:
                full_region = sublime.Region(token.begin(), next_token.end())

                if debug:
                    self.view.replace(edit, full_region,
                                      f">{self.view.substr(full_region)}<")
                    continue

                parts = re.split(r'(\s+)', self.view.substr(full_region))
                self.view.replace(edit, full_region, ''.join(reversed(parts)))

                # Token moved right by the length of the whitespace + next token
                new_position = cursor_pt + len(parts[1]) + len(parts[2])
            else:
                curr_text = self.view.substr(token)
                next_text = self.view.substr(next_token)

                if debug:
                    full_region = sublime.Region(token.begin(), next_token.end())
                    self.view.replace(edit, full_region,
                                      f">{self.view.substr(full_region)}<")
                    continue

                # Replace right first to preserve left positions
                self.view.replace(edit, next_token, curr_text)
                self.view.replace(edit, token, next_text)

                new_position = cursor_pt + len(next_text) + (next_token.begin() - token.end())

            new_selections.append(sublime.Region(new_position))

        self.view.sel().clear()
        for selection in new_selections:
            self.view.sel().add(selection)
