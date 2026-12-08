# Regional, privacy and regulatory frameworks (stream fw-regional)

This stream adds 38 frameworks to `catalog/`. Ten are **mapped**: they have a mapping file and coverage of at least 80%. Twenty-eight are **digitised**: they have a requirement list but no mapping. Every framework has `verified: false`. Its `license_note` says the list was prepared from public sources and must be checked against the official text before anyone relies on it. Coverage shows how far the catalog is ready to collect evidence. It is not an audit opinion, and it does not mean an organisation meets the law.

## Control-ID range

New controls live in `catalog/controls/regional-*.yaml` and use only the numbers **50-89**:

| File | Prefix | IDs | Domain |
|---|---|---|---|
| `regional-privacy.yaml` | PRV | PRV-50 .. PRV-75 | Privacy |
| `regional-regulatory.yaml` | REG | REG-50 .. REG-61 | Regulatory reporting (regulator clocks) |
| `regional-ict.yaml` | ICT | ICT-50 .. ICT-70 | ICT risk and resilience |
| `regional-ai.yaml` | AIG | AIG-50 .. AIG-68 | AI governance |

That makes 77 new controls, and all their evidence specs are manual. Wherever a core control (`catalog/controls/core.yaml`) fits, it is reused. Examples: INC-01 incident response, LOG-01 logging, MON-01 monitoring, VEN-01 vendors, RSK-01 risk, POL-01 policy, HR-01 and HR-02, IAM-01 to IAM-04, CRY-01, BCK-01, CHG-01, VUL-01, NET-01 and GOV-01.

Each regulator-specific reporting obligation has its own control. These controls have a 365-day procedure spec plus a **90-day** log spec. The log spec takes submission records or a nil return.

| Obligation | Control | Clock |
|---|---|---|
| CERT-In cyber incident reporting | REG-50 | 6 hours from noticing |
| CERT-In log retention in India | REG-51 | rolling 180 days |
| NTP sync to NIC/NPL | REG-52 | continuous |
| DPDP breach intimation to the Board and Data Principals | PRV-68 | without delay, detailed report within 72 h |
| GDPR/UK breach notification to the authority | PRV-61 | 72 hours |
| DORA major ICT incident reporting | REG-56 | initial, intermediate and final reports |
| NIS2 significant incident | REG-57 | 24 h early warning, 72 h notification, 1-month final report |
| SEBI/RBI cyber incident reporting | REG-58 | regulator window (6 h) |
| CPPA cybersecurity audit / risk assessment submission | PRV-73 / PRV-74 | annual |

## Mapped frameworks

| ID | Jurisdiction | Category | Reqs | Coverage | Inclusion rule (summary) |
|---|---|---|---|---|---|
| gdpr-2016 | EU | privacy | 41 | 97.6% | Article level. Covers controller and processor obligations (Art. 5-39, 44-49, 89). Leaves out definitions, codes and certification, and supervisory-authority articles. Unmapped: Art. 89 |
| dpdp-2023 | IN | privacy | 54 | 98.1% | Act section and sub-section level plus DPDP Rules 2025 rule level. Covers obligations on Data Fiduciaries, Significant Data Fiduciaries and consent managers. Unmapped: R.4 (applies only to a registered consent manager) |
| ccpa-cpra | US-CA | privacy | 52 | 100% | Cal. Civ. Code 1798.100-.135 plus 11 CCR 7000 et seq business obligations. Includes the cybersecurity audit (7120-7124), risk assessment (7150-7157) and ADMT (7200-7222) rules |
| pipeda | CA | privacy | 33 | 100% | The 10 Schedule 1 principles, their "shall" sub-clauses, and the breach duties in s.10.1-10.3 |
| eu-ai-act-2024 | EU | ai | 48 | 100% | Art. 4, 5, 8-27, 43, 47-50, 53-55 and 72-73. Split to paragraph level where obligations differ by role |
| dora-2022 | EU | financial | 29 | 100% | Art. 5-45 obligations on financial entities. Leaves out RTS mandates and the CTPP oversight articles (Art. 31-44) |
| nis2-2022 | EU | security | 35 | 100% | Art. 20, 21 and 23 at point level, plus the 13 annex sections of Implementing Regulation 2024/2690 (`IR.1`-`IR.13`) |
| cert-in-directions-2022 | IN | security | 12 | 100% | Each obligation in the Directions of 28 April 2022 and the FAQs. IDs `CI-01`.. are local to this catalog |
| sebi-cscrf-2024 | IN | financial | 32 | 96.9% | Standards at Govern/Identify/Protect/Detect/Respond/Recover/Evolve category level, plus cross-cutting mandates. Unmapped: CSCRF-DATA (data localisation) |
| rbi-itgov-md-2023 | IN | financial | 32 | 100% | Chapter and section level obligations in Chapters II-VI. Titles are paraphrased and IDs are local |

