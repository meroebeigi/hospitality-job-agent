"""Small reproducible RAG demo with explicitly fictional evidence.

No job search, private CV, or mail action. By default no generation API needed.
Use a configured semantic embedding provider with --mode hybrid.
"""
import argparse
import json
from pathlib import Path
import tempfile

import agent
import personalize
import rag


PROFILE={"name":"Fictional Candidate","preferred_roles":["waiter","warehouse assistant"],
         "availability":["Weekends (fictional)"],"evidence":[
    {"id":"C1","fact":"Coordinated guest arrivals and table service during large wedding banquets.","source":"Fictional CV: guest-service example","confirmed":True},
    {"id":"C2","fact":"Organized retail stock, picked and packed customer orders, and checked inventory.","source":"Fictional CV: retail example","confirmed":True},
    {"id":"C3","fact":"Analyzed numerical engineering models with Python.","source":"Fictional CV: engineering example","confirmed":True},
    {"id":"C4","fact":"Welcomed restaurant guests and explained the menu as a server.","source":"Fictional CV: hospitality example","confirmed":True},
    {"id":"C5","fact":"Checked incoming shipments against stock records and reported discrepancies.","source":"Fictional CV: logistics example","confirmed":True},
    {"id":"C6","fact":"Interested in practicing Danish through everyday conversation.","source":"Fictional profile: motivation example","confirmed":True}]}


def scenario(sector):
    if sector=="hospitality":
        venue={"id":"fiction-h","name":"Fictional Harbour Bistro","category":"restaurant"}
        public=[("S1","https://example.invalid/bistro/events","Our restaurant hosts large wedding banquets and private events. Our team provides personal table service."),
                ("S2","https://example.invalid/bistro/menu","We serve sushi and seasonal seafood with careful menu explanations."),
                ("S3","https://example.invalid/bistro/policy","Our cookie policy explains website analytics.")]
        facts=[("F1","S1","Our restaurant hosts large wedding banquets and private events.","Hosts large events and wedding banquets"),
               ("F2","S1","Our team provides personal table service.","Personal table service"),
               ("F3","S2","We serve sushi and seasonal seafood with careful menu explanations.","Sushi and menu explanations")]
        role="event waiter"
    else:
        venue={"id":"fiction-w","name":"Fictional Webshop Fulfilment","category":"warehouse"}
        public=[("S1","https://example.invalid/warehouse/operations","We pick and pack online customer orders. We check warehouse inventory and incoming stock."),
                ("S2","https://example.invalid/warehouse/team","Our distribution team organizes dispatch and checks incoming shipments."),
                ("S3","https://example.invalid/warehouse/policy","Our cookie policy explains website analytics.")]
        facts=[("F1","S1","We pick and pack online customer orders.","Picks and packs online orders"),
               ("F2","S1","We check warehouse inventory and incoming stock.","Inventory and incoming stock"),
               ("F3","S2","Our distribution team organizes dispatch and checks incoming shipments.","Dispatch and shipment checks")]
        role="warehouse assistant"
    sources=[{"id":i,"url":url,"text":text,"checked_at":"fictional snapshot","kind":"search_candidate"} for i,url,text in public]
    by_id={s["id"]:s for s in sources}
    assessment={"facts":[{"id":i,"source_id":sid,"fact":fact,"quote":quote,"url":by_id[sid]["url"]} for i,sid,quote,fact in facts],
                "role":role,"concept":venue["name"],"vacancy_status":"no_verified_vacancy","vacancy":None,
                "restrictions":"none_stated","preference":"preferred","requirements":[]}
    return venue,sources,assessment


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sector",choices=["hospitality","warehouse"],default="hospitality")
    parser.add_argument("--mode",choices=["lexical","hybrid"],default="lexical")
    parser.add_argument("--k",type=int,default=2)
    parser.add_argument("--generate",action="store_true",help="Optionally call your configured AI chat API for fictional output")
    args=parser.parse_args()
    agent.load_settings()
    try:
        venue,sources,assessment=scenario(args.sector)
        with tempfile.TemporaryDirectory() as work:
            kb=rag.KnowledgeBase(Path(work)/"demo.sqlite3",rag.configured_embedder(args.mode))
            ns=rag.index_candidate(kb,args.sector,PROFILE)
            ordered,hits=rag.prioritized_sources(kb,args.sector,venue,sources,PROFILE,args.k)
            selected,profile,audit=rag.prepare_context(kb,args.sector,venue,ordered,assessment,PROFILE,ns,args.k,hits)
            result={"data":"FICTIONAL DEMO ONLY","sector":args.sector,"backend":kb.backend,
                    "retrieved_candidate_ids":audit["selected_candidate_ids"],
                    "retrieved_employer_ids":audit["selected_employer_ids"],
                    "selected_candidate_evidence":profile["evidence"],"selected_employer_facts":selected["facts"],
                    "retrieval_audit":audit}
            if args.generate:
                letter=personalize.write_letter(venue,selected,profile,sector=args.sector)
                result["fictional_generated_email"]=letter
                result["validated_references"]=rag.validate_citations(letter,audit)
            print(json.dumps(result,ensure_ascii=False,indent=2))
    except (OSError,ValueError,RuntimeError) as error:
        parser.exit(1,f"Demo failed: {error}\n")


if __name__=="__main__":
    main()
