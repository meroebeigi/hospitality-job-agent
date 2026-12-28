"""Offline RAG regression tests, no network or private candidate files."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import rag
import rag_eval
import rag_demo
import personalize


class FixtureEmbedder:
    """Hand-coded vectors are only a test double, not a semantic model benchmark."""
    identity="fixture|v1"; model="fixture-vectors"
    def __init__(self):
        self.calls=0
    def embed(self,texts):
        self.calls+=1
        def v(text):
            text=text.casefold()
            return [float(any(word in text for word in group)) for group in
                    (("lager","pluk","packing","warehouse","fulfil"),("sushi","restaurant","tjener","server"),("python","engineering","numerical"))]
        return [v(text) for text in texts]


class RagTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"rag.sqlite3"

    def tearDown(self):
        self.tmp.cleanup()

    def test_exact_chunk_offsets_and_overlap(self):
        text=" ".join(f"ord{i} æøå" for i in range(40))
        chunks=list(rag.chunk_text(text,size=10,overlap=3))
        self.assertGreater(len(chunks),1)
        for start,end,chunk in chunks:
            self.assertEqual(text[start:end],chunk)
        self.assertLess(chunks[1][0],chunks[0][1])
        self.assertEqual(chunks[-1][1],len(text))

    def test_persistent_store_namespace_isolation_and_refresh(self):
        kb=rag.KnowledgeBase(self.path)
        kb.replace("hospitality:employer:1:sources",[{"id":"s1","text":"sushi restaurant"}])
        kb.replace("warehouse:employer:1:sources",[{"id":"s1","text":"warehouse packing"}])
        reloaded=rag.KnowledgeBase(self.path)
        hits=reloaded.retrieve("hospitality:employer:1:sources","warehouse packing",1)
        self.assertEqual(hits[0]["text"],"sushi restaurant")
        reloaded.replace("hospitality:employer:1:sources",[{"id":"s2","text":"new menu"}])
        self.assertEqual([d["id"] for d in reloaded.docs("hospitality:employer:1:sources")],["s2"])
        reloaded.replace("hospitality:employer:1:sources",[])
        self.assertEqual(reloaded.retrieve("hospitality:employer:1:sources","new menu",1),[])

    def test_candidate_profiles_have_private_unique_namespaces(self):
        kb=rag.KnowledgeBase(self.path)
        profile={"name":"Fiction A","evidence":[{"id":"C1","fact":"table service","source":"CV","confirmed":True}]}
        first=rag.index_candidate(kb,"hospitality",profile)
        second=rag.index_candidate(kb,"hospitality",{"name":"Fiction B","evidence":[{"id":"C1","fact":"warehouse stock","source":"CV","confirmed":True}]})
        self.assertNotEqual(first,second)
        self.assertEqual(kb.retrieve(first,"warehouse stock",1)[0]["text"],"table service")
        self.assertEqual(kb.retrieve(second,"warehouse stock",1)[0]["text"],"warehouse stock")

    def test_hybrid_semantic_ranking_and_embedding_cache(self):
        model=FixtureEmbedder()
        kb=rag.KnowledgeBase(self.path,model)
        kb.replace("test",[{"id":"A","text":"Python numerical engineering"},{"id":"B","text":"warehouse packing fulfilment"},{"id":"C","text":"sushi restaurant"}])
        hits=kb.retrieve("test","lager pluk",1)
        self.assertEqual(hits[0]["id"],"B")
        self.assertEqual(hits[0]["cosine"],1.0)
        self.assertEqual(hits[0]["bm25"],0.0)
        calls=model.calls
        kb.retrieve("test","lager pluk",1)
        self.assertEqual(model.calls,calls)
        again=rag.KnowledgeBase(self.path,model)
        again.retrieve("test","lager pluk",1)
        self.assertEqual(model.calls,calls)

    def test_api_embedder_validates_response_order(self):
        embedder=rag.APIEmbedder("https://fixture.test/embeddings","fixture","private-test-key")
        with patch("rag.request_json",return_value={"data":[{"index":1,"embedding":[0.,1.]},{"index":0,"embedding":[1.,0.]}]}) as request:
            self.assertEqual(embedder.embed(["a","b"]),[[1.,0.],[0.,1.]])
            self.assertEqual(json.loads(request.call_args.kwargs["data"])["input"],["a","b"])
        with patch("rag.request_json",return_value={"data":[{"index":0,"embedding":[1.,0.]}]}):
            with self.assertRaises(RuntimeError):
                embedder.embed(["a","b"])

    def test_different_embedding_host_needs_own_key(self):
        with patch.dict(os.environ,{"AI_API_KEY":"chat-key","AI_EMBEDDING_MODEL":"fixture","AI_CHAT_URL":"https://chat.test/v1/chat/completions",
                                    "AI_EMBEDDING_URL":"https://different.test/v1/embeddings","AI_EMBEDDING_API_KEY":""},clear=True):
            with self.assertRaises(ValueError):
                rag.configured_embedder("hybrid")
        with patch.dict(os.environ,{"AI_API_KEY":"chat-key","AI_EMBEDDING_MODEL":"fixture","AI_CHAT_URL":"https://chat.test/v1/chat/completions"},clear=True):
            embedder=rag.configured_embedder("hybrid")
            self.assertEqual(embedder.endpoint,"https://chat.test/v1/embeddings")

    def test_prepared_rag_context_restricts_letter_evidence(self):
        kb=rag.KnowledgeBase(self.path)
        profile={"name":"Fiction Candidate","preferred_roles":["waiter"],"evidence":[
            {"id":"CV1","fact":"waiter table service and sushi restaurant","source":"CV","confirmed":True},
            {"id":"CV2","fact":"Python numerical modelling","source":"CV","confirmed":True}]}
        venue={"id":"node-1","name":"Fiction Sushi","category":"restaurant"}
        sources=[{"id":"S1","url":"https://fixture.test/menu","text":"We serve sushi and table service.","checked_at":"fixture"},
                 {"id":"S2","url":"https://fixture.test/policy","text":"Cookie policy browser analytics.","checked_at":"fixture"}]
        assessment={"role":"waiter","concept":"sushi table service","facts":[
            {"id":"F1","source_id":"S1","quote":"We serve sushi and table service.","fact":"Sushi table service"},
            {"id":"F2","source_id":"S2","quote":"Cookie policy browser analytics.","fact":"Website policy"},
            {"id":"F3","source_id":"S2","quote":"Invented quote","fact":"Unverified event claim"}],
            "restrictions":"none_stated","vacancy":None}
        ns=rag.index_candidate(kb,"hospitality",profile)
        sorted_sources,hits=rag.prioritized_sources(kb,"hospitality",venue,sources,profile,1)
        self.assertEqual(len(sorted_sources),2) # full preflight coverage retained
        self.assertEqual(hits[0]["metadata"]["source_id"],"S1")
        selected,person,audit=rag.prepare_context(kb,"hospitality",venue,sources,assessment,profile,ns,1,hits)
        self.assertEqual([f["id"] for f in selected["facts"]],["F1"])
        self.assertEqual([f["id"] for f in person["evidence"]],["CV1"])
        self.assertNotIn("F3",[d["id"] for d in kb.docs(rag.employer_namespace("hospitality","node-1","facts"))])
        references=rag.validate_citations({"candidate_evidence_ids":["CV1"],"employer_fact_ids":["F1"]},audit)
        self.assertEqual(references[1]["metadata"]["url"],"https://fixture.test/menu")
        with self.assertRaises(ValueError):
            rag.validate_citations({"candidate_evidence_ids":["CV2"],"employer_fact_ids":["F1"]},audit)

    def test_independent_judge_flags_unsupported_claim(self):
        letter={"body":"I have a forklift certificate."}
        with patch("personalize.call_ai",return_value={"supported":False,"unsupported_claims":["forklift certificate"]}):
            self.assertFalse(personalize.judge_grounding(letter,{"facts":[]},{"evidence":[]})["supported"])
        with patch("personalize.call_ai",return_value={"supported":False,"unsupported_claims":["invented text not in letter"]}):
            with self.assertRaises(ValueError):
                personalize.judge_grounding(letter,{"facts":[]},{"evidence":[]})

    def test_both_demo_sectors_retrieve_distinct_relevant_candidate_context(self):
        for sector,expected in (("hospitality",{"C1","C4"}),("warehouse",{"C2","C5"})):
            with self.subTest(sector=sector):
                venue,sources,assessment=rag_demo.scenario(sector)
                kb=rag.KnowledgeBase(self.path)
                ns=rag.index_candidate(kb,sector,rag_demo.PROFILE)
                ordered,hits=rag.prioritized_sources(kb,sector,venue,sources,rag_demo.PROFILE,2)
                selected,profile,audit=rag.prepare_context(kb,sector,venue,ordered,assessment,rag_demo.PROFILE,ns,2,hits)
                self.assertEqual(set(audit["selected_candidate_ids"]),expected)
                self.assertEqual(len(selected["facts"]),2)
                self.assertTrue(all(f["url"].startswith("https://example.invalid/") for f in selected["facts"]))

    def test_hybrid_context_uses_real_retrieval_path_with_fixture_vectors(self):
        venue,sources,assessment=rag_demo.scenario("warehouse")
        kb=rag.KnowledgeBase(self.path,FixtureEmbedder())
        ns=rag.index_candidate(kb,"warehouse",rag_demo.PROFILE)
        ordered,hits=rag.prioritized_sources(kb,"warehouse",venue,sources,rag_demo.PROFILE,2)
        selected,profile,audit=rag.prepare_context(kb,"warehouse",venue,ordered,assessment,rag_demo.PROFILE,ns,2,hits)
        self.assertEqual(audit["backend"],"hybrid")
        self.assertEqual(audit["embedding_model"],"fixture-vectors")
        self.assertTrue(all(h["cosine"] is not None for h in audit["candidate_hits"]))
        self.assertEqual(len(profile["evidence"]),2)
        self.assertEqual(len(selected["facts"]),2)

    def test_labelled_fixture_evaluation_reproducible(self):
        fixture=json.loads((Path(__file__).parent/"examples/rag-evaluation.json").read_text())
        result=rag_eval.evaluate(fixture,2)
        baseline=json.loads((Path(__file__).parent/"examples/rag-evaluation-baseline.json").read_text())
        self.assertEqual(result["metrics"],baseline["metrics"])
        self.assertEqual(result["query_count"],8)
        self.assertLess(result["metrics"]["recall_at_k"],1.0) # exposes the lexical challenge
        self.assertGreater(result["metrics"]["recall_at_k"],0.5)

if __name__=="__main__":
    unittest.main()
