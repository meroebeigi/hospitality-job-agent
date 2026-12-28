"""Private, source-scoped RAG for both job agents.

SQLite stores documents and cached vectors. Retrieval is exact BM25 and, when a
configured embedding API is available, cosine similarity with reciprocal rank
fusion. This is deliberately a small-corpus, inspectable implementation.
"""
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlsplit

from discovery import request_json

STOP = set("a an and the of to for in on with is are be at from or this that it my your our den det de en et og i på af til med for er som der at jeg du".split())


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def tokens(text):
    return [t for t in re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE) if t not in STOP]


def chunk_text(text, size=240, overlap=45):
    """Exact word-window substrings, with offsets for citation checks."""
    if not 0 <= overlap < size:
        raise ValueError("Invalid chunk size/overlap.")
    words = list(re.finditer(r"\S+", text))
    for pos in range(0,len(words),size-overlap):
        window = words[pos:pos+size]
        if not window:
            break
        start,end = window[0].start(),window[-1].end()
        yield start,end,text[start:end]
        if pos+size>=len(words):
            break


def bm25(query, documents):
    """Okapi BM25 across the isolated namespace; larger scores rank higher."""
    docs = [tokens(d) for d in documents]
    if not docs:
        return []
    avg = sum(map(len,docs))/len(docs) or 1
    df = Counter(term for doc in docs for term in set(doc))
    q = set(tokens(query))
    scores = []
    for doc in docs:
        counts = Counter(doc)
        result = 0.0
        for term in q:
            f = counts[term]
            if f:
                idf = math.log(1+(len(docs)-df[term]+0.5)/(df[term]+0.5))
                result += idf*f*2.5/(f+1.5*(0.25+0.75*len(doc)/avg))
        scores.append(result)
    return scores


def cosine(left,right):
    if len(left)!=len(right) or not left:
        raise ValueError("Embedding dimensions do not match.")
    a = math.sqrt(sum(x*x for x in left)); b = math.sqrt(sum(x*x for x in right))
    return sum(x*y for x,y in zip(left,right))/(a*b) if a and b else 0.0


def valid_vector(value):
    return isinstance(value,list) and bool(value) and all(type(x) in (float,int) and math.isfinite(x) for x in value)


class APIEmbedder:
    def __init__(self, endpoint, model, key):
        self.endpoint,self.model,self.key=endpoint,model,key
        self.identity=digest(f"{endpoint}|{model}")

    def embed(self,texts):
        if not texts:
            return []
        answer=request_json(self.endpoint,service="RAG embeddings",
                            headers={"Authorization":f"Bearer {self.key}","Content-Type":"application/json"},
                            data=json.dumps({"model":self.model,"input":texts}).encode(),timeout=90)
        try:
            rows=sorted(answer["data"],key=lambda item:item["index"])
            if [r["index"] for r in rows] != list(range(len(texts))):
                raise ValueError("incomplete embedding response")
            result=[r["embedding"] for r in rows]
            if not all(valid_vector(v) for v in result) or len({len(v) for v in result})!=1:
                raise ValueError("invalid or inconsistent vectors")
            return result
        except (KeyError,TypeError,ValueError) as error:
            raise RuntimeError("Embedding provider returned invalid vectors.") from error


def configured_embedder(mode="auto"):
    if mode=="lexical":
        return None
    model=os.environ.get("AI_EMBEDDING_MODEL", "").strip()
    if not model:
        if mode=="hybrid":
            raise ValueError("Set AI_EMBEDDING_MODEL for hybrid RAG, or use --rag-mode lexical.")
        return None
    chat=os.environ.get("AI_CHAT_URL") or "https://api.openai.com/v1/chat/completions"
    endpoint=os.environ.get("AI_EMBEDDING_URL") or (
        chat.removesuffix("/chat/completions")+"/embeddings" if chat.endswith("/chat/completions") else "")
    target=urlsplit(endpoint)
    origin=urlsplit(chat)
    if target.scheme!="https" or not target.hostname or target.username or target.password:
        raise ValueError("Configure a valid HTTPS AI_EMBEDDING_URL.")
    key=os.environ.get("AI_EMBEDDING_API_KEY")
    if not key:
        if (target.scheme,target.netloc)!=(origin.scheme,origin.netloc):
            raise ValueError("Use a separate AI_EMBEDDING_API_KEY for a different embedding provider.")
        key=os.environ.get("AI_API_KEY")
    if not key:
        raise ValueError("Configure an embedding API key.")
    return APIEmbedder(endpoint,model,key)


