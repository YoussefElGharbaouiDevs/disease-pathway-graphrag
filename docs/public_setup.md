# Public checkout and research prerequisites

## Offline tests

Use an isolated Python 3.13 or 3.14 environment with SQLite FTS5. Activate it, then run the following commands from the project root.

~~~bash
python -m pip install -r requirements.txt numpy==2.4.5
python scripts/test_public.py
~~~

The public suite copies the source and public inputs into a temporary directory, extracts the Jensen workbooks, compares their cells, extracts the 14 public PDFs, verifies the claims and runs the listed tests. It uses temporary fixtures, a simulated graph and a stub language model. No Neo4j credentials, restricted PDFs, online model calls or cached embedding weights are required. The HTTP smoke test binds to loopback on a temporary port.

## Prepare a public explorer

Use a fresh checkout for this profile. The preparation command refuses to replace existing generated inputs. It creates the CSVs, review sheet and public claims. It does not approve them.

~~~bash
python scripts/test_public.py --prepare-only
python -m pip install -r requirements-experiments.txt
~~~

The full explorer uses a pinned MiniLM snapshot for semantic chunking and the reference tokenizer. With network access, populate the Hugging Face cache once if the snapshot is missing.

~~~bash
python -c "from huggingface_hub import snapshot_download; snapshot_download('sentence-transformers/all-MiniLM-L6-v2', revision='c9745ed1d9f207416be6d2e6f8de32d1f16199bf')"
python src/retrieval/build_variant_index.py --method semantic_p90 --profile public
python src/retrieval/claim_mapping.py --index data/extracted/paper_index_semantic_p90_r2.sqlite
python src/graph/import_links.py --check
~~~

Check that the mapping reports no unmapped claims. A public index has 14 sources. The frozen local experiment has 16. Keep each profile in its own checkout. The lexical diagnostic mode still requires the pinned tokenizer and the prepared semantic index.

## Database and launch

Follow [Neo4j setup](neo4j_setup.md) to configure the project-local Neo4j 5.26 instance and credentials. The Windows helper needs Java 21. Graph import requires a matching, accurately attributed spot-check signoff for the generated review sheet and hashes. A clean public checkout does not contain that local signoff. Inspect the twenty examples before recording any signoff. Do not bypass the import gate. Without access to that review, the public test command above still exercises the explorer with a simulated graph.

For an authorized, reviewed local database, import in this order. PubMed import replaces the selected diseases’ literature links and verifies their article evidence. The bundled, versioned files are ready to use. If the graph contains old unversioned literature links, the app displays a labelled file fallback until reimport.

~~~bash
python src/graph/import_jensen.py
python src/graph/import_evidence.py
python src/graph/import_links.py
python src/pubmed/pubmed_links.py import
python app/explorer.py --profile public --no-llm
~~~

Open [the explorer](http://127.0.0.1:8765/). Select a disease, then choose Full research view. For optional generated explanations, configure a provider as described in [the explanation guide](step5_explanations.md) and omit the no-LLM flag. Automatic checks can reject changed numbers and negation but do not establish scientific validity. Always inspect the source and its population.

## Full research integration checks

Run `python -m unittest discover -s tests` on a provisioned research checkout. In addition to the public inputs, the suite expects the two licensed local papers, matching processing manifests and graph reports, a genuine signoff, the structure-240 and semantic-p90 revision-2 indexes, the matching claim map and the original locked configuration. The tests compare actual hashes. A public build cannot reproduce the frozen local index. Never overwrite historical hashes to make a new index pass. The public CI job intentionally runs only the portable tests.
