# Security and international frameworks (fw-security stream)

Catalog data only. Coverage means "share of requirements mapped to at least one control" (`trust catalog coverage <fw>`).
It measures how complete the mapping is. It is not a readiness score and not an audit opinion.

Every framework below has `verified: false`. Requirement lists were prepared from public sources and must be checked
against the official text before a client relies on them. Licensed standards (ISO/IEC, PCI DSS, CSA CCM, CIS, VDA ISA)
use IDs with short titles paraphrased in our own words. NIST and US CFR sources are public domain and use abbreviated
official titles.

| Framework id | Name | Requirements | Coverage % | Source | Verified |
|---|---|---:|---:|---|---|
| soc2-2017 | SOC 2 Trust Services Criteria (base file plus `soc2-2017--security.yaml` fragment) | 61 | 100.0 | AICPA TSC 2017 (2022 points of focus) | false |
| iso27001-2022 | ISO/IEC 27001:2022 (base file plus `iso27001-2022--security.yaml` fragment) | 118 | 100.0 | iso.org/standard/27001 | false |
| iso27701-2019 | ISO/IEC 27701:2019 PIMS: clause 5, main clause 6 items, Annex A and Annex B | 85 | 100.0 | iso.org/standard/71670 | false |
| iso27017-2015 | ISO/IEC 27017:2015: CLD controls plus 27002:2013 controls with cloud guidance | 44 | 100.0 | iso.org/standard/43757 | false |
| iso27018-2019 | ISO/IEC 27018:2019, Annex A | 25 | 100.0 | iso.org/standard/76559 | false |
| iso42001-2023 | ISO/IEC 42001:2023: clauses 4-10 plus Annex A | 65 | 100.0 | iso.org/standard/81230 | false |
| iso9001-2015 | ISO 9001:2015: clauses 4-10 at subclause level | 54 | 100.0 | iso.org/standard/62085 | false |
| nist-csf-2.0 | NIST CSF 2.0: all subcategories | 106 | 100.0 | NIST CSWP 29 | false |
| nist-800-53-r5-moderate | NIST SP 800-53 Rev. 5 moderate baseline: base controls only, no enhancements | 177 | 100.0 | NIST SP 800-53B | false |
| fedramp-moderate-r5 | FedRAMP Moderate Rev. 5: 800-53 moderate IDs plus CA-8 | 178 | 100.0 | fedramp.gov | false |
| nist-800-171-r2 | NIST SP 800-171 Rev. 2: all 110 requirements | 110 | 100.0 | NIST SP 800-171r2 | false |
| cmmc-l2-v2 | CMMC 2.0 Level 2: 110 practices, mirroring 800-171 | 110 | 100.0 | DoD CIO CMMC / 32 CFR 170 | false |
| cis-v8 | CIS Controls v8: all safeguards | 153 | 100.0 | cisecurity.org | false |
| csa-ccm-v4 | CSA Cloud Controls Matrix v4: all controls | 197 | 100.0 | cloudsecurityalliance.org | false |
| pci-dss-4.0.1 | PCI DSS v4.0.1 at requirement x.y level | 63 | 100.0 | PCI SSC document library | false |
| hipaa-security | HIPAA Security Rule, 45 CFR 164.308-164.316, with (R)/(A) marked | 65 | 100.0 | eCFR | false |
| cyber-essentials-2025 | Cyber Essentials v3.2 "Willow": scope plus the 5 technical controls, using our own CE-* IDs | 31 | 100.0 | NCSC | false |
| tisax-vda-isa-6 | VDA ISA 6.0 information security questions (chapters 1-7) | 45 | 100.0 | ENX portal | false |

## Control-ID range

This stream uses **numbers 10-49 only**, for example `IAM-10`, `PHY-10` and `AIM-22`. There are 160 controls in
`catalog/controls/security-*.yaml`:

| File | Prefixes |
|---|---|
| security-governance.yaml | GOV-10..28, POL-10..11, RSK-10..11, CMP-10..11 |
| security-identity.yaml | IAM-10..18 |
| security-data.yaml | DAT-10..18, CRY-10..12, AST-10..15 |
| security-ops.yaml | OPS-10..20, LOG-10..12, MON-10..11, VUL-10..11, NET-10..15, END-10..12 |
| security-sdlc.yaml | SDL-10..19 |
| security-people.yaml | HR-10..16 |
| security-physical.yaml | PHY-10..18 |
| security-resilience.yaml | BCM-10..12, INC-10..13 |
| security-thirdparty.yaml | VEN-10..13, CLD-10..16 |
| security-privacy.yaml | PRV-10..25 |
| security-ai.yaml | AIM-10..22 |
| security-quality.yaml | QMS-10..17 |

The core controls (`*-01`) are reused wherever they fit.

## Modelling notes

- **Physical security for cloud-hosted organisations.** `PHY-10` covers the controls inherited from the cloud provider.
  Its evidence is the provider's SOC 2 or ISO 27001 report covering physical and environmental security, plus a review
  of the complementary user entity controls. Office controls are separate: `PHY-11..17`. `PHY-18` covers card-reading
  devices for PCI 9.5 and can be marked n/a where none are used.
- **800-53, FedRAMP and CMMC.** FedRAMP reuses the 800-53 moderate control map and adds CA-8. CMMC reuses the 800-171
  map one-to-one. The 17 Level 1 practices keep their `L1` prefix.
- **Evidence.** New controls carry manual evidence specs (`<ID>.M<n>`), each with its own `freshness_days`. No new
  automated checks were added.
