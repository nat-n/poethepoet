import pytest

from poethepoet.helpers.parse import parse_poe_cmd, parse_template
from poethepoet.helpers.parse.core import ParseError


def test_resolve_command_tokens():
    script = parse_poe_cmd("""
        abc${thing1}def *$thing2?
        """)
    line = script.command_lines[0]

    assert list(line.resolve_tokens({"thing2": ""})) == [
        ("abcdef", None),
        ("*?", "*?"),
    ]

    assert list(line.resolve_tokens({"thing1": " space ", "thing2": "s p a c e"})) == [
        ("abc", None),
        ("space", None),
        ("def", None),
        ("*s", "*s"),
        ("p", None),
        ("a", None),
        ("c", None),
        ("e?", "e?"),
    ]

    assert list(line.resolve_tokens({"thing1": " space ", "thing2": "s p a c e"})) == [
        ("abc", None),
        ("space", None),
        ("def", None),
        ("*s", "*s"),
        ("p", None),
        ("a", None),
        ("c", None),
        ("e?", "e?"),
    ]

    assert list(
        line.resolve_tokens({"thing1": "x'[!] ]'y", "thing2": "z [foo ? "})
    ) == [
        ("abcx'[!]", None),
        ("]'ydef", None),
        ("*z", "*z"),
        ("[foo", None),
        ("?", "?"),
        ("?", "?"),
    ]

    line = parse_poe_cmd("""
        "ab$thing1* and ${thing2}? '${thing1}'" '${thing1}' ""
        """).command_lines[0]

    assert list(line.resolve_tokens({"thing1": r" *\o/", "thing2": ""})) == [
        (r"ab *\o/* and ? ' *\o/'", None),
        ("${thing1}", None),
        ("", None),
    ]

    script = parse_poe_cmd("""
        # comment
        one # comment
        two # comment
        three # comment
        # comment
        """)

    assert [
        token for line in script.command_lines for token in line.resolve_tokens({})
    ] == [
        ("one", None),
        ("two", None),
        ("three", None),
    ]


