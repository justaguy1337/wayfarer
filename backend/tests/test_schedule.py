import unittest
from datetime import datetime

from agent.orchestrator import _full_flight, _restore_offers
from tools.modifier import modify_itinerary
from tools.optimizer import optimize_itinerary
from tools.places import _resolve_categories, _slim_feature
from tools.schedule_rules import flight_limits, is_open, travel_minutes
from tools.validator import coverage_issues, validate_itinerary


def at(value):
    return datetime.fromisoformat(value)


def flight(lands=None, returns=None):
    itineraries = [{"segments": [{"departure_time": "2027-01-09T08:00:00", "arrival_time": lands}]}]
    if returns:
        itineraries.append({"segments": [{"departure_time": returns, "arrival_time": "2027-01-20T23:00:00"}]})
    return {"id": "off_1", "price": 900, "itineraries": itineraries}


# 2027-01-10 is a Sunday, 2027-01-11 a Monday.
class ScheduleRulesTest(unittest.TestCase):
    def test_travel_minutes(self):
        here = {"lat": 35.0, "lon": 139.0}
        self.assertEqual(travel_minutes(here, here), 10)
        self.assertEqual(travel_minutes(here, {"lat": 35.09, "lon": 139.0}), 45)
        self.assertEqual(travel_minutes(here, {"lon": 139.0}), 25)

    def test_is_open(self):
        cases = [
            ("Tu-Su 09:30-17:00", "2027-01-10T10:00", "2027-01-10T12:00", True),
            ("Tu-Su 09:30-17:00", "2027-01-11T10:00", "2027-01-11T12:00", False),
            ("Tu-Su 09:30-17:00", "2027-01-10T16:00", "2027-01-10T18:00", False),
            ("Mo-Su 18:00-02:00", "2027-01-10T20:00", "2027-01-10T21:30", True),
            ("Su 18:00-02:00", "2027-01-11T00:30", "2027-01-11T01:30", True),
            ("Mo-Su 09:00-17:00; Mo off", "2027-01-11T10:00", "2027-01-11T11:00", False),
            ("Mo,We 09:00-12:00,13:00-17:00", "2027-01-11T14:00", "2027-01-11T15:00", True),
            ("Mo-Fr 09:00-12:00, Sa 10:00-14:00", "2027-01-11T10:00", "2027-01-11T11:00", None),
            ("09:00-17:00", "2027-01-11T10:00", "2027-01-11T11:00", True),
            ("24/7", "2027-01-11T10:00", "2027-01-11T11:00", True),
            (None, "2027-01-11T10:00", "2027-01-11T11:00", None),
            ("", "2027-01-11T10:00", "2027-01-11T11:00", None),
            ("sunrise-sunset", "2027-01-11T10:00", "2027-01-11T11:00", None),
            ("Mo-Su 09:00-17:00; PH off", "2027-01-11T10:00", "2027-01-11T11:00", None),
            ("Mo-Su 29:00-31:00", "2027-01-11T10:00", "2027-01-11T11:00", None),
        ]
        for hours, start, end, expected in cases:
            with self.subTest(hours=hours, start=start):
                self.assertIs(is_open(hours, at(start), at(end)), expected)

    def test_flight_limits(self):
        self.assertEqual(
            flight_limits(flight("2027-01-10T18:30:00", "2027-01-14T13:00:00")),
            (at("2027-01-10T20:00"), at("2027-01-14T10:00")),
        )
        self.assertEqual(flight_limits(flight("2027-01-10T18:30:00+09:00")), (at("2027-01-10T20:00"), None))
        for bad in (None, {}, flight("soon"), {"itineraries": [{"segments": []}]}, {"itineraries": "x"}):
            self.assertEqual(flight_limits(bad), (None, None))


def place(name, lat=35.0, lon=139.0, **extra):
    return {"name": name, "lat": lat, "lon": lon, "category": "park", **extra}


def plan(places, start="2027-01-10", end="2027-01-10", **extra):
    return optimize_itinerary("Tokyo", start, end, places, **extra)


def names(day):
    return [a["name"] for a in day["activities"]]


MUSEUM_HOURS = "Tu-Su 09:00-17:00"


