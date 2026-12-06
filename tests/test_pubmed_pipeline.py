"""PubMed pipeline: fetch parsing, reader output, code checks, merging, training export and scoring.

No network: PubMed and the model are replaced by fakes."""
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("src/pubmed", "src/generation"):
    sys.path.insert(0, str(ROOT / folder))
import pubmed_common as pc
import pubmed_fetch as ft
import pubmed_read as rd
import pubmed_check as ck
import pubmed_testset as ts
from llm_client import LLMClient, LLMUnavailable, LLMError

XML = b"""<?xml version="1.0"?>
<PubmedArticleSet>
 <PubmedArticle><MedlineCitation><PMID>111</PMID><Article>
  <Journal><Title>Thorax</Title><JournalIssue><PubDate><Year>2019</Year></PubDate></JournalIssue></Journal>
  <ArticleTitle>Smoking and <i>incident</i> COPD</ArticleTitle>
  <Abstract><AbstractText Label="METHODS">A cohort of 12,000 adults.</AbstractText>
  <AbstractText Label="RESULTS">Current smokers had a higher risk of COPD (HR 2.8). Occupational dust exposure was also associated with COPD.</AbstractText></Abstract>
  <PublicationTypeList><PublicationType>Journal Article</PublicationType><PublicationType>Observational Study</PublicationType></PublicationTypeList>
 </Article></MedlineCitation></PubmedArticle>
 <PubmedArticle><MedlineCitation><PMID>222</PMID><Article>
  <Journal><Title>Chest</Title><JournalIssue><PubDate><MedlineDate>2015 Jan-Feb</MedlineDate></PubDate></JournalIssue></Journal>
  <ArticleTitle>No abstract here</ArticleTitle>
 </Article></MedlineCitation></PubmedArticle>
</PubmedArticleSet>"""

ABSTRACT = {"pmid": "111", "title": "Smoking and incident COPD",
            "abstract": "METHODS: A cohort of 12,000 adults.\nRESULTS: Current smokers had a higher risk of COPD (HR 2.8). "
                        "Occupational dust exposure was also associated with COPD.",
            "publication_types": ["Journal Article", "Observational Study"]}


def rel(cause, relation="increases_risk", outcome="COPD", sentence="Current smokers had a higher risk of COPD (HR 2.8)", design="cohort"):
    return {"cause": cause, "relation": relation, "outcome": outcome, "study_design": design, "sentence": sentence}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class FetchTests(unittest.TestCase):
    def test_parse_articles_joins_sections_and_skips_empty_abstracts(self):
        records = ft.parse_articles(XML)
        self.assertEqual([r["pmid"] for r in records], ["111"])
        r = records[0]
        self.assertEqual(r["title"], "Smoking and incident COPD")
        self.assertTrue(r["abstract"].startswith("METHODS: A cohort"))
        self.assertIn("RESULTS: Current smokers", r["abstract"])
        self.assertEqual((r["year"], r["journal"]), (2019, "Thorax"))
        self.assertIn("Observational Study", r["publication_types"])

    def test_search_targets_causes_not_patients_who_have_the_disease(self):
        for code in ("J44", "E11", "I25", "I63", "C50", "I50"):
            search = pc.disease(code)["search"]
            heading = pc.disease(code)["mesh_heading"]
            self.assertIn(f'"{heading}/etiology"[MeSH]', search)
            self.assertIn("NOT (exacerbation*[ti]", search)
            self.assertNotIn("{heading}", search)
        self.assertIn("NOT (diabetic[ti]", pc.disease("E11")["search"])          # disease-specific additions
        self.assertNotIn("search_extra", json.dumps(pc.disease("J44")))         # COPD search unchanged since it was read

    def test_merge_keeps_one_record_per_pmid(self):
        merged = ft.merge([{"pmid": "1", "v": 1}, {"pmid": "2", "v": 1}], [{"pmid": "2", "v": 2}, {"pmid": "3", "v": 1}])
        self.assertEqual([(r["pmid"], r["v"]) for r in merged], [("1", 1), ("2", 2), ("3", 1)])

    def test_run_searches_fetches_only_missing_and_sends_key(self):
        urls = []

        def opener(request, timeout):
            urls.append(request.full_url)
            if "esearch" in request.full_url:
                return FakeResponse(json.dumps({"esearchresult": {"idlist": ["111", "222"], "count": "57"}}).encode())
            return FakeResponse(XML)

        client = ft.EUtils(api_key="k", email="a@b.c", opener=opener, sleep=lambda s: None)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "J44.jsonl"
            summary = ft.run("J44", 2, client=client, out=out)
            self.assertEqual((summary["matches_in_pubmed"], summary["downloaded"], summary["without_abstract"]), (57, 1, 1))
            self.assertEqual(pc.read_jsonl(out)[0]["code"], "J44")
            urls.clear()
            again = ft.run("J44", 2, pmid_list=["111"], client=client, out=out)
            self.assertEqual((again["already_had"], again["downloaded"]), (1, 0))
            self.assertEqual(urls, [])                       # nothing re-downloaded
        first = ft.EUtils(api_key="k", opener=opener, sleep=lambda s: None)
        urls.clear()
        first.search("x", 5)
        self.assertIn("api_key=k", urls[0])
        self.assertIn("tool=disease-pathway-graphrag", urls[0])


