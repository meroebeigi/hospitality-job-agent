"""Offline regression fixtures; entirely fictional employers and candidate."""
import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date, timedelta
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

from openpyxl import load_workbook
from pypdf import PdfReader
import agent
import discovery
import hospitality
import personalize
import research
import tracker

PROFILE = {"name":"Fixture Candidate","preferred_roles":["waiter"],"availability":["weekends"],
           "evidence":[{"id":"CV1","fact":"Worked as a server at a fictional venue.","source":"CV","confirmed":True}]}
VENUE = {"id":"node-123", "name":"Fixture Sushi","category":"restaurant","address":"Fixture Street 12, Test City",
         "lat":55.0,"lon":12.0,"km":0.1,"website":"https://fixture.test",
         "map":"https://www.openstreetmap.org/node/123","mappedEmails":""}
FUTURE = (date.today() + timedelta(days=14)).isoformat()
SOURCE = {"id":"S1","kind":"mapped_official_candidate","url":"https://fixture.test/jobs",
          "text":f"Fixture Sushi, Fixture Street 12, Test City. Sushi and table service. Apply for waiter by {FUTURE}. jobs@fixture.test",
          "checked_at":"fixture"}
RESULT = {"concept":"Sushi restaurant","employer_facts":[{"source_id":"S1","quote":"Sushi and table service.","fact":"Sushi and table service"}],
          "vacancy":{"role":"waiter","source_id":"S1","quote":f"Apply for waiter by {FUTURE}.",
                     "locality_quote":"Fixture Street 12, Test City","deadline":FUTURE,"deadline_quote":f"Apply for waiter by {FUTURE}.",
                     "current_text":True,"application_channel":"email"},
          "application_contact":{"source_id":"S1","quote":f"Apply for waiter by {FUTURE}. jobs@fixture.test","email":"jobs@fixture.test"},
          "preference":"preferred","role":"waiter","restrictions":"none_stated","reason":"role matches"}
LETTER = {"subject":"Application for waiter at Fixture Sushi",
          "body": "Dear Fixture Sushi team,\n\nI am interested in your waiter role because your sushi and table service concept appeals to me. My work as a server at a fictional venue taught me to welcome guests and support my colleagues. I would be glad to contribute to your restaurant team. My CV is attached.\n\nKind regards,\nFixture Candidate",
          "candidate_evidence_ids":["CV1"],"employer_fact_ids":["F1"]}