## Digitised frameworks (no mapping)

| ID | Jurisdiction | Category | Reqs | Level |
|---|---|---|---|---|
| uk-gdpr-dpa2018 | UK | privacy | 34 | Articles + DPA 2018/PECR/fee |
| singapore-pdpa | SG | privacy | 20 | Sections |
| au-privacy-act-apps | AU | privacy | 17 | 13 APPs + APP 1.7 + NDB |
| au-essential-eight | AU | security | 24 | 8 strategies x ML1-ML3 |
| brazil-lgpd | BR | privacy | 22 | Articles |
| south-africa-popia | ZA | privacy | 24 | Sections / conditions |
| japan-appi | JP | privacy | 22 | Articles |
| korea-pipa | KR | privacy | 25 | Articles |
| uae-pdpl | AE | privacy | 19 | Articles |
| saudi-pdpl | SA | privacy | 20 | Articles (numbering to re-check) |
| china-pipl | CN | privacy | 27 | Articles |
| us-vcdpa | US-VA | privacy | 15 | Sections |
| us-cpa-colorado | US-CO | privacy | 16 | Sections + rule |
| us-ctdpa | US-CT | privacy | 13 | Sections |
| nydfs-part-500 | US-NY | financial | 18 | Sections |
| glba-safeguards-rule | US | financial | 18 | 314.4 elements |
| sox-itgc | US | financial | 22 | Common ITGC domains (paraphrased, local IDs) |
| iso22301-2019 | global | security | 30 | Clauses (paraphrased) |
| iso20000-1-2018 | global | security | 39 | Clauses (paraphrased) |
| uk-ncsc-caf | UK | security | 39 | Contributing outcomes (CAF v3.2) |
| bsi-c5-2020 | DE | security | 17 | Criteria areas (paraphrased) |
| spain-ens | ES | security | 45 | Annex II measures (mp.* at group level) |
| hipaa-privacy | US | sector | 26 | 164.502-530 standards |
| hipaa-breach | US | sector | 13 | 164.402-414 |
| ftc-health-breach-rule | US | sector | 9 | 16 CFR 318 |
| swift-cscf | global | financial | 33 | Control IDs, paraphrased titles |
| rbi-cyber-security-framework-2016-banks | IN | financial | 33 | Circular body + Annex 1 areas |
| irdai-cyber-guidelines-2023 | IN | financial | 23 | Sections (local IDs) |

## Conventions

- Laws and regulations that are public (EU, UK, US, IN and others) use their article or section numbers with short official-style titles. Licensed documents (ISO, SWIFT, BSI C5, SOX ITGC practice) use paraphrased titles and say so in `license_note`.
- Every requirement ID is double-quoted in the YAML, so numeric-looking IDs never load as floats.
- The tests live in `tests/test_catalog_frameworks_regional.py`. They check minimum requirement counts, coverage of at least 80% for mapped frameworks, at least 25 digitised frameworks, the 50-89 ID range, that every regional control is mapped, fresh manual evidence for the regulator-clock controls, and that no file uses assurance wording forbidden by CONTRACTS rule 2.