class FakeClient:
    def __init__(self, answers, model="fake/model"):
        self.answers, self.model, self.calls = list(answers), model, 0

    def describe(self):
        return {"model": self.model}

    def chat(self, messages, **kwargs):
        self.calls += 1
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return {"content": answer, "usage": {}}


class ReaderTests(unittest.TestCase):
    def test_parse_answer_accepts_fences_and_list_and_refuses_gaps(self):
        good = json.dumps({"relations": [rel("current smoking")]})
        self.assertEqual(rd.parse_answer("```json\n" + good + "\n```")[0]["cause"], "current smoking")
        self.assertEqual(rd.parse_answer(json.dumps([rel("x")]))[0]["relation"], "increases_risk")
        self.assertEqual(rd.parse_answer('{"relations": []}'), [])
        with self.assertRaises(ValueError):
            rd.parse_answer(json.dumps({"relations": [{"cause": "x", "relation": "increases_risk", "outcome": "COPD"}]}))
        with self.assertRaises(ValueError):
            rd.parse_answer('{"items": []}')

    def test_read_one_retries_then_records_error(self):
        entry = pc.disease("J44")
        version, system = rd.load_prompt()
        ok = rd.read_one(FakeClient(["not json", json.dumps({"relations": [rel("smoking")]})]), system, entry, ABSTRACT)
        self.assertEqual(len(ok["relations"]), 1)
        bad = rd.read_one(FakeClient(["nope"]), system, entry, ABSTRACT)
        self.assertIn("bad answer", bad["error"])
        auth = FakeClient([LLMError("denied", status=401)])
        self.assertIn("provider error", rd.read_one(auth, system, entry, ABSTRACT)["error"])
        self.assertEqual(auth.calls, 1)                      # no point retrying a refused key

    def test_prompt_has_version_and_user_message_names_target(self):
        version, system = rd.load_prompt()
        self.assertTrue(version.startswith("reader-v"))
        self.assertIn("EXACTLY", system)
        self.assertIn("Never extract effects or complications OF the target disease", system)
        message = rd.user_message(pc.disease("J44"), ABSTRACT)
        self.assertIn("Target disease: COPD", message)
        self.assertIn("PMID: 111", message)

    def test_run_resumes_and_retries_errors(self):
        abstracts = [dict(ABSTRACT, pmid=str(i)) for i in range(1, 6)]
        good = json.dumps({"relations": [rel("current smoking")]})
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.jsonl"
            logs = []
            first = rd.run("J44", FakeClient([good]), limit=3, concurrency=3, out=out, abstracts=abstracts, log=logs.append)
            self.assertEqual(first["read"], 3)
            rows = pc.read_jsonl(out)
            self.assertEqual({r["prompt_version"] for r in rows}, {rd.load_prompt()[0]})
            rd.run("J44", FakeClient(["broken"]), out=out, abstracts=abstracts, log=logs.append)
            rows = pc.read_jsonl(out)
            self.assertEqual(len(rows), 5)
            self.assertEqual(sum(1 for r in rows if r.get("error")), 2)
            second = rd.run("J44", FakeClient([good]), out=out, abstracts=abstracts, retry_errors=True, log=logs.append)
            self.assertEqual((second["read"], second["errors"]), (2, 0))
            self.assertEqual(len({r["pmid"] for r in pc.read_jsonl(out)}), 5)
            nothing = rd.run("J44", FakeClient([good]), out=out, abstracts=abstracts, log=logs.append)
            self.assertEqual(nothing["read"], 0)


