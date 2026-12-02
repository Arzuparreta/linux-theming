"""Lossless edits and semantic three-way merges for application JSON/JSONC.

Only literal JSON values are read. Comments, unrelated members and formatting
are kept; duplicate keys and invalid documents are never silently normalized.
"""

import json
import re

TOKEN = re.compile(r'\s+|//[^\r\n]*|/\*.*?\*/|"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"|true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|[{}\[\],:]', re.S)
MISSING = object()


def document(text, *, allow_array=False):
    """Return the parsed root and positions of object members, including JSONC."""
    tokens, position = [], 0
    for match in TOKEN.finditer(text):
        if match.start() != position:
            raise ValueError("Unsupported JSON/JSONC syntax; resolve it before connecting.")
        position = match.end()
        tok = match.group(0)
        head = tok[0]
        if head == '/' or head.isspace():
            continue
        tokens.append((tok, match.start(), position))
    if position != len(text):
        raise ValueError("Invalid JSON/JSONC document.")
    if not tokens:
        return {}, {}, None
    index, objects = 0, {}

    def value(path):
        nonlocal index
        if len(path) > 64:
            raise ValueError("JSON settings nesting is too deep to manage safely.")
        if index >= len(tokens):
            raise ValueError("Incomplete JSON/JSONC document.")
        token, start, end = tokens[index]
        index += 1
        if token not in ('{', '['):
            if token == 'true':
                return True, start, end
            if token == 'false':
                return False, start, end
            if token == 'null':
                return None, start, end
            if token[0] == '"' and '\\' not in token:
                return token[1:-1], start, end
            try:
                return json.loads(token), start, end
            except ValueError as exc:
                raise ValueError("Invalid JSON value.") from exc
        mapping = token == '{'
        result, members = ({} if mapping else []), {}
        close = '}' if mapping else ']'
        previous_comma = None
        while index < len(tokens) and tokens[index][0] != close:
            member_start = tokens[index][1]
            if mapping:
                name = tokens[index][0]
                if not name.startswith('"'):
                    raise ValueError("JSON object keys must be quoted strings.")
                name = name[1:-1] if '\\' not in name else json.loads(name)
                if name in result:
                    raise ValueError(f"Duplicate JSON key {name}; resolve it first.")
                index += 1
                if index >= len(tokens) or tokens[index][0] != ':':
                    raise ValueError("Missing JSON member colon.")
                index += 1
                item, vstart, vend = value(path + (name,))
                result[name] = item
            else:
                item, vstart, vend = value(path + (len(result),))
                result.append(item)
            comma = None
            if index < len(tokens) and tokens[index][0] == ',':
                comma = tokens[index][1:]
                index += 1
            elif index >= len(tokens) or tokens[index][0] != close:
                raise ValueError("Missing JSON comma.")
            if mapping:
                members[name] = (member_start, vstart, vend, previous_comma, comma)
            previous_comma = comma
            if comma is None:
                break
        if index >= len(tokens) or tokens[index][0] != close:
            raise ValueError("Unbalanced JSON document.")
        end = tokens[index][2]
        if mapping:
            objects[path] = (members, tokens[index][1], previous_comma)
        index += 1
        return result, start, end

    result, _, _ = value(())
    if index != len(tokens) or not isinstance(result, (dict, list) if allow_array else dict):
        raise ValueError("Expected one JSON settings object.")
    return result, objects, tokens[0][1]


def edit(text, path, wanted, *, allow_array=False):
    """Set or delete one member while keeping all other text unchanged."""
    parsed, objects, _ = document(text, allow_array=allow_array)
    if not objects:
        text = text + '\n{}\n'
        parsed, objects, _ = document(text, allow_array=allow_array)
    parent, key = path[:-1], path[-1]
    if parent not in objects:
        if len(path) == 1:
            raise ValueError("Expected a settings object.")
        node = parsed
        for index, name in enumerate(parent):
            if name not in node:
                return edit(text, path[:index + 1], nested(path[index + 1:], wanted), allow_array=allow_array)
            if not isinstance(node[name], dict):
                raise ValueError(f"{name} must be a JSON object.")
            node = node[name]
        raise ValueError("Unsupported settings nesting.")
    members, close, trailing = objects[parent]
    if key in members:
        start, vstart, vend, previous, comma = members[key]
        if wanted is MISSING:
            if comma:
                return text[:start] + text[comma[1]:]
            if previous:
                return text[:previous[0]] + text[previous[1]:start] + text[vend:]
            return text[:start] + text[vend:]
        return text[:vstart] + json.dumps(wanted, ensure_ascii=False) + text[vend:]
    if wanted is MISSING:
        return text
    if members and not trailing:
        last = next(reversed(members.values()))[2]
        text = text[:last] + ',' + text[last:]
        close += 1
    entry = '\n  ' + json.dumps(key, ensure_ascii=False) + ': ' + json.dumps(wanted, ensure_ascii=False) + '\n'
    return text[:close] + entry + text[close:]


def nested(path, value):
    for key in reversed(path):
        value = {key: value}
    return value


def _lookup(parsed, path):
    current = parsed
    for key in path:
        if isinstance(current, list) and isinstance(key, int) and 0 <= key < len(current):
            current = current[key]
        else:
            current = current.get(key, MISSING) if isinstance(current, dict) else MISSING
    return current


