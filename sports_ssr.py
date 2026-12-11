"""Decode Sports.ru serialized SSR data without executing JavaScript."""

import json
import re
import math


class DecodeError(ValueError):
    pass


TOKEN = re.compile(
    r'\s*(?:'
    r'(?P<string>"(?:\\.|[^"\\])*")|'
    r'(?P<number>-?(?:\d+(?:\.\d*)?|\.\d+)'
    r'(?:[eE][+-]?\d+)?)|'
    r'(?P<ident>[A-Za-z_$][A-Za-z0-9_$]*)|'
    r'(?P<symbol>[{}\[\](),:;])'
    r')',
    re.S
)


class Parser:

    def __init__(self, source):
        if len(source) > 4_000_000:
            raise DecodeError("Input too large")
        self.source = source
        self.pos = 0
        self.current = None
        self.advance()

    def advance(self):
        m = TOKEN.match(self.source, self.pos)

        if not m:
            self.current = None
            return

        self.current = (m.lastgroup, m.group(m.lastgroup))
        self.pos = m.end()

    def accept(self, value):
        if self.current and self.current[1] == value:
            self.advance()
            return True
        return False

    def expect(self, value):
        if not self.accept(value):
            raise DecodeError(
                f"Expected {value!r} near offset {self.pos}"
            )

    def take(self, kind):
        if not self.current or self.current[0] != kind:
            raise DecodeError(
                f"Expected {kind} near offset {self.pos}"
            )
        value = self.current[1]
        self.advance()
        return value

    def value(self, depth=0):
        if depth > 80:
            raise DecodeError("Maximum nesting exceeded")

        if self.accept("{"):
            result = {}

            if self.accept("}"):
                return result

            while True:
                if not self.current:
                    raise DecodeError("Incomplete object")

                kind = self.current[0]

                if kind == "string":
                    key = json.loads(self.take("string"))
                elif kind == "ident":
                    key = self.take("ident")
                else:
                    raise DecodeError("Unsupported object key")

                if key in result:
                    raise DecodeError("Duplicate object key")

                self.expect(":")
                result[key] = self.value(depth + 1)

                if self.accept("}"):
                    return result

                self.expect(",")

        if self.accept("["):
            result = []

            if self.accept("]"):
                return result

            while True:
                result.append(self.value(depth + 1))

                if self.accept("]"):
                    return result

                self.expect(",")

        if not self.current:
            raise DecodeError("Incomplete value")

        kind, value = self.current
        self.advance()

        if kind == "string":
            return json.loads(value)

        if kind == "number":
            if any(c in value for c in ".eE"):
                result = float(value)
                if not math.isfinite(result):
                    raise DecodeError("Non-finite number")
                return result
            return int(value)

        if kind == "ident":
            if value == "void":
                self.expect("0")
                return None

            constants = {
                "true": True,
                "false": False,
                "null": None,
                "undefined": None
            }

            if value in constants:
                return constants[value]

            return Reference(value)

        raise DecodeError("Unsupported value")


class Reference:

    def __init__(self, name):
        self.name = name


def resolve(value, variables):

    if isinstance(value, Reference):
        if value.name not in variables:
            raise DecodeError(
                f"Unknown variable: {value.name}"
            )
        return variables[value.name]

    if isinstance(value, list):
        return [resolve(v, variables) for v in value]

    if isinstance(value, dict):
        return {
            k: resolve(v, variables)
            for k, v in value.items()
        }

    return value


def decode_pinia(source):

    marker = re.search(
        r"\[['\"]__pinia['\"]\]\s*:\s*"
        r"\(\s*function\s*\(",
        source
    )

    if not marker:
        raise DecodeError("Pinia function not found")

    parser = Parser(source[marker.end():])

    names = []

    if not parser.accept(")"):
        while True:
            names.append(parser.take("ident"))
            if parser.accept(")"):
                break
            parser.expect(",")

    if len(names) != len(set(names)):
        raise DecodeError("Duplicate parameter")

    parser.expect("{")
    parser.expect("return")

    body = parser.value()

    parser.accept(";")
    parser.expect("}")
    parser.expect("(")

    arguments = []

    if not parser.accept(")"):
        while True:
            arguments.append(
                resolve(parser.value(), {})
            )
            if parser.accept(")"):
                break
            parser.expect(",")

    parser.expect(")")

    if len(names) != len(arguments):
        raise DecodeError(
            "Parameter and argument counts differ"
        )

    result = resolve(
        body, dict(zip(names, arguments))
    )

    if not isinstance(result, dict):
        raise DecodeError("Invalid Pinia root")

    return result


def extract_match_state(html):

    scripts = re.findall(
        r"<script\b[^>]*>(.*?)</script>",
        html, re.I | re.S
    )

    candidates = [
        script for script in scripts
        if '"football-online-match":' in script
        and '"football-online-events":' in script
        and "__pinia" in script
    ]

    if len(candidates) != 1:
        raise DecodeError(
            f"Expected one match state, got {len(candidates)}"
        )

    return decode_pinia(candidates[0])