class LocalProviderTests(unittest.TestCase):
    def test_local_provider_needs_a_url_but_no_key(self):
        client = LLMClient(provider="local", model="m", settings={}, base_url="http://127.0.0.1:8000/v1/")
        self.assertEqual(client.describe()["base_url"], "http://127.0.0.1:8000/v1")
        self.assertEqual(LLMClient(provider="local", model="m", settings={"LLM_BASE_URL": "http://x/v1"}).base_url, "http://x/v1")
        with self.assertRaises(LLMUnavailable):
            LLMClient(provider="local", model="m", settings={})
        with self.assertRaises(LLMUnavailable):
            LLMClient(provider="groq", settings={})          # cloud providers still need their key


class CheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapper, cls.entry = ck.Mapper.load(), pc.disease("J44")

    def decide(self, relation, abstract=ABSTRACT):
        return ck.decide(relation, abstract, self.entry, self.mapper)

    def test_each_check_gives_its_reason(self):
        self.assertEqual(self.decide(rel("current smoking")), ("kept", "EXP:tobacco_smoke"))
        self.assertEqual(self.decide(rel("smoking", relation="causes"))[0], "bad_relation")
        self.assertEqual(self.decide(rel("smoking", sentence="Smokers always develop COPD"))[0], "sentence_not_found")
        self.assertEqual(self.decide(rel("smoking", outcome="lung cancer"))[0], "off_target")
        self.assertEqual(self.decide(rel("vaping"))[0], "unmapped_cause")
        self.assertEqual(self.decide(rel("occupational dust"))[0], "cause_not_in_sentence")   # real sentence, wrong cause
        self.assertEqual(self.decide(rel("COPD", outcome="COPD"))[0], "self_loop")
        broad = dict(ABSTRACT, abstract=ABSTRACT["abstract"] + " Smoking raised the risk of chronic respiratory diseases.")
        self.assertEqual(self.decide(rel("smoking", sentence="Smoking raised the risk of chronic respiratory diseases"), broad)[0],
                         "sentence_off_target")       # the model wrote COPD as outcome, the evidence does not

    def test_sentence_check_tolerates_quotes_dashes_spaces_and_final_period(self):
        abstract = dict(ABSTRACT, abstract="Exposure to “biomass” smoke – mainly wood – was associated with COPD.")
        sentence = 'Exposure to "biomass" smoke - mainly wood -  was associated with COPD.'
        self.assertEqual(self.mapper.map("PhenoAgeAccel"), "BIO:biological_ageing")
        self.assertEqual(self.decide(rel("biomass smoke", "associated_with", sentence=sentence), abstract)[0], "kept")
        self.assertEqual(self.decide(rel("smoking", sentence="COPD"))[0], "sentence_not_found")   # too short to prove anything
        slanted = dict(ABSTRACT, abstract="PM2.5 particles \u2a7d2.5 \u00b5m were associated with COPD risk in older adults.")
        self.assertEqual(self.decide(rel("PM2.5", "associated_with", sentence="PM2.5 particles \u22642.5 \u03bcm were associated with COPD risk in older adults"), slanted)[0], "kept")

    def test_mapper_prefers_longest_alias_and_curated_names(self):
        self.assertEqual(self.mapper.map("household biomass smoke"), "EXP:biomass_fumes")
        self.assertEqual(self.mapper.map("secondhand smoke exposure"), "EXP:secondhand_smoke")
        self.assertEqual(self.mapper.map("type 1 diabetes"), "DX:E10")
        self.assertEqual(self.mapper.map("obesity"), "BODY:high_bmi")
        self.assertIsNone(self.mapper.map("vaping"))
        self.assertEqual(self.mapper.map("GSTM1 null"), "GEN:candidate_gene_variant")      # pattern, no alias
        self.assertEqual(self.mapper.map("c allele in sod2 val 9 ala"), "GEN:candidate_gene_variant")
        self.assertEqual(self.mapper.map("exposure to SHS"), "EXP:secondhand_smoke")
        tie = ck.Mapper([("A", "dust"), ("B", "dust")])
        self.assertIsNone(tie.map("dust"))                   # a real tie is never guessed

    def test_merge_counts_distinct_papers_and_exports_training(self):
        second = dict(ABSTRACT, pmid="112")
        meta = dict(ABSTRACT, pmid="113", publication_types=["Meta-Analysis"])
        rows = [
            {"pmid": "111", "relations": [rel("current smoking"), rel("smokers"), rel("vaping")]},   # same paper twice
            {"pmid": "112", "relations": [rel("cigarette smoking", design="other")]},
            {"pmid": "113", "relations": [rel("tobacco smoking", design="")]},
            {"pmid": "114", "error": "bad answer"},
        ]
        result, training = ck.check("J44", rows, [ABSTRACT, second, meta], self.mapper, self.entry)
        link = result["links"][0]
        self.assertEqual((link["cause_id"], link["papers"], link["pmids"]), ("EXP:tobacco_smoke", 3, ["111", "112", "113"]))
        self.assertEqual(link["designs"].get("meta_analysis"), 1)          # taken from the publication type
        self.assertEqual(link["confidence"], "medium")
        self.assertEqual(link["status"], "automatic")
        self.assertEqual(result["summary"]["decisions"], {"kept": 4, "unmapped_cause": 1})
        self.assertEqual(result["summary"]["read_error"], 1)
        self.assertEqual(result["unmapped"], [("vaping", 1)])
        self.assertEqual([len(t["relations"]) for t in training], [2, 1, 1])
        self.assertNotIn("abstract", training[0])                          # no publisher text in tracked files

    def test_abbreviations_defined_in_the_abstract_are_expanded(self):
        abstract = dict(ABSTRACT, abstract="Periodontal disease (PD) and prior pulmonary tuberculosis (PTB) were studied. "
                                           "PD is a significant and independent risk factor of COPD.")
        self.assertEqual(ck.abbreviations(abstract["abstract"]), {"PD": "Periodontal disease", "PTB": "prior pulmonary tuberculosis"})
        self.assertEqual(self.decide(rel("PD", sentence="PD is a significant and independent risk factor of COPD"), abstract),
                         ("kept", "BEH:oral_health"))
        self.assertEqual(self.mapper.map(ck.expand("prior PTB history", abstract)), "DX:A15")

    def test_disease_named_only_by_its_abbreviation_in_the_sentence(self):
        abstract = dict(ABSTRACT, abstract="We studied breast cancer risk (BCR). Alcohol intake raised BCR in premenopausal women.")
        entry = pc.disease("C50")
        self.assertEqual(ck.decide(rel("alcohol intake", sentence="Alcohol intake raised BCR in premenopausal women",
                                       outcome="breast cancer"), abstract, entry, self.mapper)[0], "kept")

    def test_confidence_rules(self):
        self.assertEqual(ck.confidence(5, {"cohort": 5}), "high")
        self.assertEqual(ck.confidence(6, {"cross_sectional": 6}), "medium")
        self.assertEqual(ck.confidence(2, {"cohort": 2}), "medium")
        self.assertEqual(ck.confidence(1, {"meta_analysis": 1}), "low")