def _apply_spans(text, spans):
    spans.sort(key=lambda item: (item[0], item[1]))
    parts = []
    cursor = 0
    for start, end, replacement in spans:
        if start < cursor:
            return None
        parts.append(text[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(text[cursor:])
    return ''.join(parts)


def update(text, values, *, allow_array=False):
    parsed, objects, _ = document(text, allow_array=allow_array)
    if not values:
        return text
    pending = [(path, wanted) for path, wanted in values.items() if _lookup(parsed, path) != wanted]
    if not pending:
        return text
    if not objects and any(wanted is not MISSING for _, wanted in pending):
        text = text + '\n{}\n'
        parsed, objects, _ = document(text, allow_array=allow_array)

    object_ops = {}
    missing_trees = {}
    fallback_edits = []

    for path, wanted in pending:
        if not path:
            raise ValueError("Unsupported settings nesting.")
        parent, key = path[:-1], path[-1]
        if parent in objects:
            object_ops.setdefault(parent, {})[key] = wanted
            continue
        if len(path) == 1:
            raise ValueError("Expected a settings object.")
        node = parsed
        prefix = ()
        handled = False
        for index, name in enumerate(parent):
            if isinstance(node, list) and allow_array:
                break
            if not isinstance(node, dict):
                raise ValueError("Unsupported settings nesting.")
            if name not in node:
                if wanted is not MISSING:
                    missing_trees.setdefault((prefix, name), []).append((path[index + 1:], wanted))
                handled = True
                break
            if not isinstance(node[name], dict):
                if isinstance(node[name], list) and allow_array:
                    break
                raise ValueError(f"{name} must be a JSON object.")
            node = node[name]
            prefix = prefix + (name,)
        if not handled:
            fallback_edits.append((path, wanted))

    for (prefix, name), sub_edits in missing_trees.items():
        tree = {}
        for sub_path, wanted in sub_edits:
            cur = tree
            for part in sub_path[:-1]:
                nxt = cur.get(part)
                if nxt is None:
                    nxt = {}
                    cur[part] = nxt
                elif not isinstance(nxt, dict):
                    raise ValueError(f"{part} must be a JSON object.")
                cur = nxt
            cur[sub_path[-1]] = wanted
        object_ops.setdefault(prefix, {})[name] = tree

    spans = []
    for obj_path, ops in object_ops.items():
        members, close, trailing = objects[obj_path]
        deleted = {k for k, v in ops.items() if v is MISSING and k in members}
        replaced = {k: v for k, v in ops.items() if v is not MISSING and k in members}
        inserted = [(k, v) for k, v in ops.items() if v is not MISSING and k not in members]
        keys = list(members)
        surviving = [k for k in keys if k not in deleted]

        if not surviving:
            for k in deleted:
                mstart, _vstart, vend, _prev, comma = members[k]
                spans.append((mstart, comma[1] if comma else vend, ''))
        else:
            last_surv = surviving[-1]
            has_trailing_after_deleted = bool(keys and members[keys[-1]][4] is not None)
            if not inserted and not has_trailing_after_deleted and members[last_surv][4] is not None:
                cstart, cend = members[last_surv][4]
                spans.append((cstart, cend, ''))
            for k in deleted:
                mstart, _vstart, vend, _prev, comma = members[k]
                end = comma[1] if (comma and (k != keys[-1] or has_trailing_after_deleted)) else vend
                spans.append((mstart, end, ''))
            if inserted and members[last_surv][4] is None:
                last_vend = members[last_surv][2]
                spans.append((last_vend, last_vend, ','))

        for k, wanted in replaced.items():
            _mstart, vstart, vend, _prev, _comma = members[k]
            spans.append((vstart, vend, json.dumps(wanted, ensure_ascii=False)))

        if inserted:
            block = ''.join(
                '\n  ' + json.dumps(k, ensure_ascii=False) + ': ' + json.dumps(v, ensure_ascii=False)
                + (',' if idx < len(inserted) - 1 else '')
                for idx, (k, v) in enumerate(inserted)
            ) + '\n'
            spans.append((close, close, block))

    merged_text = _apply_spans(text, spans) if spans else text
    if merged_text is None:
        # Overlapping parent/child edits fallback cleanly to sequential edits.
        for path, wanted in pending:
            if _lookup(document(text, allow_array=allow_array)[0], path) != wanted:
                text = edit(text, path, wanted, allow_array=allow_array)
        document(text, allow_array=allow_array)
        return text
    text = merged_text
    for path, wanted in fallback_edits:
        if _lookup(document(text, allow_array=allow_array)[0], path) != wanted:
            text = edit(text, path, wanted, allow_array=allow_array)
    document(text, allow_array=allow_array)
    return text


def merge(base, theirs, ours, *, allow_array=False):
    """Preserve application saves and other keys; stop on managed leaf edits."""
    from .merge import Conflict

    if theirs in (base, ours):
        return ours
    if ours == base:
        return theirs
    old, current, wanted = (document(text, allow_array=allow_array)[0] for text in (base, theirs, ours))
    edits = {}

    def walk(before, now, after, path=()):
        if before == after or now == after:
            return
        if (isinstance(now, dict) and (isinstance(before, dict) or before is MISSING)
                and (isinstance(after, dict) or after is MISSING)):
            if after is MISSING and now == before:
                edits[path] = MISSING
                return
            before = {} if before is MISSING else before
            after = {} if after is MISSING else after
            for key in dict.fromkeys([*before, *after]):
                walk(before.get(key, MISSING), now.get(key, MISSING), after.get(key, MISSING), path + (key,))
        elif (allow_array and isinstance(before, list) and isinstance(now, list) and isinstance(after, list)
              and len(before) == len(now) == len(after)):
            for index, (prior, actual, target) in enumerate(zip(before, now, after, strict=True)):
                walk(prior, actual, target, path + (index,))
        elif now != before:
            raise Conflict('the setting ' + '.'.join(map(str, path)))
        else:
            edits[path] = after

    walk(old, current, wanted)
    return update(theirs, edits, allow_array=allow_array)