class OptimizerTest(unittest.TestCase):
    def test_starts_after_landing(self):
        result = plan([place("A")], flight=flight("2027-01-10T12:00:00"))
        self.assertEqual(result["days"][0]["activities"][0]["start_time"], "13:30")

    def test_ends_before_departure(self):
        result = plan([place(str(i)) for i in range(6)], pace="packed", flight=flight(returns="2027-01-10T16:00:00"))
        activities = result["days"][0]["activities"]
        self.assertEqual([a["end_time"] for a in activities], ["10:30", "12:10"])

    def test_late_arrival_is_travel_day(self):
        result = plan([place("A")], end="2027-01-11", flight=flight("2027-01-10T18:30:00"))
        self.assertTrue(result["days"][0]["travel_day"])
        self.assertEqual([names(d) for d in result["days"]], [[], ["A"]])
        self.assertEqual(coverage_issues(result), [])

    def test_overnight_flight(self):
        result = plan([place("A")], end="2027-01-11", flight=flight("2027-01-11T06:00:00"))
        self.assertTrue(result["days"][0]["travel_day"])
        self.assertEqual(coverage_issues(result), [])

    def test_no_usable_day(self):
        for lands in ("2027-01-10T23:00:00", "2027-01-10T18:30:00", "2027-02-01T10:00:00"):
            with self.subTest(lands=lands):
                self.assertIn("error", plan([place("A")], flight=flight(lands)))

    def test_running_out_of_places_is_not_a_travel_day(self):
        result = plan([place("A")], end="2027-01-11", flight=flight("2027-01-10T10:00:00", "2027-01-11T20:00:00"))
        self.assertEqual([i["type"] for i in coverage_issues(result)], ["EMPTY_DAY"])

    def test_groups_nearby_places(self):
        places = [p for i in range(3) for p in (place(f"N{i}", 35.5 + i / 1000), place(f"S{i}", 35.0 + i / 1000))]
        result = plan(places, end="2027-01-11", pace="relaxed")
        self.assertEqual({frozenset(n[0] for n in names(d)) for d in result["days"]}, {frozenset("N"), frozenset("S")})

    def test_gap_follows_distance(self):
        first, second = plan([place("A"), place("B", 35.09)])["days"][0]["activities"]
        self.assertEqual((first["end_time"], second["start_time"]), ("10:30", "11:15"))

    def test_prefers_open_place(self):
        places = [place("Closed", opening_hours=MUSEUM_HOURS), place("Open", 35.05), place("Also open", 35.06)]
        result = plan(places, start="2027-01-11", end="2027-01-11", daily_end_time="13:00")
        self.assertEqual(set(names(result["days"][0])), {"Open", "Also open"})

    def test_flags_closed_place(self):
        result = plan([place("Closed", opening_hours=MUSEUM_HOURS)], start="2027-01-11", end="2027-01-11")
        activity = result["days"][0]["activities"][0]
        self.assertIn(MUSEUM_HOURS, activity["hours_warning"])
        self.assertEqual(activity["opening_hours"], MUSEUM_HOURS)

    def test_waits_for_opening(self):
        activity = plan([place("Museum", opening_hours="Mo-Su 10:00-17:00")])["days"][0]["activities"][0]
        self.assertEqual(activity["start_time"], "10:00")
        self.assertNotIn("hours_warning", activity)

    def test_accepts_single_digit_hours(self):
        activity = plan([place("A")], daily_start_time="8:30")["days"][0]["activities"][0]
        self.assertEqual(activity["start_time"], "08:30")

    def test_evening_place_goes_in_the_evening(self):
        result = plan([place("Bar", opening_hours="Mo-Su 18:00-02:00"), place("Park")])
        self.assertEqual(names(result["days"][0]), ["Park", "Bar"])
        bar = result["days"][0]["activities"][1]
        self.assertGreaterEqual(bar["start_time"], "18:00")
        self.assertNotIn("hours_warning", bar)
        self.assertTrue(validate_itinerary(result)["valid"])

    def test_day_too_short_for_any_visit_is_a_travel_day(self):
        for count, expected in ((6, [3, 3, 0]), (2, [1, 1, 0])):
            with self.subTest(count=count):
                result = plan([place(str(i)) for i in range(count)], end="2027-01-12",
                              flight=flight("2027-01-09T10:00:00", "2027-01-12T13:00:00"))
                self.assertEqual([len(d["activities"]) for d in result["days"]], expected)
                self.assertEqual(coverage_issues(result), [])

    def test_long_transfer_passes_validation(self):
        result = plan([place("A"), place("B", 35.25)])
        self.assertEqual(validate_itinerary(result), {"valid": True, "issues": []})

    def test_typed_flight_times(self):
        typed = {"landing_time": "2027-01-10T14:00", "return_departure_time": "2027-01-11T14:00"}
        for offer in (None, flight("2027-01-10T08:00:00", "2027-01-11T22:00:00")):
            with self.subTest(offer=bool(offer)):
                result = plan([place(str(i)) for i in range(6)], end="2027-01-11", flight=offer, **typed)
                first, last = result["days"]
                self.assertEqual(first["activities"][0]["start_time"], "15:30")
                self.assertLessEqual(last["activities"][-1]["end_time"], "11:00")
                self.assertIsNone(result["schedule_note"])
                self.assertEqual({k: result[k] for k in typed}, typed)

    def test_rejects_unusable_typed_times(self):
        for value in ("18:00", "2027-01-10", "6pm", 18):
            with self.subTest(value=value):
                self.assertIn("landing_time", plan([place("A")], landing_time=value)["error"])

    def test_notes_unknown_flight_times(self):
        self.assertIn("arrival and departure days", plan([place("A")])["schedule_note"])
        self.assertIn("departure day", plan([place("A")], landing_time="2027-01-10T08:00")["schedule_note"])
        self.assertIn("arrival day", plan([place("A")], return_departure_time="2027-01-10T20:00")["schedule_note"])

    def test_unknown_hours_are_not_flagged(self):
        activity = plan([place("A")])["days"][0]["activities"][0]
        self.assertNotIn("hours_warning", activity)

    def test_all_places_kept(self):
        places = [place(str(i), 35 + i / 100) for i in range(9)] + [{"name": "No location"}]
        result = plan(places, end="2027-01-11", pace="relaxed")
        kept = [n for d in result["days"] for n in names(d)] + [p["name"] for p in result["unscheduled_places"]]
        self.assertCountEqual(kept, [p["name"] for p in places])

    def test_adding_activity_clears_travel_day(self):
        result = plan([place("A")], end="2027-01-11", flight=flight("2027-01-11T06:00:00"))
        changed = modify_itinerary(result, 1, add_activity={"name": "B", "start_time": "10:00", "end_time": "11:00"})
        self.assertNotIn("travel_day", changed["itinerary"]["days"][0])


