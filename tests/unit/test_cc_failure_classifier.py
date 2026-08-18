"""Unit tests for :mod:`hamroh.cc_worker.cc_failure_classifier`.

Data-driven classifier: matches CC stderr / text blocks against known
failure keywords and returns a user-facing message. These tests pin the
contract so that adding / tweaking a pattern is an explicit, visible
change.
"""

from __future__ import annotations

import pytest

from hamroh.cc_worker.cc_failure_classifier import (
    CC_FAILURE_PATTERNS,
    CcFailureClassification,
    CcFailurePattern,
    classify_cc_failure,
)


def test_patterns_are_nonempty_and_lowercase() -> None:
    """Every keyword must be lowercase (matching is case-insensitive on
    the *haystack* side only) and every pattern must have at least one
    keyword and a user message."""
    assert len(CC_FAILURE_PATTERNS) > 0
    for pattern in CC_FAILURE_PATTERNS:
        assert isinstance(pattern, CcFailurePattern)
        assert pattern.kind, "pattern kind must be non-empty"
        assert pattern.keywords, f"pattern {pattern.kind!r} has no keywords"
        assert pattern.user_message, f"pattern {pattern.kind!r} has no user message"
        for kw in pattern.keywords:
            assert kw == kw.lower(), (
                f"keyword {kw!r} in {pattern.kind!r} must be lowercase "
                "(matching is lowercase-haystack)"
            )


def test_kinds_are_unique() -> None:
    """Two patterns sharing a `kind` would make log/test assertions
    ambiguous."""
    kinds = [p.kind for p in CC_FAILURE_PATTERNS]
    assert len(kinds) == len(set(kinds)), f"duplicate kinds: {kinds}"


def test_no_match_returns_none() -> None:
    assert classify_cc_failure([]) is None
    assert classify_cc_failure(["hello world", "some unrelated log line"]) is None
    assert classify_cc_failure([""]) is None


def test_model_access_pattern_matches_sonnet_typo() -> None:
    sources = [
        "There's an issue with the selected model (claude-sonnet-4-7). "
        "It may not exist or you may not have access to it."
    ]
    result = classify_cc_failure(sources)
    assert result is not None
    assert result.kind == "model-access"
    assert "hamroh_model" in result.user_message.lower()
    assert "claude-sonnet-4-7" in result.matched_source


def test_auth_pattern_catches_common_phrasings() -> None:
    for line in (
        "Error: Unauthorized",
        "authentication failed for API key",
        "Invalid API key",
        "Your subscription has expired",
        "Please log in with `claude login`",
        "invalid_api_key: credential rejected",
    ):
        result = classify_cc_failure([line])
        assert result is not None, f"missed auth line: {line!r}"
        assert result.kind == "auth"


def test_quota_pattern() -> None:
    result = classify_cc_failure(["You have exhausted your API quota for today."])
    assert result is not None
    assert result.kind == "quota"


def test_rate_limit_pattern() -> None:
    result = classify_cc_failure(["429 Too Many Requests — rate limit exceeded"])
    assert result is not None
    assert result.kind == "rate-limit"


def test_operator_failures_are_classified_by_kind() -> None:
    """Auth, quota and bad-model failures each map to their own kind so the
    owner-facing message names the right operator fix."""
    for line, kind in (
        ("Error: Unauthorized", "auth"),
        ("You have exhausted your API quota", "quota"),
        ("There's an issue with the selected model", "model-access"),
    ):
        result = classify_cc_failure([line])
        assert result is not None and result.kind == kind, f"{line} → {kind}"


def test_first_match_wins_across_multiple_sources() -> None:
    """When multiple sources would match different patterns, the FIRST
    source (by iteration order) that matches any pattern wins — keyed
    on source order, not pattern-table order."""
    sources = [
        "subscription expired",
        "overloaded",
    ]
    result = classify_cc_failure(sources)
    assert result is not None
    assert result.kind == "auth"


def test_matched_source_truncated_to_400_chars() -> None:
    long_source = "unauthorized " + ("x" * 1000)
    result = classify_cc_failure([long_source])
    assert result is not None
    assert len(result.matched_source) <= 401  # 400 + trailing ellipsis char
    assert result.matched_source.endswith("…")


def test_case_insensitive_haystack() -> None:
    result = classify_cc_failure(["UNAUTHORIZED: request rejected"])
    assert result is not None
    assert result.kind == "auth"


def test_custom_patterns_argument() -> None:
    """Callers (e.g. tests or a future DI) can pass their own pattern list."""
    custom = (
        CcFailurePattern(
            kind="custom",
            keywords=("banana",),
            user_message="banana failure",
        ),
    )
    result = classify_cc_failure(["I ate a banana"], patterns=custom)
    assert result is not None
    assert result.kind == "custom"
    assert result.user_message == "banana failure"


def test_classification_is_frozen() -> None:
    c = CcFailureClassification(kind="x", user_message="y", matched_source="z")
    with pytest.raises((AttributeError, TypeError)):
        c.kind = "other"  # type: ignore[misc]


def test_transport_pattern_is_retryable() -> None:
    """A connection dropped mid-response destroyed the turn without the
    request itself being at fault, so a retry can plausibly succeed.
    Observed in production on 2026-08-16 and 2026-08-17, where it silently
    cost the daily reflection its slot."""
    result = classify_cc_failure(
        [
            (
                "API Error: Connection closed mid-response. "
                "The response above may be incomplete."
            )
        ]
    )
    assert result is not None, "a dropped connection must be classified"
    assert result.kind == "transport", f"expected transport, got {result.kind!r}"
    assert result.retryable, "the request was never at fault — a retry can succeed"


def test_rate_limit_is_retryable() -> None:
    """Rate limiting clears on its own, so the caller may try again."""
    result = classify_cc_failure(["API Error: 429 rate limit exceeded"])
    assert result is not None
    assert result.retryable, "a rate limit lifts without anyone intervening"


@pytest.mark.parametrize(
    "text, kind",
    [
        ("invalid api key", "auth"),
        ("usage limit reached, credits exhausted", "quota"),
        ("there was an issue with the selected model", "model-access"),
    ],
)
def test_operator_action_failures_are_not_retryable(text: str, kind: str) -> None:
    """These need a human to change a token, top up, or fix an env var. A
    retry loop can never clear them, so callers must not treat them as
    worth repeating."""
    result = classify_cc_failure([text])
    assert result is not None, f"{kind} must be classified"
    assert result.kind == kind
    assert not result.retryable, f"{kind} cannot resolve itself — retrying spins"
