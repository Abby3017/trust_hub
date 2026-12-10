# Scaling and next designs

**Audience:** engineers. **Status of everything below: design, not built**, unless marked.

## Duplicate detection today (built)
Weighted score: purpose (TF-IDF cosine on name and purpose, 0.6), implementation (3-word shingles with Jaccard for code and skills, node fingerprints for n8n, 0.25) and shared systems (Jaccard on connectors, 0.15). A shingle is a run of three consecutive words; two tools are compared by the share of shingles they have in common. Weak spots: renaming variables lowers the score, and different languages are never compared.

## Duplicate detection at scale (designed)
Run the cheapest step first and the LLM last:
1. Store one profile per approved tool version: purpose, systems, data class, regions, tags, a short summary and an **effect graph** (the reads, writes and calls on named systems, in order, for example `read HR roster, write project_costs, email manager`).
2. Search with approximate nearest-neighbour (HNSW in pgvector) over a summary vector and a graph vector, filtered by shared system. A database query, no LLM.
3. Compare effect graphs with graph hashing, so a Python script, a TypeScript file and an n8n workflow doing the same job look alike. Narrow to the top 10.
4. The compare agent reads only those 10.

Storage: Postgres with the graph as JSONB, a graph hash, a vector column and a systems array. A graph database is not needed while graphs are small and compared whole.

## Behaviour tags for law and policy (prototype built; see ADR 0005)
**Problem.** The country-law checks read only the manifest. The AI can correct two fields, but data location, transfer mechanism, lawful basis, retention and special categories are never checked against the code.

**Why not put the law in the model's context.** Studies summarised in the project's research notes report plain LLMs scoring roughly 45 to 50 micro-F1 on a 300-scenario GDPR task and, for code-to-article linking, a best top-1 accuracy of about 21%. That is not auditable enough to decide a block, and a model gives no "version 2026-11-22 of the rule said X" trail.

**Design.**
1. A **closed vocabulary** of behaviour tags (for example `handles:personal_data`, `handles:special_category.health`, `sends_to:external:<region>`, `decides_about_person`, `stores_without_retention`).
2. A **tagging agent** labels code in small chunks. It is **not shown the rules**, so it does not tag to fit them. Each tag carries file, line and quote and is verified by the same citation check.
3. Law and policy rules are written **in tag terms** in the pack (Legal-owned YAML), applied by plain code.
4. **One-way:** a tag can raise an obligation, never clear one.
5. A third status, **Not verified**, for obligations no tag could confirm or deny, so a missed tag never reads as a pass.
6. Tags depend on the code, not the law: cache per tool version, add a country by adding a pack, no re-tagging.
7. The large law text is used **offline** to help draft pack rules for Legal to review, not at runtime.

**Main risk:** a missed tag is a false pass. Measure tag precision and recall on a labelled set before trusting it.

## Other scale limits
SQLite and a single process; mock identity; Streamlit UI; regex scanners behind a real `Analyzer` interface so gitleaks and Semgrep can slot in.
