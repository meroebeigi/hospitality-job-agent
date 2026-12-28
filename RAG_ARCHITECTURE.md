# Retrieval-augmented generation for the Danish job agents

Both the Hospitality and Warehouse/Vikar agents now implement the same **retrieval-augmented generation (RAG)** engine. They search Danish job platforms and public employer websites, verify advertised opportunities, then generate an individual application from **retrieved**, source-grounded employer facts and *confirmed* candidate evidence rather than sending an entire CV and web scrape to the writing model.

## Architecture

```mermaid
flowchart TD
    A["Denmark maps + job boards + official sites"] --> B["Public source snapshots / checked dates"]
    B --> C["Chunking: 240 words, 45-word overlap"]
    C --> D["SQLite: public chunks, source URL, offsets, content hash"]
    P["Private confirmed candidate profile"] --> I["Atomic CV / experience facts"]
    I --> K["Private candidate namespace in SQLite"]
    D --> R["BM25 + configurable semantic embeddings / cosine + RRF"]
    R --> V["Prioritize sources; review full current source set"]
    V --> F["Structured facts + exact source quotes; vacancy / instructions"]
    F --> E["Verified employer-fact namespace"]
    E --> T["Retrieve top-k employer facts for the actual role"]
    K --> Q["Retrieve top-k candidate evidence for employer + role"]
    T --> Q
    T --> G["Generate from retrieved context only"]
    Q --> G
    G --> J["Validate referenced evidence IDs"]
    J --> O["Optional independent AI grounding review"]
    O --> H["Human review: one PDF + Excel audit"]
```

**Important separation:** retrieval ranks relevant information, but the vacancy, branch, dates and application-instruction preflight still reads the full set of current fetched pages. A top-k similarity threshold must not silently hide a deadline, an application restriction or the actual location. Public source snippets alone never establish an opening.

## What makes this RAG, not just prompting?

| Layer | Implementation |
| --- | --- |
| Ingestion and provenance | Current public source snapshots, exact word-window chunk offsets, content hashes, URLs and check time; confirmed candidate facts only |
| Index | Private local SQLite document store and content-addressed embedding cache |
| Metadata filtering | SQL restricts documents to the exact sector, employer branch and evidence type, or a fingerprinted candidate profile, before ranking |
| Keyword retrieval | Okapi BM25 across the isolated corpus; reliable for exact Danish/English names and role terms |
| Semantic retrieval | Configurable OpenAI-compatible embeddings endpoint; cosine similarity over document/query vectors |
| Hybrid ranking | Reciprocal rank fusion combines positive lexical matches and semantic ranks |
| Context construction | Select top-k validated employer facts and confirmed applicant facts; only those facts go to the motivation-letter writer |
| Grounding | Citation IDs must belong to retrieved context; employer facts retain exact quotes and URL provenance; optional second AI review checks for unsupported claims |
| Observability | Excel "RAG audit" and "RAG review" identify retrieval backend, rank, BM25/cosine/fusion scores, sources, selected facts and references used |
| Privacy and freshness | Local private storage; current per-employer snapshots replace earlier ones, and candidate fingerprints separate applicant evidence; no automated application sending |

SQLite stores vectors as numeric JSON, and the engine performs exact cosine ranking in the filtered namespace. This is intentionally simple and inspectable for small per-employer corpora. A managed vector database or approximate nearest-neighbor index would be sensible for much larger collections, but is unnecessary for this project's current size.

## Run with full semantic RAG

Install the shared requirements and configure the chat, search and geocoding keys as described in [README.md](README.md). In the private `.env`, add an embeddings model supported by your provider.

```dotenv
AI_EMBEDDING_MODEL=text-embedding-3-small
# This example assumes OpenAI; other OpenAI-compatible embedding providers
# can use their own model and HTTPS URL.
AI_EMBEDDING_URL=https://api.openai.com/v1/embeddings
```

