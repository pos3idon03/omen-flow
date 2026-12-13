"""No text but the four words approves, and no cut or mask of an action goes unsaid."""

import json
import unicodedata

from hypothesis import example, given
from hypothesis import strategies as st

from app.features.approvals import approval_formatter as formatter
from app.features.approvals.approval_formatter import MASKED, MAX_ARGUMENTS_SHOWN, SHORTENED, Hidden
from app.utils.answer_words import approves, clearly_rejects

WORDS = ("approved", "approve", "yes", "true")
# Any text, and text made of the words that could be mistaken for an answer.
near_words = st.lists(
    st.sampled_from([*WORDS, "YES", "no", "not", "ok", "sure", "y", "1", " ", ".", "!", ",", "?", "\n", "\0", "​", "е", "ｙｅｓ", "👍"]),
    max_size=6,
).map("".join)


@given(st.one_of(st.text(), near_words))
@example("yes?")
@example("yes yes")
@example("ye​s")
@example("ｙｅｓ")
@example("уes")  # the first letter is Cyrillic
@example("yes\0")
@example("yeſ")
def test_only_the_four_words_alone_approve(text):
    bare = text.strip().rstrip(" .!,")
    assert approves(text) is (bare.isascii() and bare.lower() in WORDS)
    assert not (approves(text) and clearly_rejects(text))


names = st.sampled_from(["to", "subject", "body", "max_tokens", "x", "Betreff", "θέμα"])
secrets = st.sampled_from([
    "password", "api_key", "apiKey", "API_KEY", "access-token", "refreshTokens", "dbPassword", "client_secret", "Authorization",
    "Cookie", "credentials", "private_key", "passphrase", "x-api-key",
])
plain = st.recursive(
    st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=20)),
    lambda inner: st.one_of(st.lists(inner, max_size=3), st.dictionaries(names, inner, max_size=3)), max_leaves=6,
)
SECRET = "hunter2-hunter2"


@st.composite
def with_secret(draw):
    """Arguments with a secret somewhere in them, also in an object, a list, or the JSON text of one."""
    value = {**draw(st.dictionaries(names, plain, max_size=3)), draw(secrets): draw(st.sampled_from([SECRET, [SECRET], {"v": SECRET}]))}
    for step in draw(st.lists(st.sampled_from(["object", "list", "text"]), max_size=4)):
        value = {"object": {"inner": value}, "list": {"inner": [value]}, "text": {"inner": json.dumps(value)}}[step]
    return value


@given(with_secret())
def test_a_secret_is_never_shown_and_never_left_out_silently(args):
    hidden = Hidden()
    shown = json.dumps(formatter.mask_secrets(args, hidden), ensure_ascii=False)
    assert "hunter2" not in shown and MASKED in shown and hidden.names


@given(st.dictionaries(st.one_of(names, secrets), plain, max_size=4))
def test_whatever_differs_is_named(args):
    hidden = Hidden()
    if formatter.mask_secrets(args, hidden) != args:
        assert hidden.names


@given(st.dictionaries(st.text(max_size=5), st.one_of(
    st.text(max_size=10), st.integers(MAX_ARGUMENTS_SHOWN // 3 - 3, MAX_ARGUMENTS_SHOWN + 3).map(lambda n: "x" * n),
), max_size=4))
def test_what_is_cut_says_so_and_can_not_be_approved(args):
    preview = formatter.extract_content_preview("send_mail", args)
    whole = sum(len(k) + len(v) for k, v in args.items()) <= MAX_ARGUMENTS_SHOWN
    assert formatter.is_too_long({"content_preview": preview}) is not whole
    assert preview["args"] == args if whole else any(v.endswith(SHORTENED) for v in preview["args"].values())


@given(st.dictionaries(st.text(max_size=10), st.text(max_size=30), max_size=3))
@example({"to": "a@example.com\n\"cc\": \"b@example.com\""})
@example({"to": "a‮b", "x": "ㅤ"})
def test_each_argument_is_one_line_and_nothing_in_it_is_invisible(args):
    text = formatter.format_arguments(args)
    assert len(text.split("\n")) == max(1, len(args))
    for line in text.split("\n"):
        assert not [c for c in line if c != " " and unicodedata.category(c)[0] in "CZ"]
    if args:
        assert json.loads("{" + ",".join(text.split("\n")) + "}") == args
