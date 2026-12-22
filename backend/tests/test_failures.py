import json
import unittest
from unittest.mock import patch

import httpx

from agent.registry import call_tool
from config import settings
from tools import http_client

KEYS = ["geoapify_api_key", "tomtom_api_key", "openweather_api_key", "duffel_api_key", "liteapi_key"]
SECRET = "SECRETKEY"
REAL_CLIENT = httpx.AsyncClient
CALLS = {
    "search_places": {"query": "museums", "location": "Sydney"},
    "search_nearby": {"latitude": 1.0, "longitude": 2.0},
    "get_place_details": {"place_id": "x"},
    "get_weather": {"location": "Sydney", "date": "2027-01-03"},
    "search_flights": {"origin": "BLR", "destination": "SYD", "departure_date": "2027-01-03"},
    "search_hotels": {"location": "Sydney", "check_in": "2027-01-03", "check_out": "2027-01-05"},
}
ROUTES = {
    "calculate_route": {"origin": "35.0,139.0", "destination": "35.09,139.0"},
    "calculate_route_matrix": {"locations": ["35.0,139.0", "35.09,139.0"]},
}


def lose_connection(request):
    raise httpx.ConnectError(f"failed {request.url}", request=request)


class LookupFailureTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        for key in KEYS:
            self.enterContext(patch.object(settings, key, SECRET))
        self.enterContext(patch.object(http_client, "RETRY_DELAY", 0))
        self.requests = 0

    def answer(self, handler):
        def count(request):
            self.requests += 1
            return handler(request)

        self.enterContext(patch.object(
            httpx, "AsyncClient", lambda **kwargs: REAL_CLIENT(transport=httpx.MockTransport(count), **kwargs)
        ))

    async def test_failures_are_explained_without_the_key(self):
        cases = {
            "rejected": lambda r: httpx.Response(401, text=f"bad {SECRET}"),
            "limit": lambda r: httpx.Response(429),
            "unavailable": lambda r: httpx.Response(500, text=str(r.url)),
            "HTTP 422": lambda r: httpx.Response(422, text=f"bad date {SECRET}"),
            "unreadable": lambda r: httpx.Response(200, text="<html>"),
            "reach": lose_connection,
        }
        for expected, handler in cases.items():
            self.answer(handler)
            for name, args in CALLS.items():
                with self.subTest(failure=expected, tool=name):
                    result = await call_tool(name, dict(args))
                    self.assertIn(expected, result["error"])
                    self.assertNotIn(SECRET, json.dumps(result))

    async def test_retries_only_temporary_failures(self):
        for status, expected in ((503, 2), (401, 1), (429, 1), (422, 1)):
            with self.subTest(status=status):
                self.requests = 0
                self.answer(lambda r, status=status: httpx.Response(status))
                await call_tool("get_place_details", {"place_id": "x"})
                self.assertEqual(self.requests, expected)

    async def test_recovers_on_retry(self):
        self.answer(lambda r: httpx.Response(503) if self.requests == 1 else httpx.Response(200, json={"features": []}))
        self.assertEqual((await call_tool("search_nearby", dict(CALLS["search_nearby"])))["results"], [])

    async def test_missing_key_names_the_setting(self):
        for key in KEYS:
            self.enterContext(patch.object(settings, key, ""))
        for name, args in CALLS.items():
            with self.subTest(tool=name):
                self.assertRegex((await call_tool(name, dict(args)))["error"], r"[A-Z]+_KEY is not configured")

    async def test_flights_and_hotels_offer_a_search_link(self):
        self.answer(lambda r: httpx.Response(500))
        self.assertIn("google.com/travel/flights", (await call_tool("search_flights", dict(CALLS["search_flights"])))["search_link"])
        self.assertIn("google.com/travel/hotels", (await call_tool("search_hotels", dict(CALLS["search_hotels"])))["search_link"])

    async def test_odd_replies_stay_readable(self):
        for body in ([], None, "text", {"data": None}, {"data": {"offers": None}}, {"features": None}, {"features": [None]}):
            self.answer(lambda r, body=body: httpx.Response(200, json=body))
            for name, args in CALLS.items():
                with self.subTest(tool=name, body=body):
                    result = json.dumps(await call_tool(name, dict(args)))
                    self.assertNotRegex(result, "NoneType|has no attribute|Invalid arguments|not subscriptable")

    async def test_one_bad_hotel_or_offer_is_skipped(self):
        rate = {"retailRate": {"total": [{"amount": 90, "currency": "INR"}]}}
        body = {
            "features": [{"geometry": {"coordinates": [151, -33]}}],
            "hotels": [{"id": "bad", "name": "Bad"}, {"id": "good", "name": "Good"}],
            "data": [{"hotelId": "bad", "roomTypes": None}, {"hotelId": "good", "roomTypes": [{"rates": [rate]}]}],
        }
        self.answer(lambda r: httpx.Response(200, json=body))
        self.assertEqual([h["name"] for h in (await call_tool("search_hotels", dict(CALLS["search_hotels"])))["hotels"]], ["Good"])
        offers = [{"id": "bad", "slices": [{"segments": [{}]}]}, {"id": "good", "slices": []}]
        self.answer(lambda r: httpx.Response(200, json={"data": {"offers": offers}}))
        self.assertEqual([o["id"] for o in (await call_tool("search_flights", dict(CALLS["search_flights"])))["offers"]], ["good"])

    async def test_places_use_the_requested_language(self):
        sent = []
        raw_names = {"en": "Historical Museum", "fr": "Musée historique"}

        def reply(request):
            sent.append(request.url.params.get("lang"))
            raw = {"name:en": "Historical Museum", "name:fr": "Musée historique"}
            place = {"name": "Исторический музей", "datasource": {"raw": raw}, "lat": 1, "lon": 2}
            return httpx.Response(200, json={"features": [{"properties": place, "geometry": {"coordinates": [2, 1]}}]})

        self.answer(reply)
        for name in ("search_places", "search_nearby", "get_place_details"):
            for args, lang in (({}, "en"), ({"language": "fr"}, "fr"), ({"language": "EN-us"}, "en")):
                with self.subTest(tool=name, lang=lang):
                    result = await call_tool(name, {**CALLS[name], **args})
                    self.assertEqual((result.get("results") or [result])[0]["name"], raw_names[lang])
                    self.assertEqual(sent[-1], lang)

    async def test_made_up_airline_is_hidden_and_test_fares_are_marked(self):
        made_up = [{"id": f"zz{i}", "owner": {"iata_code": "ZZ"}} for i in range(10)]
        for flags, live in (({"live_mode": False}, False), ({}, False), ({"live_mode": True}, True)):
            with self.subTest(flags=flags):
                offers = [*made_up, {"id": "gf", "owner": {"iata_code": "GF"}, **flags}]
                self.answer(lambda r: httpx.Response(200, json={"data": {"offers": offers, **flags}}))
                result = await call_tool("search_flights", dict(CALLS["search_flights"]))
                self.assertEqual([(o["id"], o["live_mode"]) for o in result["offers"]], [("gf", live)])
                self.assertEqual("note" in result, not live)

    async def test_hotels_are_marked_live_only_with_a_live_key(self):
        rate = {"retailRate": {"total": [{"amount": 90, "currency": "INR"}]}}
        body = {"features": [{"geometry": {"coordinates": [151, -33]}}], "hotels": [{"id": "h", "name": "Inn"}],
                "data": [{"hotelId": "h", "roomTypes": [{"rates": [rate]}]}]}
        self.answer(lambda r: httpx.Response(200, json=body))
        for key, live in (("sand_x", False), ("prod_x", True)):
            with self.subTest(key=key), patch.object(settings, "liteapi_key", key):
                result = await call_tool("search_hotels", dict(CALLS["search_hotels"]))
                self.assertEqual(result["hotels"][0]["live_mode"], live)
                self.assertEqual("note" in result, not live)

    async def test_invalid_input_is_explained(self):
        self.answer(lambda r: httpx.Response(400, text="bad"))
        self.assertIn("lat,lon", (await call_tool("calculate_route", {"origin": "Tokyo Station", "destination": "1,2"}))["error"])
        self.assertIn("Invalid arguments", (await call_tool("search_places", {"nope": 1}))["error"])
        with patch.object(settings, "duffel_api_key", "bad…key"):
            result = await call_tool("search_flights", dict(CALLS["search_flights"]))
        self.assertIn("DUFFEL_API_KEY", result["error"])
        self.assertIn("search_link", result)

    async def test_routes_fall_back_to_estimates(self):
        odd = [lambda r, body=body: httpx.Response(200, json=body) for body in ([], {"routes": [{}], "data": [{}]}, {"routes": None, "data": None})]
        for handler in (*odd, lambda r: httpx.Response(500), lambda r: httpx.Response(200, json={}), lose_connection):
            self.answer(handler)
            route = await call_tool("calculate_route", dict(ROUTES["calculate_route"]))
            matrix = await call_tool("calculate_route_matrix", dict(ROUTES["calculate_route_matrix"]))
            self.assertEqual((route["duration_minutes"], route["estimated"]), (45, True))
            self.assertEqual((matrix["duration_minutes_matrix"], matrix["estimated"]), ([[0, 45], [45, 0]], True))

    async def test_real_routes_are_not_marked_estimated(self):
        summary = {"lengthInMeters": 12000, "travelTimeInSeconds": 1200}
        self.answer(lambda r: httpx.Response(200, json={"routes": [{"summary": summary}]}))
        route = await call_tool("calculate_route", dict(ROUTES["calculate_route"]))
        self.assertEqual((route["duration_minutes"], route.get("estimated")), (20, None))


if __name__ == "__main__":
    unittest.main()