The embedding endpoint defaults to the configured chat provider's corresponding `/embeddings` route. If embedding and chat providers differ, configure `AI_EMBEDDING_API_KEY` separately. The agent never sends the chat provider's token to a different host. See [OpenAI's embeddings documentation](https://developers.openai.com/api/docs/guides/embeddings) for the example model. Embedding calls may be charged by the configured provider.

```bash
python hospitality.py run --address "Rådhuspladsen 1, Copenhagen, Denmark" --locality "Copenhagen" --radius-km 5 --profile private/hospitality-profile.json --resume private/CV.pdf --rag-mode hybrid --rag-top-k 5 --rag-judge
python warehouse.py run --address "Rådhuspladsen 1, Copenhagen, Denmark" --locality "Copenhagen" --radius-km 5 --profile private/warehouse-profile.json --resume private/CV.pdf --rag-mode hybrid --rag-top-k 5 --rag-judge
```

- `--rag-mode auto` (default): hybrid if an embeddings model is configured; otherwise local keyword RAG.
- `--rag-mode hybrid`: requires real embedding credentials and model; API errors are recorded rather than silently pretending semantic retrieval succeeded.
- `--rag-mode lexical`: BM25 only and no embeddings API calls. The motivation-letter model is still needed for a real job search.
- `--rag-top-k 5`: maximum retrieved items per evidence type. A zero-overlap lexical match is a weak fallback requiring review, not evidence of candidate suitability.
- `--rag-judge`: an additional independent AI grounding review, which can add API cost. Unsupported claims block PDF inclusion until reviewed. A passing model judgment is not a guarantee of factual correctness. A human must still review every letter.
- `--rag-db`: choose a private database path. Defaults to `rag.sqlite3` beside each agent's state file, so warehouse and hospitality data are separate. Use separate files per applicant. The database is local, **not encrypted**; it may contain private facts and embeddings, and historic candidate namespaces/vector-cache entries. Keep it private, and remove the database if you need to delete its stored retrieval history.

## Explain or demonstrate a retrieval result

### Key-free portfolio demonstration

Run the actual retrieval engine and see the evidence IDs, source quotes, and selected prompt context using fictional scenarios. This does not run a real job search or require private candidate information.

```bash
python rag_demo.py --sector hospitality --mode lexical --k 2
python rag_demo.py --sector warehouse --mode lexical --k 2
# With your configured semantic embedding model:
python rag_demo.py --sector warehouse --mode hybrid --k 2
# With chat credentials as well, add --generate for a fictional example email.
```

By default the demo shows retrieval results rather than fabricating a generated email. A configured generation provider is used only when `--generate` is requested.

### Inspect a real search

After a search, use an employer ID in the tracker. Inspect source chunks, verified facts or a specific candidate's evidence with the same retriever:

```bash
python hospitality.py rag-search --venue-id node-123 --kind sources --query "event service large parties" --k 3
python warehouse.py rag-search --venue-id way-456 --kind facts --query "online order fulfilment" --k 3
python warehouse.py rag-search --profile private/warehouse-profile.json --kind candidate --query "order accuracy inventory teamwork" --k 3
```

The output includes actual text, evidence IDs, metadata, rankings and scores. Public source citations appear in the private Excel audit and as review notes outside the email body in the consolidated PDF; the candidate's personal evidence is not added as artificial citations to emails. Nothing is placed in Gmail or sent.

## Retrieval evaluation

[Labelled fixture](examples/rag-evaluation.json) contains eight queries and fictional candidate, hospitality and warehouse corpora. The test set includes exact matches and two deliberately challenging cross-language/paraphrase queries. It is an **offline technical demonstration**, not actual vacancy or candidate-fit data.

```bash
python rag_eval.py --mode lexical --k 2 --output output/lexical-results.json
# After configuring real embeddings (may incur API cost):
python rag_eval.py --mode hybrid --k 2 --output output/hybrid-results.json
```

The first command requires no API credentials. The second runs the same queries with the real configured embedding provider. Compare:
- **Recall@k:** proportion of labelled relevant documents retrieved in the top k.
- **Precision@k:** fraction of the k retrieval slots that hold a labelled relevant document.
- **MRR@k:** mean reciprocal rank of the first relevant retrieved record.

The committed [measured lexical baseline](examples/rag-evaluation-baseline.json) reports Recall@2 **0.75**, Precision@2 **0.4375** and MRR@2 **0.75** on the eight fictional queries. The cross-language and paraphrase cases expose lexical retrieval's limitations. These are small fixture results and not production performance claims. **Real semantic-model scores are not committed because no live embedding credentials were available during development.** Unit tests exercise hybrid ranking with a clearly labelled test double, caching, source isolation, expiry/snapshot refresh, citation rejection and the optional judge.

Run `python -m unittest -v` for regression tests. The full pipeline's PDF and Excel outputs are tested with fictional fixtures for both agents, without sending mail or making paid API calls.

## Portfolio presentation

A concise demo narrative:
1. Show two independently runnable agents that use the same Denmark-focused discovery engine.
2. Show retrieved source chunks and candidate evidence, with rank and provenance.
3. Compare lexical and semantic retrieval on the same evaluation queries when a real embedding model is configured.
4. Open the PDF and Excel audit and show exactly which evidence supported the application. Highlight that the email remains a manual draft.
5. Explain the engineering tradeoff: retrieval limits generation context and helps personalization; complete vacancy/instruction checks are still necessary, and isolated evidence stores prevent unrelated employers or other applicants entering a prompt.