class PlacesTest(unittest.TestCase):
    def test_category_labels(self):
        cases = {
            "attraction": ["building", "tourism", "tourism.attraction"],
            "museum": ["entertainment", "entertainment.museum"],
            "park": ["leisure", "leisure.park", "tourism.sights"],
            "nature": ["natural", "natural.forest"],
            "restaurant": ["catering", "catering.restaurant"],
            "shopping": ["commercial", "commercial.marketplace"],
            "entertainment": ["entertainment", "entertainment.zoo"],
            None: ["building"],
        }
        for label, categories in cases.items():
            with self.subTest(label=label):
                self.assertEqual(_slim_feature({"categories": categories})["category"], label)
        self.assertIsNone(_slim_feature({})["category"])

    def test_keeps_opening_hours(self):
        self.assertEqual(_slim_feature({"opening_hours": MUSEUM_HOURS})["opening_hours"], MUSEUM_HOURS)

    def test_little_known_places_show_their_other_name(self):
        def name(other, main="Tulum Beach", **props):
            return _slim_feature({"name": main, "name_other": {"alt_name": other}, "categories": ["beach"], **props})["name"]

        self.assertEqual(name("Bagjuna Beach"), "Tulum Beach (Bagjuna Beach)")
        self.assertEqual(name("Bagjuna Beach; Third"), "Tulum Beach (Bagjuna Beach)")
        for other in (None, "", ";", "tulum beach", "Tulum", "बागजुना", "x" * 60):
            with self.subTest(other=other):
                self.assertEqual(name(other), "Tulum Beach")
        self.assertEqual(name("Other", categories=["beach", "tourism.attraction"]), "Tulum Beach")
        self.assertEqual(name("Other", datasource={"raw": {"wikidata": "Q1"}}), "Tulum Beach")
        self.assertIsNone(name("Other", main=None))

    def test_interests(self):
        for query, expected in {
            "temples": "place_of_worship", "hiking trails": "natural", "jazz bars": "catering.bar",
            "beaches": "beach", "art galleries": "gallery", "theme parks": "theme_park",
            "foodie spots": "catering.restaurant", "museum of art": "entertainment.museum", "seafood": "catering.restaurant",
        }.items():
            with self.subTest(query=query):
                self.assertIn(expected, _resolve_categories(query, None))
        self.assertIn("place_of_worship", _resolve_categories("old places", "temple"))
        self.assertNotIn("catering.bar", _resolve_categories("barbecue", None) or "")
        self.assertIsNone(_resolve_categories("xyz", None))


