# 0012: Embeddings are Voyage voyage-4 at 1024 dimensions

**Status:** accepted (2026-12-23).

## Context

The schema planned `thea.memories.embedding` as `VECTOR(1536)`. No current
Voyage text model produces 1536 dimensions: the voyage-4 family (and 3.5 /
3-large) offers 256, 512, 1024 (default) or 2048. pgvector's HNSW index on the
`vector` type stops at 2000 dimensions, so 2048 would rule out the index we'll
want once memories number in the thousands. Retrieval runs on every turn, so
query-embedding latency counts toward her response time.

## Decision

- `embedding` is `VECTOR(1024)`.
- Memories are embedded with **`voyage-4`** (`input_type="document"`); turn
  queries with **`voyage-4-lite`** (`input_type="query"`). Voyage documents
  that all voyage-4 models share one embedding space, so the cheaper, faster
  model can query vectors written by the better one.
- Only `thea_agent/memory/writer.py` talks to Voyage (invariant 1).
- Without `VOYAGE_API_KEY`, memory still works: rows are written without an
  embedding, dedupe falls back to normalized-text matching, and retrieval to
  Postgres full-text search plus recency and salience. Adding the key later
  improves recall without a migration; a backfill embeds the rows that lack a
  vector.

## Consequences

- The workbook's `memories.embedding` type changes to `vector(1024)`; the
  revised Phase 1 rows file carries it.
- Switching to a model outside the voyage-4 family means re-embedding every
  memory (a one-off job), since vectors from different families aren't
  comparable.