@pytest.mark.parametrize(
    ("source", "expected_tokens"),
    [
        # A group pattern may include parameter expansions and quotes
        ("[${S}]", [("[val]", "[val]")]),
        ("[$S]", [("[val]", "[val]")]),
        ('["$S"]', [("[val]", "[val]")]),
        ("a[!${S}]b", [("a[!val]b", "a[!val]b")]),
        ("[${S:+y}]", [("[y]", "[y]")]),
        ("[$RANGE]", [("[a-c]", "[a-c]")]),
        ("[abc]", [("[abc]", "[abc]")]),
        ("[a$]", [("[a$]", "[a$]")]),
        ('x["a b"]', [("x[a b]", "x[a b]")]),
        ("[${S}][x]", [("[val][x]", "[val][x]")]),
        # ... or be split over multiple parameter expansions
        ("${OPEN}${CLOSE}", [("[ab]", "[ab]")]),
        ("[$CLOSE", [("[b]", "[b]")]),
        # Glob chars are not special inside a group
        ('["*"]', [("[*]", "[*]")]),
        ("[${S:+*?[}]", [("[*?[]", "[*?[]")]),
        ("[$STAR]", [("[*]", "[*]")]),
        # Quoted chars that would be special by their position in a group are moved
        ('["!"a]', [("[!a]", "[a!]")]),
        ('["!"]', [("[!]", "!")]),
        ('["!""-"]', [("[!-]", "[-!]")]),
        ('[!"!"]', [("[!!]", "[!!]")]),
        ('[a"]"]', [("[a]]", "[]a]")]),
        ('[!"]"a]', [("[!]a]", "[!]a]")]),
        ('[a"-"c]', [("[a-c]", "[ac-]")]),
        ('["a"-c]', [("[a-c]", "[a-c]")]),
        ('[-$RANGE"]"]', [("[-a-c]]", "[]a-c-]")]),
        # Backslash escaped chars only match themselves
        (r"[a\ b]", [("[a b]", "[a b]")]),
        (r"[a\]b]", [("[a]b]", "[]ab]")]),
        (r"[\!a]", [("[!a]", "[a!]")]),
        (r"[a\-c]", [("[a-c]", "[ac-]")]),
        (r"[\*]", [("[*]", "[*]")]),
        (r"[${S}\]x]", [("[val]x]", "[]valx]")]),
        (r'[\!"a"]', [("[!a]", "[a!]")]),
        (r"[${S:+a\]}]", [("[a]]", "[]a]")]),
        # Whitespace ends the word, and so the group
        ("[a b]", [("[a", None), ("b]", None)]),
        ("[ -f foo ]", [("[", None), ("-f", None), ("foo", None), ("]", None)]),
        ("x[a b$S]", [("x[a", None), ("bval]", None)]),
        # A group that is never closed is not a pattern
        ("[${S}", [("[val", None)]),
        ('["a b"', [("[a b", None)]),
        ('[${S}"]"', [("[val]", None)]),
        ("[!]$EMPTY", [("[!]", None)]),
        ("[ -n ${S} ]", [("[", None), ("-n", None), ("val", None), ("]", None)]),
        ("[${S}*", [("[val*", "[[]val*")]),
        # Whatever is quoted or escaped only matches itself
        ('"${GLOB}"*', [("v[1]*", "v[[]1]*")]),
        ("'a[b?'*", [("a[b?*", "a[[]b[?]*")]),
        (r"\*${S}*", [("*val*", "[*]val*")]),
        (r"\[${S}]*", [("[val]*", "[[]val]*")]),
        ("${S:+*}?", [("*?", "[*]?")]),
        ("${GLOB}", [("v[1]", "v[1]")]),
        ("${S}*", [("val*", "val*")]),
        ('"[${S}]"', [("[val]", None)]),
        ("'[${S}]'", [("[${S}]", None)]),
    ],
)
def test_resolve_glob_patterns(source, expected_tokens):
    """
    Each token is yielded with its glob pattern if it has one. The token itself is
    always what bash would pass on if the pattern matched nothing.
    """
    line = parse_poe_cmd(source).command_lines[0]
    env = {
        "S": "val",
        "GLOB": "v[1]",
        "RANGE": "a-c",
        "OPEN": "[a",
        "CLOSE": "b]",
        "STAR": "*",
    }
    assert list(line.resolve_tokens(env)) == expected_tokens


def test_resolve_alternate_value_preserves_quotes():
    """
    Quoted content inside :+ and :- operators should not be word-split.
    See https://github.com/nat-n/poethepoet/issues/333

    Each case is verified against bash behavior. Cases already covered by
    integration tests in test_cmd_param_expansion.py are not repeated here.
    """
    # Default value not applied when var is set
    line = parse_poe_cmd("echo ${FLAG:- -m 'not build'}").command_lines[0]
    assert list(line.resolve_tokens({"FLAG": "yes"})) == [
        ("echo", None),
        ("yes", None),
    ]

    # Expansion embedded in a word — leading/trailing text joins adjacent tokens
    # bash: printf '[%s]\n' x${F:+ -m 'not build'}y → [x] [-m] [not buildy]
    line = parse_poe_cmd("x${FLAG:+ -m 'not build'}y").command_lines[0]
    assert list(line.resolve_tokens({"FLAG": "yes"})) == [
        ("x", None),
        ("-m", None),
        ("not buildy", None),
    ]

    # Nested expansion in alternate value — inner value is word-split
    # bash: F=y O="hello world"; printf '[%s]\n' ${F:+ $O} → [hello] [world]
    line = parse_poe_cmd("${FLAG:+ $OTHER}").command_lines[0]
    assert list(line.resolve_tokens({"FLAG": "y", "OTHER": "hello world"})) == [
        ("hello", None),
        ("world", None),
    ]

    # Outer double quotes suppress word splitting of nested expansion
    # bash: F=y O="hello world"; printf '[%s]\n' "${F:+ $O}" → [ hello world]
    line = parse_poe_cmd('"${FLAG:+ $OTHER}"').command_lines[0]
    assert list(line.resolve_tokens({"FLAG": "y", "OTHER": "hello world"})) == [
        (" hello world", None),
    ]

    # Nested operations: alternate value containing default value with quotes
    # bash: F=y; printf '[%s]\n' ${F:+${UNSET:-'hello world'}} → [hello world]
    line = parse_poe_cmd("${FLAG:+${UNSET:-'hello world'}}").command_lines[0]
    assert list(line.resolve_tokens({"FLAG": "y"})) == [
        ("hello world", None),
    ]

    # Empty alternate value produces nothing
    # bash: F=y; printf '[%s]\n' A${F:+}B → [AB]
    line = parse_poe_cmd("A${FLAG:+}B").command_lines[0]
    assert list(line.resolve_tokens({"FLAG": "y"})) == [
        ("AB", None),
    ]


