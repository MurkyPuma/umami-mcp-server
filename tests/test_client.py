"""Tests for the async Umami client, using httpx.MockTransport (no network)."""

import httpx

from umami_mcp.client import UmamiClient
from umami_mcp.config import Settings


def make_client(handler, **settings_kwargs) -> UmamiClient:
    settings_kwargs.setdefault("api_url", "https://umami.test")
    settings = Settings(**settings_kwargs)
    return UmamiClient(settings, transport=httpx.MockTransport(handler))


async def test_api_key_sets_header_and_skips_login():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["api_key"] = request.headers.get("x-umami-api-key")
        seen["path"] = request.url.path
        return httpx.Response(200, json={"data": []})

    client = make_client(handler, api_key="secret", team_id="team-1")
    await client.get_websites()

    assert seen["api_key"] == "secret"
    # With a team configured, the team-scoped endpoint is used.
    assert seen["path"] == "/api/teams/team-1/websites"


async def test_personal_websites_when_no_team():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(200, json={"data": []})

    client = make_client(handler, api_key="secret")
    await client.get_websites()
    assert seen["path"] == "/api/websites"


async def test_username_password_login_sets_bearer():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "tok-123"})
        assert request.headers.get("Authorization") == "Bearer tok-123"
        return httpx.Response(200, json={"data": []})

    client = make_client(handler, username="u", password="p", team_id="t")
    await client.get_websites()

    assert calls[0] == "/api/auth/login"
    assert calls[1] == "/api/teams/t/websites"


async def test_reauthenticates_once_on_401():
    state = {"logins": 0, "stats_seen": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            state["logins"] += 1
            return httpx.Response(200, json={"token": f"tok-{state['logins']}"})
        # First stats hit returns 401 (expired token); second succeeds.
        state["stats_seen"] += 1
        if state["stats_seen"] == 1:
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"pageviews": {"value": 7}})

    client = make_client(handler, username="u", password="p")
    data = await client.get_website_stats("w1", 0, 1)

    assert data == {"pageviews": {"value": 7}}
    assert state["logins"] == 2  # initial login + one re-auth


async def test_session_id_pagination_dedupes_and_stops():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t"})
        page = int(request.url.params["page"])
        if page == 1:
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"sessionId": "a", "eventName": "checkout"},
                        {"sessionId": "b", "eventName": "checkout"},
                        {"sessionId": "a", "eventName": "checkout"},
                    ],
                    "count": 400,
                    "page": 1,
                },
            )
        return httpx.Response(
            200,
            json={
                "data": [
                    {"sessionId": "b", "eventName": "checkout"},
                    {"sessionId": "c", "eventName": "checkout"},
                ],
                "count": 400,
                "page": 2,
            },
        )

    client = make_client(handler, username="u", password="p")
    ids = await client.get_event_session_ids("w1", 0, 1, "checkout")

    assert ids == ["a", "b", "c"]  # deduped and sorted


async def test_session_ids_handle_empty_payload():
    # Regression: the original crashed with a TypeError when a page came back null.
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t"})
        # A JSON `null` body decodes to None; the loop must break, not crash.
        return httpx.Response(200, content=b"null", headers={"Content-Type": "application/json"})

    client = make_client(handler, username="u", password="p")
    assert await client.get_event_session_ids("w1", 0, 1, None) == []


async def test_none_event_filter_param_is_dropped():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t"})
        seen["has_event"] = "event" in request.url.params
        return httpx.Response(200, json={"data": [], "count": 0, "page": 1})

    client = make_client(handler, username="u", password="p")
    await client.get_event_session_ids("w1", 0, 1, None)
    # A None event filter must not become the literal string "None" in the query.
    assert seen["has_event"] is False


async def test_event_filter_sent_as_event_param_not_query():
    # Current Umami filters events by name via `event` (exact match on event_name).
    # The old `query` param is now the url_query filter and returned wrong sessions.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t"})
        seen["event"] = request.url.params.get("event")
        seen["has_query"] = "query" in request.url.params
        return httpx.Response(200, json={"data": [], "count": 0, "page": 1})

    client = make_client(handler, username="u", password="p")
    await client.get_event_session_ids("w1", 0, 1, "checkout_completed")

    assert seen["event"] == "checkout_completed"
    assert seen["has_query"] is False


async def test_event_filter_applied_locally_when_server_ignores_it():
    # Older Umami versions ignore the `event` param on this endpoint and return
    # every event (pageviews included); the client must still filter locally.
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            return httpx.Response(200, json={"token": "t"})
        return httpx.Response(
            200,
            json={
                "data": [
                    {"sessionId": "a", "eventName": "checkout"},
                    {"sessionId": "b", "eventName": "signup"},
                    {"sessionId": "c", "eventName": None},  # pageview row
                    {"sessionId": "d"},  # pageview row without the key
                ],
                "count": 4,
                "page": 1,
            },
        )

    client = make_client(handler, username="u", password="p")
    ids = await client.get_event_session_ids("w1", 0, 1, "checkout")

    assert ids == ["a"]


