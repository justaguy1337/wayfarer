import unittest
from unittest.mock import patch

from tools import geocode, places


def place(name, languages=0, **props):
    raw = {f"name:{i}": name for i in range(languages)} | props.pop("raw", {})
    return {"properties": {"name": name, "categories": [], "datasource": {"raw": raw}, **props}}


class FamousPlacesTest(unittest.IsolatedAsyncioTestCase):
    async def search(self, *replies, area="city", query="temples", count=20, bbox=None):
        """Returns the names found and the filters used."""
        self.sent = []
        replies = list(replies)

        async def request(_service, _setting, _method, url, *, params, **_options):
            if url == geocode.GEOCODE_URL:
                return {"features": [{"bbox": bbox, "geometry": {"coordinates": [2, 1]}, "properties": {"place_id": "AREA", "result_type": area}}]}
            self.sent.append(params)
            return {"features": replies.pop(0)}

        with patch.object(geocode, "request_json", request), patch.object(places, "request_json", request):
            found = await places.search_places(query, "Kyoto", count)
        self.note = found.get("note", "")
        return [r["name"] for r in found["results"]]

    async def test_well_known_places_come_first(self):
        found = [
            place("Corner shrine"), place("Local sight", categories=["tourism.attraction"]), place("Known", raw={"wikidata": "Q1"}),
            place("Kinkaku-ji", 14, raw={"wikidata": "Q2"}), place("Kiyomizu-dera", 11), place("Corner shrine two"),
        ]
        self.assertEqual(await self.search(found, count=5), ["Kinkaku-ji", "Kiyomizu-dera", "Local sight", "Known", "Corner shrine"])
        self.assertEqual(self.sent[0]["filter"], "place:AREA")
        self.assertNotIn("bias", self.sent[0])

    async def test_the_same_place_is_listed_once(self):
        self.assertEqual(await self.search([place("Uddo Beach"), place("Uddo beach", 3), place(None), place("Baga")], count=2), ["Uddo beach", "Baga"])

    async def test_a_small_area_is_topped_up_from_around_it(self):
        names = await self.search([place("Inside")], [place("Quiet nearby"), place("Famous nearby", 30), place("Inside")])
        self.assertEqual(names, ["Famous nearby", "Inside", "Quiet nearby"])
        self.assertEqual([p["filter"] for p in self.sent], ["place:AREA", "circle:2,1,15000"])
        self.assertNotIn("bias", self.sent[1])

    async def test_food_stays_close_and_whole_regions_are_covered(self):
        for query, area, filter_, biased in (
            ("restaurants", "city", "circle:2,1,15000", True), ("restaurants", "state", "place:AREA", False),
            ("beaches", "state", "place:AREA", False), ("temples", "suburb", "circle:2,1,15000", True),
            ("temples", "amenity", "circle:2,1,15000", True), ("temples", None, "circle:2,1,15000", True),
        ):
            with self.subTest(query=query, area=area):
                await self.search([place("a"), place("b")], area=area, query=query, count=2)
                self.assertEqual((self.sent[0]["filter"], "bias" in self.sent[0], len(self.sent)), (filter_, biased, 1))

    async def test_an_island_listed_as_a_landmark_counts_as_a_region(self):
        for bbox, filter_ in (([25.4, 36.3, 25.5, 36.5], "place:AREA"), ([2.29, 48.85, 2.3, 48.86], "circle:2,1,15000"), ([1], "circle:2,1,15000")):
            with self.subTest(bbox=bbox):
                await self.search([place("a")], area="amenity", bbox=bbox, count=1)
                self.assertEqual(self.sent[0]["filter"], filter_)

    async def test_part_of_an_address_is_never_used_as_the_name(self):
        found = [
            place("Palais de Justice", address_line1="Escalier I", raw={"name:en": "Palace of Justice"}),
            place("Tour Montparnasse", address_line1="Rue du Départ"), place(None, address_line1="Unnamed Road"), place(2),
        ]
        self.assertEqual(await self.search(found, count=3), ["Palace of Justice", "Tour Montparnasse", "Unnamed Road"])
        self.assertIn("2", await self.search(found, count=4))

    async def test_a_region_too_big_to_cover_asks_for_its_towns(self):
        many = [place(f"p{i}") for i in range(places.CANDIDATES)]
        for area, found, asks in (("state", many, True), ("state", many[:-1], False), ("city", many, False)):
            with self.subTest(area=area, found=len(found)):
                names = await self.search(found, area=area)
                self.assertEqual("towns" in self.note, asks)
                self.assertEqual(bool(names), not asks)

    async def test_a_big_island_asks_for_its_towns_without_searching(self):
        for query in ("temples", "restaurants"):
            self.assertEqual(await self.search(area="amenity", query=query, bbox=[114.4, -8.9, 115.7, -8.1]), [])
            self.assertIn("towns", self.note)
            self.assertEqual(self.sent, [])

    async def test_nearest_order_is_kept_for_food(self):
        self.assertEqual(await self.search([place("Next door"), place("Famous far away", 9)], query="restaurants", count=2), ["Next door", "Famous far away"])


if __name__ == "__main__":
    unittest.main()
