# Step 4a — Schema and review workflow for contributing factors and mechanisms

Design proposal, 24 November 2026. **Nothing here is implemented**: no graph migration, import or claim extraction has been done. Open questions for the supervisor are at the end.

## 1. Why this is needed

The graph today can only say "diagnosis X was recorded before diagnosis Y in the Danish registry". It has 681 diagnoses and 4,014 Jensen pairs, but only 2 pairs carry a paper explanation, and the 27 reviewed statements hang off diagnoses as loose context. The project's question, *what could have contributed to this disease*, also involves exposures (smoking), biomarkers (estradiol), body composition (obesity) and biological mechanisms (insulin resistance). None of these can be nodes today. Step 4 adds them so that reviewed paper findings become explicit, typed, cited links, and so that the step 5 language model knows *what kind* of link it is explaining.

## 2. Current schema (unchanged by this proposal)

| Element | Meaning |
|---|---|
| `(:Diagnosis {code})` | ICD-10 three-character diagnosis from Jensen |
| `-[:TEMPORALLY_ASSOCIATED_WITH]->` | Jensen pair: earlier → later recorded diagnosis, with patient count and relative risk |
| `(:Trajectory)` | Jensen four-diagnosis trajectory |
| `(:Study)`, `(:Passage)` | Registered paper and its page text |
| `(:EvidenceClaim)` | One of the 27 assistant-checked statements, typed `contributing_factor`, `proposed_mechanism`, `association_context`, `conflicting_evidence`, `intervention_result` or `study_limitation` |
| `(:EvidenceConcept)` | Topic tag mentioned by a claim (search aid, not an entity) |

## 3. Design principles

1. **Only some link types may ever be read as causal.** S018 builds a knowledge graph in which "a subset of relations … are interpreted as causal" and every other relation type keeps its non-causal meaning (S018, PDF p. 7). Here, that subset is a single type, `CAUSAL_FINDING`, which is reserved and starts empty (§5).
2. **Temporal order is a hypothesis, not an explanation.** S018 orients comorbidity pairs by which diagnosis came first in most patients, and then treats each pair only as a hypothesis to test for confounding (S018, PDF p. 8). Jensen arrows get the same treatment here: they stay `TEMPORALLY_ASSOCIATED_WITH` and are never upgraded by this design.
3. **Alternative explanations travel with the link.** S018 removes hypotheses already explained by other knowledge in the graph and adjusts for confounders found through graph paths (S018, PDF pp. 8–9). Here, every link carries its limitations and shared-cause notes (for example smoking behind atherosclerosis → COPD), and the interface shows them.
4. **Machine-proposed content is reviewed before use.** S018's language-model drug mapping reached a precision of only 0.70 when an expert checked a sample (S018, PDF p. 5). Anything proposed by a language model or the retriever here enters as a candidate and needs human acceptance (§7).
5. **One study, one evidence record.** Findings from different studies are never merged into one record. A path that joins links supported by different studies is labelled as composed.
6. **Backward only.** Every displayed path ends at the selected diagnosis (§8).

## 4. Node types

All new nodes carry `project_id`, a stable `id`, a display `name`, `aliases` and `review_status`.

| Label | Examples | Identifier |
|---|---|---|
| `Diagnosis` (existing) | J44 COPD | `S006:ICD10:<code>` (unchanged) |
| `Exposure` | tobacco smoke, air pollution, occupational dust | `EXP:<slug>` |
| `Behaviour` | alcohol use, physical inactivity | `BEH:<slug>` |
| `BodyMeasure` | BMI, waist circumference, obesity | `BODY:<slug>` |
| `Biomarker` | circulating estradiol, IGF-1, IL-6 | `BIO:<slug>` |
| `Mechanism` | insulin resistance, systemic inflammation, aromatization in adipose tissue | `MECH:<slug>` |
| `Intervention` | blood-pressure lowering, canakinumab | `INT:<slug>` (an ATC code may be added later) |

