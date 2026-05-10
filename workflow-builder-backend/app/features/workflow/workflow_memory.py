"""WorkflowMemory: cross-run memory for workflows.

This module previously contained an unused in-process memory class.
Long-term memory is now implemented via:

- ``memory_extractor.py`` — extracts lessons from completed runs
- ``memory_retriever.py`` — retrieves relevant memories for new runs
- ``memory_dal`` (app.dal.memory_dal) — Supabase/pgvector storage

These modules implement the Extract-Store-Inject pattern for cross-run
workflow learning.  See migration ``062_workflow_memories.sql`` for the
database schema.
"""