@pytest.mark.parametrize(
    ("source", "env", "expected"),
    [
        ("", {}, ""),
        ("hello $NAME, ${NAME}", {"NAME": "alice"}, "hello alice, alice"),
        ("<$NAME${NAME}>", {}, "<>"),
        # Operators treat an empty value like an unset one
        ("<${NAME:-world}>", {}, "<world>"),
        ("<${NAME:-world}>", {"NAME": ""}, "<world>"),
        ("<${NAME:-world}>", {"NAME": "alice"}, "<alice>"),
        ("<${DEBUG:+--verbose}>", {}, "<>"),
        ("<${DEBUG:+--verbose}>", {"DEBUG": ""}, "<>"),
        ("<${DEBUG:+--verbose}>", {"DEBUG": "1"}, "<--verbose>"),
        ("<${DEBUG:+}>", {"DEBUG": "1"}, "<>"),
        ("${A:-${B:-fallback}}", {}, "fallback"),
        ("${A:-${B:-fallback}}", {"B": "inner"}, "inner"),
        ("${A:-${B:-fallback}}", {"A": "outer", "B": "inner"}, "outer"),
        ("${A:-${B:+yes}}", {"B": "1"}, "yes"),
        # A template isn't split into words or matched against files
        ("${A}  ${B:-a b *}\t", {"A": " x  y "}, " x  y   a b *\t"),
        # Nothing but $ and backslash is special outside of an expansion
        ('it\'s "a" # b; *.py [a-z]?\n', {}, 'it\'s "a" # b; *.py [a-z]?\n'),
        ("${A:-#1; *.py [a]?}", {}, "#1; *.py [a]?"),
        # A $ that doesn't start an expansion is kept
        ("$5 costs $", {}, "$5 costs $"),
        # Only $ and backslash can be escaped
        (r"\${A} ${A}", {"A": "x"}, "${A} x"),
        (r"path\\to\new", {}, r"path\to\new"),
        (r"\\$A", {"A": "x"}, r"\x"),
    ],
)
def test_resolve_template(source, env, expected):
    assert parse_template(source).resolve(env) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("$A and ${A}", "$A and x"),
        # also in the argument of an operator
        ("${UNSET:-$A}", "$A"),
        ("${UNSET:-${A}}", "x"),
    ],
)
def test_resolve_template_require_braces(source, expected):
    assert parse_template(source, require_braces=True).resolve({"A": "x"}) == expected


def test_template_can_be_resolved_repeatedly():
    template = parse_template("${HOST:-localhost}:${PORT:-8080}")
    assert template.resolve({"HOST": "example.com"}) == "example.com:8080"
    assert template.resolve({"PORT": "9000"}) == "localhost:9000"


def test_parse_template_with_unsupported_operator():
    with pytest.raises(ParseError, match="Unsupported operator ':\\?'"):
        parse_template("${VAR:?error}")


@pytest.mark.parametrize(
    ("source", "env", "expected"),
    [
        ("$A/${B}", {}, ["A", "B"]),
        ("$A/$A", {}, ["A", "A"]),
        ("$A/${B}", {"A": "", "B": "b"}, []),
        ("${A:-default}", {}, []),
        ("${A:+alt}", {}, []),
        ("${A:-$B}", {}, ["B"]),
        ("${A:-$B}", {"A": "a"}, []),
        ("${A:+$B}", {"A": "a"}, ["B"]),
        ("${A:+$B}", {}, []),
        ("$? $#", {}, []),
        ("\\$A", {}, []),
    ],
)
def test_template_iter_unset_params(source, env, expected):
    assert list(parse_template(source).iter_unset_params(env)) == expected