- **Obesity** is both a diagnosis code (E66) and a body measure. When a paper treats it as a measured exposure (BMI categories), the link uses `BODY:obesity`. A `SAME_CONCEPT_AS` edge joins it to the E66 diagnosis so a search finds both. The two are not merged.
- **External vocabularies** are optional at this stage. A node may carry `xrefs` (MeSH, UMLS, ATC) once someone has checked the mapping. Unchecked mappings are not stored.
- `EvidenceConcept` stays as a search tag. A reviewed entity node may point to the tags it replaces with `REPLACES_TOPIC`; the tags themselves are not deleted.

## 5. Link types

A link is stored as a node, `(:Link)`, so that several evidence records and a review history can attach to it: `(:Link)-[:FROM]->(source)` and `(:Link)-[:TO]->(target)`. Jensen pairs keep their existing edge.

| `relation` | Meaning | Endpoints | The interface may say | The interface must never say |
|---|---|---|---|---|
| `TEMPORALLY_ASSOCIATED_WITH` (existing edge) | Recorded earlier in a registry, more often than expected | Diagnosis → Diagnosis | "X was recorded before Y in N Danish patients (RR r)" | "X causes / led to Y" |
| `ASSOCIATED_WITH` | Statistical association reported by a study; direction only if the study establishes order | any → Diagnosis | "In [population], X was associated with higher risk of Y" | anything causal; a personal risk |
| `PROPOSED_MECHANISM` | Authors propose how X could contribute to Y (often in the discussion, citing other work) | Mechanism/Biomarker/BodyMeasure → Diagnosis, or X → Mechanism | "The authors propose that X may contribute through M" | "X works through M" as established fact |
| `SHARED_CAUSE` | A factor the authors name as a possible common cause of two linked conditions | Exposure/Behaviour → (a Jensen pair or Link) | "Both may share a common cause such as smoking" | that the shared cause explains this person's illness |
| `INTERVENTION_EFFECT` | Randomized or trial evidence that changing X changed the risk of Y | Intervention → Diagnosis | "In trials, lowering X reduced Y by …" | a treatment recommendation |
| `CAUSAL_FINDING` | Reserved: a causal effect estimated with a design able to support it (randomization, Mendelian randomization, formal confounder adjustment) and accepted by the supervisor | any → Diagnosis | "Studies designed to test causality found …" plus the design | "proven cause"; anything personal |

Conflicting results are not a link type. They are evidence records with role `contradicts` on the same link (§6), so a disputed link stays visible together with its counter-evidence. The current claim C019 (dyspepsia and gallstones) becomes one such record.

## 6. Evidence record

`(:EvidenceRecord)-[:SUPPORTS|QUALIFIES|CONTRADICTS]->(:Link)`, and `-[:FROM_SOURCE]->(:Study)`. One record per study and finding.

| Field | Content |
|---|---|
| `source_id`, `pdf_page`, `element_ids`, `plain_start`/`plain_end`, `quote` | Exact source location, pinned as in the evaluation anchors |
| `statement` | Reviewed paraphrase, in the cautious wording of §5 |
| `population` | Who was studied (country, cohort, age, sex, setting) |
| `design` | registry, cohort, case–control, trial, meta-analysis, Mendelian randomization, animal/ex vivo, review |
| `effect` | Measure, value, confidence interval and comparison, when reported; null otherwise |
| `limitations` | List, including confounders the authors name |
| `role` | supports, qualifies or contradicts |
| `proposed_by`, `review` | Provenance and review history (§7) |

The existing 27 claims are kept. Each one is mapped to an evidence record (§9) rather than rewritten.

## 7. Review workflow

```
candidate ──► under_review ──► accepted
                   │      └──► rejected (reason kept)
                   └──────────► needs_revision ──► under_review
accepted ──► superseded (when a corrected record replaces it)
```

- **Who proposes:** a person, the retriever (a candidate passage) or a language model (an extracted relation). `proposed_by` records which, with the model and prompt version for models.
- **Who accepts:** a named human reviewer. The assistant may check quotes and offsets, but its check is recorded as `assistant_checked`, which is not acceptance.
- **Checklist before acceptance:**
  1. The quote resolves exactly to the source.
  2. The relation type matches what the study actually did. A discussion-section proposal is never an association, and an association is never a causal finding.
  3. Population and design are filled in.
  4. Limitations and named confounders are attached.
  5. Contradicting records found in the corpus are linked.
  6. The wording follows §5.