async def test_metrics_translates_legacy_url_type_to_path():
    # Current Umami renamed the page metric "url" -> "path"; the legacy name must
    # be translated transparently so it stops 400ing.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["type"] = request.url.params.get("type")
        return httpx.Response(200, json=[{"x": "/best-card", "y": 9}])

    client = make_client(handler, api_key="k")
    data = await client.get_website_metrics("w1", 0, 1, "url")

    assert seen["type"] == "path"
    assert data == [{"x": "/best-card", "y": 9}]


async def test_metrics_passes_through_non_aliased_types():
    # A type that is already the Umami name must be sent unchanged.
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["type"] = request.url.params.get("type")
        return httpx.Response(200, json=[])

    client = make_client(handler, api_key="k")
    for t in ("path", "entry", "exit", "referrer", "event"):
        await client.get_website_metrics("w1", 0, 1, t)
        assert seen["type"] == t


async def test_http_error_is_wrapped():
    from umami_mcp.client import UmamiError

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    client = make_client(handler, api_key="k")
    try:
        await client.get_website_stats("w1", 0, 1)
    except UmamiError as exc:
        assert "500" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected UmamiError")


async def test_hostname_filter_and_event_data_endpoints():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, json=[])

    client = make_client(handler, api_key="secret")
    await client.get_website_metrics("w", 1, 2, "event", hostname="app.example.com")
    await client.get_website_stats("w", 1, 2)
    await client.get_event_data_values("w", 1, 2, "feature-opened", "feature")
    await client.get_event_data_properties("w", 1, 2)

    assert seen[0] == (
        "/api/websites/w/metrics",
        {"startAt": "1", "endAt": "2", "type": "event", "hostname": "app.example.com"},
    )
    # No hostname means no filter, never the literal string "None".
    assert "hostname" not in seen[1][1]
    assert seen[2] == (
        "/api/websites/w/event-data/values",
        {"startAt": "1", "endAt": "2", "event": "feature-opened", "propertyName": "feature"},
    )
    assert seen[3][0] == "/api/websites/w/event-data/properties"


async def test_writes_post_json_and_relogin_on_401():
    seen = []
    state = {"logins": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/auth/login":
            state["logins"] += 1
            return httpx.Response(200, json={"token": "t"})
        seen.append((request.method, request.url.path, request.content))
        if len(seen) == 1:
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"id": "r1"})

    client = make_client(handler, username="u", password="p")
    out = await client.save_report("w1", "goal", "Signups", {"type": "event", "value": "s"})

    assert out == {"id": "r1"}
    assert state["logins"] == 2
    method, path, body = seen[-1]
    assert (method, path) == ("POST", "/api/reports")
    assert b'"websiteId": "w1"' in body or b'"websiteId":"w1"' in body


async def test_overwrite_paths_and_empty_delete():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.method == "DELETE":
            return httpx.Response(200)
        return httpx.Response(200, json={})

    client = make_client(handler, api_key="k", team_id="t")
    await client.save_report("w1", "goal", "n", {}, report_id="r9")
    await client.save_segment("w1", "Real people", {"filters": []}, segment_id="s9")
    assert await client.delete_link("l9") == {"ok": True}

    assert seen == [
        ("POST", "/api/reports/r9"),
        ("POST", "/api/websites/w1/segments/s9"),
        ("DELETE", "/api/links/l9"),
    ]


async def test_stats_filters_reach_query_params():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(request.url.params)
        return httpx.Response(200, json={})

    client = make_client(handler, api_key="k")
    await client.get_website_stats("w1", 0, 1, filters={"excludeBounce": "true", "segment": "s"})
    assert seen["excludeBounce"] == "true" and seen["segment"] == "s"


async def test_series_and_event_data_take_field_filters():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=[])

    client = make_client(handler, api_key="k")
    f = {"country": "CA"}
    await client.get_pageview_series("w1", 0, 1, "day", "UTC", f)
    await client.get_event_data_properties("w1", 0, 1, f)
    await client.get_event_data_values("w1", 0, 1, "tab", "name", f)
    assert [p["country"] for p in seen] == ["CA", "CA", "CA"]
    # The event asked for survives a filter that names another.
    await client.get_event_data_values("w1", 0, 1, "tab", "name", {"event": "x"})
    assert seen[-1]["event"] == "tab"