class V2Tests(unittest.TestCase):
    def test_map_expanded_and_closed_excluded(self):
        with patch("discovery.request_json", return_value={"elements":[
            {"type":"node","id":1,"lat":55,"lon":12,"tags":{"name":"Hotel","tourism":"hotel"}},
            {"type":"node","id":2,"lat":55,"lon":12,"tags":{"name":"Catering","craft":"caterer"}},
            {"type":"node","id":3,"lat":55,"lon":12,"tags":{"name":"Closed","amenity":"restaurant","disused":"yes"}},
        ]}) as request:
            rows = discovery.find_venues({"lat":55,"lon":12},1)
        self.assertEqual({r["category"] for r in rows},{"hotel","caterer"})
        self.assertIn("events_venue", request.call_args.kwargs["data"].decode())
        self.assertIn("lat", rows[0])

    def test_public_page_blocks_private_network(self):
        self.assertFalse(discovery.public_url("http://127.0.0.1/"))
        self.assertFalse(discovery.public_url("http://169.254.169.254/"))
        self.assertFalse(discovery.public_url("file:///etc/passwd"))

    def test_real_route_and_unknown_handling(self):
        with patch("research.request_json", return_value={"routes":[{"duration":"900s"}]}) as request:
            self.assertEqual(research.route_minutes(VENUE, VENUE, "TRANSIT", "fixture"),15)
        self.assertEqual(json.loads(request.call_args.kwargs["data"])["travelMode"], "TRANSIT")
        with patch("research.route_minutes",side_effect=[45,None]):
            row=research.commute(VENUE,VENUE,["TRANSIT","BICYCLE"],30,"fixture")
        self.assertEqual(row["status"],"unknown")
        with patch("research.route_minutes",side_effect=[45,15]):
            self.assertEqual(research.commute(VENUE,VENUE,["TRANSIT","BICYCLE"],30,"fixture")["status"],"within")

    def test_search_does_not_assume_snippets_are_evidence(self):
        with patch("research.search_web",return_value=[{"url":"https://board.test/ad"}]),patch("research.get_page",return_value=None):
            sources, coverage=research.regional_board_pages("Test City",["board.test"],"fixture",1,[])
        self.assertEqual(sources,[])
        self.assertTrue(any(x.get("status")=="unavailable" for x in coverage))

    def test_current_vacancy_and_exact_source_evidence(self):
        with patch("personalize.call_ai",return_value=RESULT):
            assessment=personalize.extract_research(VENUE,[SOURCE],PROFILE)
        self.assertEqual(assessment["vacancy_status"],"advertised_current")
        self.assertEqual(assessment["facts"][0]["url"],SOURCE["url"])
        self.assertEqual(research.verified_contacts(VENUE,[SOURCE],assessment)[0]["email"],"jobs@fixture.test")

    def test_invented_quote_cannot_verify_vacancy(self):
        data=json.loads(json.dumps(RESULT))
        data["vacancy"]["quote"]="An invented vacancy"
        data["employer_facts"][0]["quote"]="Invented details"
        with patch("personalize.call_ai",return_value=data):
            result=personalize.extract_research(VENUE,[SOURCE],PROFILE)
        self.assertEqual(result["vacancy_status"],"no_verified_vacancy")
        self.assertEqual(result["facts"],[])

    def test_missing_deadline_evidence_not_current(self):
        data=json.loads(json.dumps(RESULT))
        data["vacancy"]["deadline_quote"]="absent"
        with patch("personalize.call_ai",return_value=data):
            result=personalize.extract_research(VENUE,[SOURCE],PROFILE)
        self.assertEqual(result["vacancy_status"],"advertised_date_unconfirmed")

    def test_expired_ad_not_prioritized(self):
        old=(date.today()-timedelta(days=1)).isoformat()
        data=json.loads(json.dumps(RESULT).replace(FUTURE,old))
        source=dict(SOURCE,text=SOURCE["text"].replace(FUTURE,old))
        with patch("personalize.call_ai",return_value=data):
            result=personalize.extract_research(VENUE,[source],PROFILE)
        self.assertEqual(result["vacancy_status"],"expired_ad")

    def test_ranking_prioritizes_openings_then_preferences(self):
        rows=[{"name":"unadvertised","km":1,"research":{"vacancy_status":"no_verified_vacancy","preference":"preferred"}},
              {"name":"current","km":2,"research":{"vacancy_status":"advertised_current","preference":"relevant"}}]
        self.assertEqual(sorted(rows,key=hospitality.ranking)[0]["name"],"current")

    def test_profile_requires_confirmed_evidence(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)/"profile.json"
            p.write_text(json.dumps(PROFILE))
            self.assertEqual(personalize.load_profile(p)["name"],PROFILE["name"])
            p.write_text(json.dumps(PROFILE | {"evidence":[{"id":"1","fact":"Fake","source":"CV","confirmed":False}]}))
            with self.assertRaises(ValueError):
                personalize.load_profile(p)

    def test_letter_requires_real_evidence_refs_and_ai_rules(self):
        with patch("personalize.call_ai",return_value=RESULT):
            assessment=personalize.extract_research(VENUE,[SOURCE],PROFILE)
        with patch("personalize.call_ai",return_value=LETTER):
            self.assertEqual(personalize.write_letter(VENUE,assessment,PROFILE),LETTER)
        with patch("personalize.call_ai",return_value=LETTER | {"candidate_evidence_ids":["invented"]}):
            with self.assertRaises(ValueError):
                personalize.write_letter(VENUE,assessment,PROFILE)
        with patch("personalize.call_ai") as ai:
            with self.assertRaises(ValueError):
                personalize.write_letter(VENUE,assessment | {"restrictions":"no_ai"},PROFILE)
            ai.assert_not_called()

    def test_regional_board_requires_actual_quotes(self):
        result={"employers":[{"name":"Fixture Sushi","category":"restaurant","address":"Fake address","quote":"Fixture Sushi, Fixture Street 12, Test City.","address_quote":"Fake address"}]}
        with patch("personalize.call_ai",return_value=result):
            leads=personalize.extract_board_employers(SOURCE,"Test City")
        self.assertIsNone(leads[0]["address"])

    def test_complete_run_writes_one_pdf_and_tracker(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp)
            p=root/"profile.json";p.write_text(json.dumps(PROFILE))
            cv=root/"CV.pdf";cv.write_bytes(b"fixture original CV")
            state=root/"state.json"; excel=root/"tracker.xlsx"; output=root/"emails.pdf"
            args=["run","--coordinates","55,12","--locality","Test City","--profile",str(p),
                  "--resume",str(cv),"--state",str(state),"--excel",str(excel),"--pdf",str(output),"--rag-mode","lexical"]
            with patch.dict(os.environ,{"BRAVE_SEARCH_API_KEY":"fixture","AI_API_KEY":"fixture","AI_MODEL":"fixture"}), \
                 patch("discovery.find_venues",return_value=[VENUE]),patch("research.regional_board_pages",return_value=([],[])), \
                 patch("research.research_venue",return_value=([SOURCE],[])),patch("personalize.call_ai",side_effect=[RESULT,LETTER]),redirect_stdout(io.StringIO()):
                self.assertEqual(hospitality.cli(args),0)
            data=tracker.load(state)
            self.assertEqual(data["applications"][VENUE["id"]]["status"],"needs_review")
            self.assertEqual(data["applications"][VENUE["id"]]["draft_number"],1)
            audit=data["applications"][VENUE["id"]]["rag"]
            self.assertEqual(audit["backend"],"bm25")
            self.assertEqual(audit["selected_candidate_ids"],["CV1"])
            self.assertEqual(audit["selected_employer_ids"],["F1"])
            self.assertEqual(len(audit["citations"]),2)
            self.assertTrue((root/"rag.sqlite3").is_file())
            reader=PdfReader(output)
            text=" ".join(page.extract_text() for page in reader.pages)
            self.assertIn("Fixture Sushi",text)
            self.assertIn("jobs@fixture.test",text)
            self.assertIn("Manual attachment: CV.pdf",text)
            self.assertIn("Fixture Candidate",text)
            self.assertFalse(list(root.glob("*.eml")))
            self.assertEqual(cv.read_bytes(),b"fixture original CV")
            book=load_workbook(excel)
            self.assertIn("Evidence",book.sheetnames)
            self.assertIn("Unresolved board leads",book.sheetnames)
            self.assertIn("RAG audit",book.sheetnames)
            book.close()
            with self.assertRaises(SystemExit):
                hospitality.cli(["gmail-drafts"])


if __name__=="__main__":
    unittest.main()