- **Promotion rule:** a link is shown in the explorer only when it has at least one accepted supporting record and its relation type is justified by that record's design. Candidates appear only in a review view, never in answers.
- Every decision stores reviewer, date and reason. Rejections are kept, so the same candidate is not proposed again silently.

## 8. Backward-only guarantee

- Explorer queries are anchored on the selected diagnosis as the **last** node: `(x)<-[:FROM]-(l:Link {status:'accepted'})-[:TO]->(final)`, and Jensen edges as today. No query starts from FINAL and follows links away from it.
- `ASSOCIATED_WITH` links with no established direction are shown in a side panel ("also associated with"), not as steps of a path.
- A path that uses links supported by different studies is labelled **composed**. It is never presented as one observed sequence.
- A test asserts that every returned path ends at FINAL, and that no link from a study that only measured outcomes *after* the condition is shown (the fatty-liver case P07).

## 9. Migration outline (for when the design is approved)

1. **Additive only.** New labels, constraints and indexes. Existing Diagnosis, Jensen, Study, Passage and EvidenceClaim data stay untouched, so evaluation v1.2 and the explorer keep working.
2. **Map the 27 claims to candidate links:**
   - `contributing_factor` → `ASSOCIATED_WITH` or `SHARED_CAUSE`, decided per claim.
   - `proposed_mechanism` → `PROPOSED_MECHANISM`.
   - `conflicting_evidence` → a `contradicts` record.
   - `intervention_result` → `INTERVENTION_EFFECT`.
   - `association_context` → `ASSOCIATED_WITH`.
   - `study_limitation` stays a limitation, attached to records.
   - Each mapped link starts as a `candidate` for human review, even though its quote is already checked.
3. **Pilot one area before any bulk extraction:** COPD (S006, S012) and obesity → cardiometabolic disease (S015, S011). Measure how many candidates a reviewer can handle per hour, and how many are rejected.
4. **Import script with checks:** exact quote resolution, review status, endpoint existence, backward-only query test, and a read-back like the current imports.
5. **Explorer and step 5 read accepted links only,** with the wording of §5.

## 10. Open questions for the supervisor

1. **Who reviews?** Can the supervisor, or a clinician they suggest, accept links? Without a human reviewer, nothing can be shown as accepted.
2. Should `CAUSAL_FINDING` be used at all in this project, or should causal language stay out of the interface entirely?
3. Are the node types in §4 sufficient, or are others needed (genetic factors, medications as exposures, social determinants)?
4. Should external vocabularies (MeSH, UMLS) be required for new nodes, or can they wait?
5. Which pilot area is most useful for the defense?
6. Is a language model allowed to propose candidates from the papers, given that every candidate goes through review?

## 11. Step 4b pilot (25 November 2026)

The supervisor was not available, so the pilot was reviewed by the project author (option recorded in the supervisor review sheet): the assistant proposed a decision and reason for each of the 15 candidates, and the author confirmed every one. Links carry `review_status: author_reviewed` and `clinical_review_status: not_reviewed`.

- Decisions: `ressources/evidence/reviewed_links.json`. Import: `src/graph/import_links.py` (`--check` validates without a database). Report: `data/reviewed/reviewed_links_import_report.json`.
- Result: 15 accepted links (L03 split into three), 1 rejected and kept with its reason (L04), 1 conflicting record attached to L05 (from C007, with smoking and injection-drug use as named confounders), 22 new nodes.
- Schema additions forced by the review: `Condition` (hepatitis C, narrower than B18, which also covers hepatitis B), `CompositeOutcome` (cardiometabolic multimorbidity with members E11, I25, I63), links with several sources or targets, and `VIA` edges to mechanisms.
- Backward-only, enforced twice: claim selection never uses a claim that starts from the selected diagnosis (this removed K76's explanatory claims), and a shared cause of a registry pair points only at the pair's later diagnosis (L01 is shown for J44, not I70). The import refuses a file that breaks either rule, and checks the Neo4j query against the same rule in Python for every target.
- `CAUSAL_FINDING` stays reserved and empty.