class ValidationTest(unittest.TestCase):
    def issues(self, activity, landing=None):
        day = {"day_number": 1, "date": "2027-01-11", "activities": [{"name": "A", **activity}]}
        itinerary = {"start_date": "2027-01-11", "end_date": "2027-01-11", "days": [day], "flight": landing}
        return [issue["type"] for issue in validate_itinerary(itinerary)["issues"]]

    def test_flight_conflict(self):
        morning = {"start_time": "10:00", "end_time": "11:00"}
        self.assertEqual(self.issues(morning, flight("2027-01-11T12:00:00")), ["FLIGHT_CONFLICT"])
        self.assertEqual(self.issues(morning, flight("2027-01-10T12:00:00", "2027-01-11T13:00:00")), ["FLIGHT_CONFLICT"])
        self.assertEqual(self.issues(morning, flight("2027-01-11T08:30:00", "2027-01-11T14:00:00")), [])

    def test_typed_landing_conflict(self):
        result = plan([place("A")], landing_time="2027-01-10T12:00")
        result["days"][0]["activities"][0].update(start_time="10:00", end_time="11:00")
        self.assertEqual([i["type"] for i in validate_itinerary(result)["issues"]], ["FLIGHT_CONFLICT"])

    def test_closed(self):
        morning = {"start_time": "10:00", "end_time": "11:00"}
        self.assertEqual(self.issues({**morning, "opening_hours": MUSEUM_HOURS}), ["CLOSED"])
        self.assertEqual(self.issues(morning), [])

    def test_idle_gap_is_still_flagged(self):
        day = {"day_number": 1, "date": "2027-01-11", "activities": [
            {**place("A"), "start_time": "09:00", "end_time": "10:00"},
            {**place("B"), "start_time": "13:00", "end_time": "14:00"},
        ]}
        itinerary = {"start_date": "2027-01-11", "end_date": "2027-01-11", "days": [day]}
        self.assertEqual([i["type"] for i in validate_itinerary(itinerary)["issues"]], ["EXCESSIVE_TRAVEL_GAP"])

    def test_restores_flight_for_every_itinerary_tool(self):
        offer = flight("2027-01-11T12:00:00")
        for name, args in (
            ("optimize_itinerary", {"flight": {"id": "off_1"}}),
            ("modify_itinerary", {"itinerary": {"flight": {"id": "off_1"}}}),
            ("validate_itinerary", {"itinerary": {"flight": {"id": "off_1"}}}),
        ):
            with self.subTest(name=name):
                _restore_offers(args, [offer], [])
                self.assertEqual(args.get("itinerary", args)["flight"]["itineraries"], offer["itineraries"])
        for args in ({}, {"flight": "x"}, {"itinerary": "x"}, {"itinerary": {"flight": None}}):
            _restore_offers(args, [offer], [])

    def test_full_flight(self):
        offer = flight("2027-01-11T12:00:00")
        merged = _full_flight({"id": "off_1", "price": 5, "itineraries": []}, [offer])
        self.assertEqual((merged["itineraries"], merged["price"]), (offer["itineraries"], 5))
        for chosen, options in (({"id": "other"}, [offer]), ({"price": 5}, [offer]), ({"id": "off_1"}, None)):
            self.assertEqual(_full_flight(chosen, options), chosen)


if __name__ == "__main__":
    unittest.main()
