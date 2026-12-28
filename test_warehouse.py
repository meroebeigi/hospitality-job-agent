"""Warehouse-specific regression tests using fictional records only."""
import argparse
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch

from pypdf import PdfReader
from openpyxl import load_workbook
import discovery
import hospitality
import personalize
import tracker
import research

DATE=(date.today()+timedelta(days=10)).isoformat()
PROFILE={"name":"Test Candidate","preferred_roles":["warehouse assistant","vikar"],"availability":["weekends"],
         "evidence":[{"id":"CV1","fact":"Organized products on a retail shift in a fictional shop.","source":"CV","confirmed":True}]}
BASE={"id":"node-71","name":"Fixture Fulfilment","category":"warehouse","worksite_type":"warehouse_candidate",
      "address":"Fiction Road 10, Test City","lat":55,"lon":12,"km":0.1,"website":"https://fixture.test",
      "map":"https://www.openstreetmap.org/node/71","mappedEmails":""}
SOURCE={"id":"S1","kind":"mapped_official_candidate","url":"https://fixture.test/job",
        "text":f"Fixture Fulfilment at Fiction Road 10, Test City. We fulfil online orders. Warehouse assistant vikariat. Apply by {DATE}. Requires forklift certificate. jobs@fixture.test"}
RESULT={"concept":"Online fulfilment","employer_facts":[{"source_id":"S1","quote":"We fulfil online orders.","fact":"Online order fulfilment"}],
        "vacancy":{"role":"warehouse assistant","source_id":"S1","quote":"Warehouse assistant vikariat.",
                   "locality_quote":"Fiction Road 10, Test City","deadline":DATE,"deadline_quote":f"Apply by {DATE}.","current_text":True},
        "role":"warehouse assistant","preference":"preferred","relevance":"confirmed","job_type":"vikariat",
        "requirements":[{"source_id":"S1","quote":"Requires forklift certificate.","fact":"Forklift certificate required"}],
        "restrictions":"none_stated"}
LETTER={"subject":"Warehouse assistant application",
        "body":"Dear Fixture Fulfilment team,\n\nI am interested in your online order fulfilment operation and warehouse assistant opportunities. My experience organizing products in retail has helped me appreciate careful handling, organization and teamwork. I would like to bring this experience to your workplace and learn the warehouse processes required for the role. My CV is attached.\n\nKind regards,\nTest Candidate",
        "candidate_evidence_ids":["CV1"],"employer_fact_ids":["F1"]}


class WarehouseTests(unittest.TestCase):
    def test_map_categories_and_staffing_distinction(self):
        with patch("discovery.request_json",return_value={"elements":[
            {"type":"node","id":1,"lat":55,"lon":12,"tags":{"name":"Fixture warehouse","building":"warehouse"}},
            {"type":"node","id":2,"lat":55,"lon":12,"tags":{"name":"Fixture agent","office":"employment_agency"}},
            {"type":"node","id":3,"lat":55,"lon":12,"tags":{"name":"Big store","shop":"department_store"}},
            {"type":"node","id":4,"lat":55,"lon":12,"tags":{"building":"warehouse"}}
        ]}) as request:
            rows=discovery.find_venues({"lat":55,"lon":12},5,sector="warehouse")
        self.assertEqual({r["worksite_type"] for r in rows},{"warehouse_candidate","staffing_agency_office","retail_stockroom_candidate"})
        self.assertIn("employment_agency",request.call_args.kwargs["data"].decode())
        self.assertEqual(len(rows),3)

    def test_warehouse_evidence_and_certificate_prompt(self):
        with patch("personalize.call_ai",return_value=RESULT) as ai:
            result=personalize.extract_research(BASE,[SOURCE],PROFILE,sector="warehouse")
        self.assertEqual(result["vacancy_status"],"advertised_current")
        self.assertEqual(result["requirements"][0]["fact"],"Forklift certificate required")
        self.assertIn("warehouse",ai.call_args.args[0])
        with patch("personalize.call_ai",return_value=LETTER) as ai:
            personalize.write_letter(BASE,result,PROFILE,sector="warehouse")
            self.assertIn("forklift",ai.call_args.args[0])
            self.assertIn("vikar",ai.call_args.args[0])

    def test_agency_office_not_confirmed_worksite(self):
        office=BASE | {"worksite_type":"staffing_agency_office"}
        with patch("personalize.call_ai",return_value=RESULT):
            result=personalize.extract_research(office,[SOURCE],PROFILE,sector="warehouse")
        self.assertNotEqual(result["vacancy_status"],"advertised_current")

    def test_unknown_agency_placement_kept_unresolved(self):
        args=argparse.Namespace(locality="Test City",search_pages=1,search_term=None,sector="warehouse",radius_km=5)
        identified={"name":"Fixture agency","address":None,"category":"staffing_agency_placement","board_url":"https://fixture.test/job"}
        with patch("research.regional_board_pages",return_value=([SOURCE],[])),patch("personalize.extract_board_employers",return_value=[identified]):
            rows=[]
            _,unresolved=hospitality.merge_regional_boards(rows,{"lat":55,"lon":12},args,"fixture",["fixture.test"])
        self.assertEqual(rows,[])
        self.assertIn("No verified",unresolved[0]["reason"])

    def test_warehouse_pdf_and_tracker(self):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
            root=Path(temp)
            profile=root/"profile.json";profile.write_text(json.dumps(PROFILE))
            cv=root/"CV.pdf";cv.write_bytes(b"fixture CV")
            state=root/"state.json";excel=root/"tracker.xlsx";pdf=root/"all.pdf"
            office=BASE | {"id":"node-72","name":"Fixture agency","worksite_type":"staffing_agency_office"}
            with patch.dict(os.environ,{"BRAVE_SEARCH_API_KEY":"fixture","AI_API_KEY":"fixture","AI_MODEL":"fixture","GOOGLE_ROUTES_API_KEY":"fixture"}), \
                 patch("discovery.find_venues",return_value=[BASE,office]),patch("research.regional_board_pages",return_value=([],[])) as board, \
                 patch("research.research_venue",return_value=([SOURCE],[])),patch("personalize.call_ai",side_effect=[RESULT,LETTER,RESULT,LETTER]), \
                 patch("research.commute",return_value={"status":"within","minutes":{"TRANSIT":12}}) as commute,redirect_stdout(io.StringIO()):
                result=hospitality.cli(["run","--coordinates","55,12","--locality","Test City","--max-minutes","30","--travel-mode","TRANSIT",
                                        "--profile",str(profile),"--resume",str(cv),"--state",str(state),"--excel",str(excel),"--pdf",str(pdf),"--rag-mode","lexical"],sector="warehouse")
            self.assertEqual(result,0)
            self.assertEqual(commute.call_count,1) # no route to agency office treated as worksite
            self.assertIn("jks.dk",board.call_args.args[1])
            rows=tracker.load(state)["applications"]
            self.assertEqual(rows["node-72"]["commute"]["status"],"agency_worksite_unknown")
            self.assertEqual(rows["node-71"]["draft_number"],1)
            self.assertEqual(rows["node-71"]["rag"]["selected_employer_ids"],["F1"])
            self.assertEqual(len(rows["node-71"]["rag"]["citations"]),2)
            text=" ".join(page.extract_text() for page in PdfReader(pdf).pages)
            self.assertIn("2 drafts",text)
            self.assertIn("Warehouse assistant application",text)
            book=load_workbook(excel)
            self.assertIn("Job requirements",book.sheetnames)
            self.assertIn("RAG audit",book.sheetnames)
            book.close()

if __name__=="__main__":
    unittest.main()
