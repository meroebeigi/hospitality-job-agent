"""Denmark scope and comprehensive source coverage, with offline fixtures."""
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit, parse_qs

import denmark_sources
import discovery
import research
import hospitality


class DenmarkSourcesTests(unittest.TestCase):
    def test_registry_includes_main_and_specific_platforms(self):
        h = denmark_sources.default_boards("hospitality")
        w = denmark_sources.default_boards("warehouse")
        for shared in ("jobindex.dk", "jobnet.dk", "workindenmark.jobnet.dk", "eures.europa.eu",
                       "dk.indeed.com", "dk.jooble.org", "linkedin.com/jobs", "jobdanmark.dk",
                       "jobsearch.dk", "dk-jobs.dk", "jobportal.3f.dk", "moment.dk", "temply.com"):
            self.assertIn(shared,h)
            self.assertIn(shared,w)
        for source in ("hospitunity.dk","gastrojob.dk","jomp.dk","peebls.com"):
            self.assertIn(source,h)
        for source in ("jks.dk","randstad.dk","jobteam.dk","bechpersonale.dk","temp-team.dk"):
            self.assertIn(source,w)
        for retired in ("ofir.dk","chabber.dk","adecco.dk"):
            self.assertNotIn(retired,h+w)
        self.assertEqual(len(h),len(set(h)))
        self.assertEqual(len(w),len(set(w)))
        self.assertGreaterEqual(len(h),25)
        self.assertGreaterEqual(len(w),25)

    def test_scope_accepts_public_linkedin_jobs_but_not_posts(self):
        self.assertTrue(denmark_sources.scope_matches("https://dk.linkedin.com/jobs/view/123","linkedin.com/jobs"))
        self.assertFalse(denmark_sources.scope_matches("https://dk.linkedin.com/posts/123","linkedin.com/jobs"))
        self.assertFalse(denmark_sources.scope_matches("https://linkedin.com.evil.test/jobs/view/123","linkedin.com/jobs"))
        self.assertFalse(research.public_job_url("https://www.facebook.com/jobs/123"))
        self.assertTrue(research.public_job_url("https://dk.linkedin.com/jobs/view/123"))

    def test_all_platforms_searched_in_danish_and_english(self):
        for sector in ("hospitality","warehouse"):
            boards = denmark_sources.default_boards(sector)
            with patch("research.search_web",return_value=[]) as search:
                records, coverage=research.regional_board_pages("Copenhagen",boards,"fixture",1,None,sector=sector)
            self.assertFalse(records)
            for scope in boards:
                for lang in ("da","en"):
                    self.assertTrue(any(f"site:{scope} " in call.args[0] and call.kwargs.get("lang")==lang
                                        for call in search.call_args_list))
            self.assertTrue(all(row["status"] in {"no_index_results","searched"} for row in coverage))
            self.assertIn("København",search.call_args_list[0].args[0])

    def test_brave_query_targets_denmark_and_language(self):
        with patch("research.request_json",return_value={"web":{"results":[]}}) as req:
            research.search_web("test", "fixture", lang="en")
        query=parse_qs(urlsplit(req.call_args.args[0]).query)
        self.assertEqual(query["country"],["DK"])
        self.assertEqual(query["search_lang"],["en"])

    def test_denmark_geocode_rejects_foreign_country(self):
        reply={"results":[{"lat":55,"lon":12,"formatted":"Test", "country_code":"dk"}]}
        with patch("discovery.request_json",return_value=reply) as req:
            self.assertEqual(discovery.geocode("Test", "fixture", country="DK")["country_code"],"dk")
        query=parse_qs(urlsplit(req.call_args.args[0]).query)
        self.assertEqual(query["filter"],["countrycode:dk"])
        with patch("discovery.request_json",return_value={"results":[{"lat":55,"lon":12,"country_code":"se"}]}):
            with self.assertRaises(ValueError):
                discovery.geocode("Test", "fixture", country="DK")

    def test_denmark_map_boundary_filters_both_sectors(self):
        for sector in ("hospitality","warehouse"):
            with patch("discovery.request_json",return_value={"elements":[
                {"type":"node","id":9,"lat":55,"lon":12,"tags":{"name":"Not Danish","addr:country":"SE","amenity":"restaurant"}},
                {"type":"node","id":10,"lat":55,"lon":12,"tags":{"name":"Danish fixture","addr:country":"DK","amenity":"restaurant"}},
            ]}) as request:
                rows=discovery.find_venues({"lat":55,"lon":12},1,sector=sector,country="DK")
            query=parse_qs(request.call_args.kwargs["data"].decode())["data"][0]
            self.assertIn('ISO3166-1"="DK"',query)
            self.assertIn("(area.dk)",query)
            self.assertIn("(around:",query)
            self.assertEqual([r["name"] for r in rows],["Danish fixture"])

    def test_coverage_reports_inaccessible_and_partial_sources(self):
        results=[{"url":"https://jobindex.dk/job/fixture"}]
        with patch("research.search_web",return_value=results),patch("research.get_page",return_value=None):
            sources, coverage=research.regional_board_pages("Hørsholm",["jobindex.dk"],"fixture",1,[],sector="hospitality")
        self.assertFalse(sources)
        entries=[r for r in coverage if r.get("query")]
        self.assertEqual(len(entries),2)
        self.assertEqual(entries[0]["unavailable"],1)
        self.assertEqual(entries[1]["duplicates"],1)
        self.assertEqual(entries[0]["platform"],"Jobindex")


if __name__=="__main__":
    unittest.main()
