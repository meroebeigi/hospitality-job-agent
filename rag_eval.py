"""Reproducible labelled RAG retrieval benchmark, independent of job searches."""
import argparse
import json
from pathlib import Path
import tempfile

import agent
import rag


def evaluate(fixture,k=2,embedder=None):
    rows=[]
    with tempfile.TemporaryDirectory() as root:
        kb=rag.KnowledgeBase(Path(root)/"evaluation.sqlite3",embedder)
        for corpus,documents in fixture["corpora"].items():
            kb.replace(corpus,documents)
        for case in fixture["queries"]:
            hits=kb.retrieve(case["corpus"],case["query"],k)
            ids=[h["id"] for h in hits]
            relevant=set(case["relevant"])
            matched=set(ids)&relevant
            ranks=[i for i,id_ in enumerate(ids,1) if id_ in relevant]
            rows.append({"name":case["name"],"query":case["query"],"corpus":case["corpus"],
                         "expected_ids":case["relevant"],"retrieved_ids":ids,
                         "recall_at_k":len(matched)/len(relevant),
                         "precision_at_k":len(matched)/k,
                         "reciprocal_rank":1/min(ranks) if ranks else 0,
                         "scores":[{"id":h["id"],"bm25":h["bm25"],"cosine":h["cosine"],"rank_score":h["score"]} for h in hits]})
        assert all(r["corpus"] in fixture["corpora"] for r in rows)
    def mean(field):
        return round(sum(r[field] for r in rows)/len(rows),4)
    return {"description":fixture["description"],"backend":"hybrid" if embedder else "bm25",
            "embedding_model":getattr(embedder,"model",None),"k":k,"query_count":len(rows),
            "metrics":{"recall_at_k":mean("recall_at_k"),"precision_at_k":mean("precision_at_k"),
                       "mrr_at_k":mean("reciprocal_rank")},"cases":rows,
            "note":"Small hand-labelled offline retrieval benchmark; not evidence of live hiring accuracy or generation faithfulness."}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode",choices=["lexical","hybrid"],default="lexical")
    parser.add_argument("--fixture",type=Path,default=Path(__file__).parent/"examples/rag-evaluation.json")
    parser.add_argument("--k",type=int,default=2)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    agent.load_settings()
    try:
        fixture=json.loads(args.fixture.read_text(encoding="utf-8"))
        result=evaluate(fixture,args.k,rag.configured_embedder(args.mode))
    except (OSError,ValueError,RuntimeError) as error:
        parser.exit(1,f"Evaluation failed: {error}\n")
    output=json.dumps(result,ensure_ascii=False,indent=2)+"\n"
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(output,encoding="utf-8")
    print(output,end="")

if __name__=="__main__":
    main()
