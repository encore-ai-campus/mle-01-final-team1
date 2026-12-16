-- Migration: 001_extend_memories
-- Date: 2026-12-15
-- Purpose: Profile-Memory Agent integration
-- Preserve existing memory records and legacy compatibility.

BEGIN;

-- 1. Enable pgvector

CREATE EXTENSION IF NOT EXISTS vector
WITH SCHEMA extensions;


-- 2. Extend memories table

ALTER TABLE public.memories
    ADD COLUMN IF NOT EXISTS consultation_id TEXT,
    ADD COLUMN IF NOT EXISTS event_id TEXT,
    ADD COLUMN IF NOT EXISTS embedding extensions.vector(1536);


-- 3. Prevent duplicate consultation summaries

CREATE UNIQUE INDEX IF NOT EXISTS
    uq_memories_consultation_summary
ON public.memories (user_id, consultation_id)
WHERE memory_type = 'consultation_summary'
  AND consultation_id IS NOT NULL;


-- 4. Prevent duplicate recommendation and decision events

CREATE UNIQUE INDEX IF NOT EXISTS
    uq_memories_history_event
ON public.memories (
    user_id,
    consultation_id,
    event_id,
    memory_type
)
WHERE memory_type IN ('recommendation', 'user_decision')
  AND consultation_id IS NOT NULL
  AND event_id IS NOT NULL;


-- 5. Add retrieval indexes

CREATE INDEX IF NOT EXISTS
    idx_memories_user_consultation
ON public.memories (user_id, consultation_id);


CREATE INDEX IF NOT EXISTS
    idx_memories_user_type_created
ON public.memories (
    user_id,
    memory_type,
    created_at DESC
);

COMMIT;