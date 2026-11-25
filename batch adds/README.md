# Batch adds

Papers to add to the corpus later, **in one batch**, because each batch means a new retrieval index and a new evaluation run (the locked configuration C describes the current index only).

How a paper goes from here into the project: register it in `ressources/sources.json`, extract pages and structure, rebuild the index, extract and check claims, then review candidate links (step 4b). Downloaded PDFs can be dropped in this folder; they are not committed (see `.gitignore` here).

## Candidates

| # | Topic / why | Paper | Link | Licence | Status |
|---|---|---|---|---|---|
| 1 | **BMI and breast cancer by menopausal status.** Needed for link L12 (BMI and waist circumference → breast cancer): the current source (Yang 2022, S011) does not say whether the association differs before and after menopause. This meta-analysis studies exactly that difference. | Chen Y, et al. *Body mass index had different effects on premenopausal and postmenopausal breast cancer risks: a dose-response meta-analysis with 3,318,796 subjects from 31 cohort studies.* BMC Public Health, 2017. DOI 10.1186/s12889-017-4953-9 | https://bmcpublichealth.biomedcentral.com/track/pdf/10.1186/s12889-017-4953-9 | CC BY 4.0 (open access) | To download |
| 1b | Backup for #1, premenopausal side only: large pooled analysis of individual data. | Premenopausal Breast Cancer Collaborative Group. *Association of Body Mass Index and Age With Subsequent Breast Cancer Risk in Premenopausal Women.* JAMA Oncology, 2018. DOI 10.1001/jamaoncol.2018.1771 | https://pmc.ncbi.nlm.nih.gov/articles/PMC6248078 | Check on download | Optional |

Add new rows here as new subjects come up.