class TestsetTests(unittest.TestCase):
    def test_pick_is_stratified_and_deterministic(self):
        abstracts = ([{"pmid": f"m{i}", "publication_types": ["Meta-Analysis"]} for i in range(3)]
                     + [{"pmid": f"o{i}", "publication_types": ["Observational Study"]} for i in range(30)])
        chosen = ts.pick(abstracts, 6)
        self.assertEqual(len(chosen), 6)
        self.assertEqual(sum(1 for a in chosen if a["pmid"].startswith("m")), 3)
        self.assertEqual([a["pmid"] for a in chosen], [a["pmid"] for a in ts.pick(abstracts, 6)])

    def test_score_strict_and_loose(self):
        mapper, entry = ck.Mapper.load(), pc.disease("J44")
        labels = {"1": [rel("current smoking"), rel("occupational dust", "associated_with")], "2": [rel("asthma", "associated_with")]}
        preds = {"1": [rel("cigarette smoking"), rel("dust", "increases_risk"), rel("age")]}
        result = ts.score(labels, preds, entry, mapper)
        self.assertEqual(result["strict"]["tp"], 1)          # smoking matches through the synonym list
        self.assertEqual(result["strict"]["predicted"], 3)
        self.assertEqual(result["strict"]["gold"], 3)
        self.assertEqual(result["loose_ignoring_relation_type"]["tp"], 2)   # dust counts once the type is ignored
        self.assertEqual(result["missing_predictions"], ["2"])
        self.assertEqual(result["per_relation"]["increases_risk"]["tp"], 1)


if __name__ == "__main__":
    unittest.main()