class KnowledgeBase:
    def __init__(self,path,embedder=None):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.embedder=embedder
        self.backend="hybrid" if embedder else "bm25"
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS documents (
                    namespace TEXT NOT NULL, id TEXT NOT NULL, text TEXT NOT NULL,
                    metadata TEXT NOT NULL, digest TEXT NOT NULL,
                    PRIMARY KEY(namespace,id)
                );
                CREATE TABLE IF NOT EXISTS vector_cache (
                    model TEXT NOT NULL,digest TEXT NOT NULL,vector TEXT NOT NULL,
                    PRIMARY KEY(model,digest)
                );
            """)

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=20)
        try:
            with db:
                yield db
        finally:
            db.close()

    def replace(self,namespace,documents):
        """One current snapshot per exact namespace, including an empty refresh."""
        docs=list(documents)
        if len({d["id"] for d in docs})!=len(docs):
            raise ValueError("Duplicate knowledge-base document ID.")
        rows=[(namespace,d["id"],d["text"],json.dumps(d.get("metadata",{}),ensure_ascii=False),digest(d["text"]))
              for d in docs if isinstance(d.get("text"),str) and d["text"].strip()]
        with self.connect() as db:
            db.execute("DELETE FROM documents WHERE namespace=?",(namespace,))
            db.executemany("INSERT INTO documents VALUES (?,?,?,?,?)",rows)

    def docs(self,namespace):
        with self.connect() as db:
            rows=db.execute("SELECT id,text,metadata,digest FROM documents WHERE namespace=? ORDER BY id",(namespace,)).fetchall()
        return [{"id":i,"text":t,"metadata":json.loads(m),"digest":d} for i,t,m,d in rows]

    def _vectors(self,texts):
        if self.embedder is None:
            raise ValueError("Semantic backend not configured.")
        keys=[digest(t) for t in texts]
        identity=self.embedder.identity
        cached={}
        with self.connect() as db:
            for d in set(keys):
                row=db.execute("SELECT vector FROM vector_cache WHERE model=? AND digest=?",(identity,d)).fetchone()
                if row:
                    cached[d]=json.loads(row[0])
        missing={d:t for d,t in zip(keys,texts) if d not in cached}
        items=list(missing.items())
        for begin in range(0,len(items),64):
            batch=items[begin:begin+64]
            vectors=self.embedder.embed([t for _,t in batch])
            if len(vectors)!=len(batch) or not all(valid_vector(v) for v in vectors):
                raise RuntimeError("Invalid embeddings; no silent semantic fallback.")
            for (d,_),v in zip(batch,vectors):
                cached[d]=v
            with self.connect() as db:
                db.executemany("INSERT OR REPLACE INTO vector_cache VALUES (?,?,?)",
                               [(identity,d,json.dumps(v)) for (d,_),v in zip(batch,vectors)])
        output=[cached[d] for d in keys]
        if output and (not all(valid_vector(v) for v in output) or len({len(v) for v in output})!=1):
            raise RuntimeError("Embedding dimensions changed. Use a fresh RAG database/model.")
        return output

    def retrieve(self,namespace,query,k=5):
        if not 1<=k<=50 or not query.strip():
            raise ValueError("Provide a non-empty retrieval query and 1–50 results.")
        docs=self.docs(namespace)  # metadata filter BEFORE any ranking
        if not docs:
            return []
        lexical=bm25(query,[d["text"] for d in docs])
        lex_order=sorted(range(len(docs)),key=lambda i:(-lexical[i],docs[i]["id"]))
        semantic=None
        if self.embedder:
            vecs=self._vectors([query]+[d["text"] for d in docs])
            semantic=[cosine(vecs[0],v) for v in vecs[1:]]
            sem_order=sorted(range(len(docs)),key=lambda i:(-semantic[i],docs[i]["id"]))
            # Reciprocal rank fusion. Ignore zero-overlap lexical rows instead of
            # treating their arbitrary ordering as evidence of relevance.
            scores=[0.0 for _ in docs]
            for rank,i in enumerate(lex_order,1):
                if lexical[i]>0:
                    scores[i]+=1/(60+rank)
            for rank,i in enumerate(sem_order,1):
                scores[i]+=1/(60+rank)
            order=sorted(range(len(docs)),key=lambda i:(-scores[i],docs[i]["id"]))
        else:
            scores=lexical
            order=lex_order
        return [{**docs[i],"rank":rank,"bm25":round(lexical[i],6),
                 "cosine":round(semantic[i],6) if semantic is not None else None,
                 "score":round(scores[i],7),"backend":self.backend}
                for rank,i in enumerate(order[:k],1)]


def candidate_namespace(sector,profile):
    # Fingerprint includes the reviewed facts and identity; no candidate names in keys.
    identity=json.dumps({"name":profile["name"],"evidence":sorted(profile["evidence"],key=lambda f:f["id"])},sort_keys=True,ensure_ascii=False)
    return f"{sector}:candidate:{digest(identity)}"


def employer_namespace(sector,venue_id,kind):
    if kind not in {"sources","facts"}:
        raise ValueError("Unknown evidence type.")
    return f"{sector}:employer:{venue_id}:{kind}"


def index_candidate(kb,sector,profile):
    namespace=candidate_namespace(sector,profile)
    facts=[{"id":f["id"],"text":f["fact"],"metadata":{"kind":"candidate","evidence_id":f["id"],"source":f["source"]}}
           for f in profile["evidence"] if f.get("confirmed") is True]
    kb.replace(namespace,facts)
    return namespace


def index_public(kb,sector,venue,sources):
    namespace=employer_namespace(sector,venue["id"],"sources")
    docs=[]
    for source in sources:
        for start,end,text in chunk_text(source["text"]):
            docs.append({"id":f'{source["id"]}:{start}:{digest(text)[:10]}',"text":text,
                         "metadata":{"kind":"public_chunk","source_id":source["id"],"url":source["url"],
                                     "checked_at":source.get("checked_at"),"start":start,"end":end}})
    kb.replace(namespace,docs)
    return namespace


def index_employer_facts(kb,sector,venue,assessment,sources):
    namespace=employer_namespace(sector,venue["id"],"facts")
    by_id={s["id"]:s for s in sources}
    docs=[]
    for fact in assessment.get("facts",[]):
        source=by_id.get(fact.get("source_id"))
        if source and fact.get("quote") and fact["quote"] in source["text"]:
            docs.append({"id":fact["id"],"text":f'{fact["fact"]}\n{fact["quote"]}',
                         "metadata":{"kind":"employer_fact","source_id":source["id"],"url":source["url"],
                                     "checked_at":source.get("checked_at"),"quote":fact["quote"]}})
    kb.replace(namespace,docs)
    return namespace


def prioritized_sources(kb,sector,venue,sources,profile,k):
    namespace=index_public(kb,sector,venue,sources)
    query=" ".join([venue["name"],str(venue.get("category") or ""),*profile.get("preferred_roles",[]),
                    "current job vacancy ledige stillinger hiring apply contact service warehouse role requirements"])
    hits=kb.retrieve(namespace,query,k)
    rank={source_id:rank for rank,source_id in reversed(list(enumerate([h["metadata"]["source_id"] for h in hits])))}
    # Rank the most relevant chunks first while still giving the full current source
    # set to vacancy, deadline, branch and application-restriction verification.
    ordered=sorted(sources,key=lambda s:rank.get(s["id"],len(hits)))
    return ordered,hits


def prepare_context(kb,sector,venue,sources,assessment,profile,candidate_ns,k=5,public_hits=None):
    fact_ns=index_employer_facts(kb,sector,venue,assessment,sources)
    requirements=" ".join(str(f.get("fact","")) for f in assessment.get("requirements",[]))
    base_query=" ".join([str(assessment.get("role") or ""),str(assessment.get("concept") or ""),
                         str(venue.get("category") or ""),requirements,*profile.get("preferred_roles",[])])
    if not base_query.strip():
        base_query="hospitality warehouse employment"
    employer_hits=kb.retrieve(fact_ns,base_query,k)
    fact_by_id={f["id"]:f for f in assessment.get("facts",[])}
    facts=[fact_by_id[h["id"]] for h in employer_hits if h["id"] in fact_by_id]
    candidate_query=base_query+" "+" ".join(f["fact"] for f in facts)
    candidate_hits=kb.retrieve(candidate_ns,candidate_query,k)
    # Lexical-only retrieval may find no overlap for cross-language or transferable
    # experience. Use a documented secondary query and report weak relevance.
    if kb.backend=="bm25" and candidate_hits and not any(h["bm25"]>0 for h in candidate_hits):
        fallback=candidate_query+" teamwork reliability organization service accuracy communication teamwork event retail stock"
        candidate_hits=kb.retrieve(candidate_ns,fallback,k)
    candidate_by_id={f["id"]:f for f in profile["evidence"] if f.get("confirmed") is True}
    evidence=[candidate_by_id[h["id"]] for h in candidate_hits if h["id"] in candidate_by_id]
    if not evidence:
        raise ValueError("No matching confirmed candidate evidence.")
    if assessment.get("facts") and not facts:
        raise ValueError("No verified employer facts were retrievable.")
    audit={"backend":kb.backend,"embedding_model":kb.embedder.model if kb.embedder else None,
           "public_chunks":public_hits or [],"employer_hits":employer_hits,"candidate_hits":candidate_hits,
           "selected_employer_ids":[f["id"] for f in facts],"selected_candidate_ids":[f["id"] for f in evidence],
           "candidate_retrieval_note":("No lexical overlap; human review required" if kb.backend=="bm25"
                                       and not any(h["bm25"]>0 for h in candidate_hits) else
                                       "Retrieval ranks are not proof of fit")}
    return assessment | {"facts":facts},profile | {"evidence":evidence},audit


def validate_citations(letter,audit):
    """Validate references against retrieved context, not semantic entailment."""
    candidate=letter.get("candidate_evidence_ids")
    employer=letter.get("employer_fact_ids")
    if (not isinstance(candidate,list) or not candidate or not isinstance(employer,list)
            or not all(isinstance(x,str) for x in candidate+employer)
            or not set(candidate)<=set(audit["selected_candidate_ids"])
            or not set(employer)<=set(audit["selected_employer_ids"])
            or (audit["selected_employer_ids"] and not employer)):
        raise ValueError("Draft cited evidence outside retrieved context.")
    refs=[]
    for group,ids in (("candidate_hits",candidate),("employer_hits",employer)):
        for hit in audit[group]:
            if hit["id"] in ids:
                refs.append({"type":group,"id":hit["id"],"metadata":hit["metadata"]})
    return refs
