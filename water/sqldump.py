"""Liest INSERT-Zeilen einer Tabelle aus einem mysqldump, ohne SQL auszuführen."""
import re

TOKEN = re.compile(r"""
    (?P<skip>\s+|--[ \t\r\n][^\n]*|\#[^\n]*|/\*.*?\*/)
  | (?P<string>'(?:[^'\\]|\\.|'')*'|"(?:[^"\\]|\\.|"")*")
  | (?P<name>`(?:[^`]|``)+`)
  | (?P<number>[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)
  | (?P<word>[A-Za-z_][\w$]*)
  | (?P<punctuation>.)
""", re.VERBOSE | re.DOTALL)
ESCAPE = re.compile(r"\\(.)|''|\"\"", re.DOTALL)
ESCAPES = {"0": "\0", "b": "\b", "n": "\n", "r": "\r", "t": "\t", "Z": "\x1a"}
NOT_COLUMNS = {"PRIMARY", "UNIQUE", "KEY", "INDEX", "CONSTRAINT", "FULLTEXT", "SPATIAL", "FOREIGN", "CHECK", "PERIOD"}


class DumpError(ValueError):
    """Der Dump hat einen unerwarteten Aufbau."""


def _unquote(text):
    quote = text[0]
    return ESCAPE.sub(
        lambda match: ESCAPES.get(match[1], match[1]) if match[1] is not None
        else quote if match[0] == quote * 2 else match[0],
        text[1:-1],
    )


def _statements(text):
    statement = []
    for match in TOKEN.finditer(text):
        kind, value = match.lastgroup, match[0]
        if kind == "skip":
            continue
        if kind == "punctuation" and value == ";":
            yield statement
            statement = []
            continue
        if kind == "string":
            value = _unquote(value)
        elif kind == "name":
            value = value[1:-1].replace("``", "`")
        statement.append((kind, value))
    if statement:
        raise DumpError("Der Dump endet mitten in einer Anweisung. Ist die Datei vollständig?")


def _is_word(token, *words):
    return token[0] == "word" and token[1].upper() in words


def _split(tokens):
    """Teilt den Inhalt der ersten Klammer an den Kommas der obersten Ebene."""
    parts, part, depth = [], [], 0
    for index, token in enumerate(tokens):
        if token == ("punctuation", "("):
            depth += 1
            if depth == 1:
                continue
        elif token == ("punctuation", ")"):
            depth -= 1
            if depth == 0:
                return [*parts, part], tokens[index + 1:]
        elif token == ("punctuation", ",") and depth == 1:
            parts.append(part)
            part = []
            continue
        if depth == 0:
            raise DumpError("Unerwarteter Aufbau einer Anweisung.")
        part.append(token)
    raise DumpError("Unerwarteter Aufbau einer Anweisung.")


def _table(tokens):
    """Name hinter INTO/TABLE, ohne Datenbankpräfix, und die übrigen Token."""
    name, rest = tokens[0][1], tokens[1:]
    if rest and rest[0] == ("punctuation", "."):
        name, rest = rest[1][1], rest[2:]
    return name, rest


def _value(tokens):
    if len(tokens) == 1:
        kind, value = tokens[0]
        if _is_word(tokens[0], "NULL"):
            return None
        if kind in {"string", "number"}:
            return value
    raise DumpError("Eine Zeile enthält einen nicht unterstützten Wert.")


def read_table(text, table):
    """Gibt (Spalten, Zeilen als Wörterbuch) zurück. Werte sind Text oder None."""
    columns, rows = [], []
    for statement in _statements(text):
        if len(statement) < 4:
            continue
        if _is_word(statement[0], "CREATE") and _is_word(statement[1], "TABLE"):
            start = 2
            while _is_word(statement[start], "IF", "NOT", "EXISTS"):
                start += 1
            name, rest = _table(statement[start:])
            if name == table:
                parts, _ = _split(rest)
                columns = [
                    part[0][1] for part in parts
                    if part[0][0] == "name" or part[0][1].upper() not in NOT_COLUMNS
                ]
        elif _is_word(statement[0], "INSERT", "REPLACE"):
            into = next((i for i, token in enumerate(statement[:4]) if _is_word(token, "INTO")), None)
            if into is None:
                raise DumpError("Unerwarteter Aufbau einer INSERT-Anweisung.")
            name, rest = _table(statement[into + 1:])
            if name != table:
                continue
            names = columns
            if rest[0] == ("punctuation", "("):
                parts, rest = _split(rest)
                names = [part[0][1] for part in parts]
            if not names or not rest or not _is_word(rest[0], "VALUES"):
                raise DumpError("Zu den Zeilen fehlen die Spaltennamen.")
            rest = rest[1:]
            while rest:
                parts, rest = _split(rest)
                if len(parts) != len(names):
                    raise DumpError("Eine Zeile hat nicht so viele Werte wie die Tabelle Spalten.")
                rows.append(dict(zip(names, map(_value, parts))))
                if rest and rest[0] == ("punctuation", ","):
                    rest = rest[1:]
                elif rest:
                    raise DumpError("Unerwarteter Aufbau einer INSERT-Anweisung.")
    if not columns and not rows:
        raise DumpError(f"Der Dump enthält keine Tabelle {table}.")
    return columns or list(rows[0]), rows


def load(stream, table):
    try:
        return read_table(stream.read().decode("utf-8-sig"), table)
    except UnicodeDecodeError:
        raise DumpError("Der Dump ist nicht als UTF-8 gespeichert.") from None


def require(columns, needed):
    missing = [name for name in needed if name not in columns]
    if missing:
        raise DumpError(f"Es fehlen Spalten: {', '.join(missing)}. Vorhanden: {', '.join(columns)}.")
