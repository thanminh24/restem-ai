# API Contract — ReSTEM AI Backend

**Version:** 0.2.0 (v2 layered-contract freeze; v1 routes remain implemented)
**Base URL:** `http://localhost:8000/api/v1` (dev) | `https://<prod-host>/api/v1` (prod)  
**Auth:** All authenticated endpoints require `Authorization: Bearer <firebase-id-token>` header.  
**Content-Type:** `application/json` unless noted.

> **Freeze policy:** Shapes in this document are the contract frontend phases (P4-P6) build against.  
> Do not change a shape already used by a downstream phase without bumping the version comment  
> on that endpoint and coordinating with all consumers. Add new fields freely (backward-compatible);  
> removing or renaming existing fields is a breaking change.

## V2 layered curriculum and personalization contract

This section freezes the shared wire contract before v2 routes are registered. The
Pydantic source is in `backend/curriculum_core/layered_contracts.py` and
`backend/personalization/contracts.py`; executable JSON examples are in
`backend/tests/fixtures/contracts/v2/`. V2 wire fields use lower camel case. Existing
v1 routes below keep their current snake-case payloads until their documented migration.

> **Not served yet.** No route returns these shapes and nothing outside
> `backend/personalization/` imports them — do not build a client against this
> section. The personalization logic that *is* live uses a different model:
> Elo mastery 0–1 with bands `can_cung_co/chua_dat/dat/vung`
> (`backend/reco/learner_model.py`), the R0–R12 rule engine
> (`backend/reco/rule_engine.py`), and the cognitive ladder
> `nhan_biet → thong_hieu → van_dung → van_dung_cao` (`backend/learn/ladder.py`).

### Product invariants

- A curriculum is one approved standard graph. `start`, `easy`, `medium`, and `hard`
  are ordered node layers, not four curricula and not a learner difficulty property.
- Every learner completes `start`. Placement evidence can prequalify later learning,
  but cannot waive `start` or a required prerequisite.
- Teammate tier aliases map as `calibration → start`, `easy → easy`,
  `standard → medium`, and `advanced → hard`. Aliases never persist as curriculum
  difficulty.
- Firebase bearer-token verification supplies public-request identity. No public v2
  body accepts `userId`, mastery, completions, score, or answer keys as authority.
- Selector output is advisory. A deterministic backend access policy verifies the
  published curriculum/version, prerequisites, server evidence, and decision freshness.
- Learner access summaries contain safe metadata only. A locked node response never
  contains lecture content, exercises, generation artifacts, quiz answers, or rubrics.

### Contract inventory

| Contract | Producer | Consumer | Authority |
|---|---|---|---|
| `CurriculumGraphContract` | FastAPI publisher | access policy + selector projection | canonical published content topology |
| `LearnerEvidenceEvent` | FastAPI grading/progress services | learner-state updater | immutable verified evidence |
| `LearnerStateSnapshot` | teammate learner-state component | selector + access integration | canonical model state, never direct authorization |
| `SelectionRequest` | FastAPI selection service | teammate selector | server-built eligible choices and snapshot reference |
| `SelectionDecision` | teammate selector | FastAPI access policy | advisory recommendation only |
| `LearnerCurriculumAccess` | FastAPI access policy | authenticated SPA | authoritative learner-safe access projection |

All six contracts require `schemaVersion: 2`. Curriculum, graph, policy, grader, and
model versions are independently recorded so a decision is reproducible.

### Required semantics

- IDs are opaque, stable strings. Published `nodeId` and `lectureId` values cannot be
  regenerated when content is edited; a publish creates a new `curriculumVersion`.
- Timestamps are RFC 3339 values with an explicit timezone. Naive timestamps fail
  validation.
- Evidence idempotency is keyed by `idempotencyKey`. Replaying the same key and payload
  returns the original result; the same key with a different payload is a conflict.
- The initial selector adapter is in-process behind `SelectorPort`. An HTTP or
  projection adapter may replace it without changing these contracts.
- A selector attempt has a 1-second deadline and at most two attempts. A retry reuses
  the same `requestId`; validation errors are not retried. Decisions expire after at
  most 60 seconds.
- Missing, stale, invalid, timed-out, or version-mismatched selector output cannot
  unlock anything. If `start` is incomplete, the safe fallback exposes only available
  `start` nodes. Otherwise existing completed/in-progress state remains visible and no
  new node is unlocked until a valid decision is available.
- Protected node fetches re-run deterministic policy or consume a still-current
  backend entitlement. Recommendation text and LLM/GraphRAG output never authorize.

### Canonical processing sequence

`authenticated attempt → server grading → immutable evidence event → learner-state
update → selection request/decision → deterministic access evaluation → learner-safe
response`

Each hop preserves the attempt/event/request IDs needed for audit. The selector does
not receive answer keys or raw locked content.

### Learner access shape

The frozen access fixture is
`backend/tests/fixtures/contracts/v2/learner-curriculum-access.json`. Node states are
`locked | available | in_progress | completed`. Stable reason codes are:

`START_REQUIRED`, `START_AVAILABLE`, `PREREQUISITE_INCOMPLETE`,
`MASTERY_EVIDENCE_INSUFFICIENT`, `EVIDENCE_STALE`,
`CURRICULUM_VERSION_MISMATCH`, `GRAPH_VERSION_MISMATCH`,
`SELECTOR_UNAVAILABLE`, `SELECTOR_DECISION_STALE`, `SELECTOR_DECISION_INVALID`,
`NODE_AVAILABLE`, `NODE_IN_PROGRESS`, `NODE_COMPLETED`, and `TEACHER_OVERRIDE`.

### V1 migration warnings

- `POST /curriculum/generate` currently accepts a global `difficulty`; v2 generation
  removes it and produces one layered graph.
- `POST /grade/text` currently accepts `correct_answer`, and `POST /progress` accepts
  `quiz_score`; neither field is trusted by v2. Server attempt records and answer-key
  lookup replace them before v2 learner wiring.
- `POST /graphrag/roadmap` currently accepts `user_id`, `mastery_band`, and completion
  IDs. It is a demo/compatibility recommendation only and must never grant access.
- Exact public v2 route names and HTTP error envelopes are finalized in Phase 06; the
  models and trust semantics in this section are already frozen.

---

## Infra

### `GET /health`

No auth required.

**Response 200**
```json
{
  "status": "ok",
  "detection_backend": "local",
  "gemini_model": "gemini-2.0-flash",
  "firebase_project": "restem-local"
}
```

---

## Detection — `POST /api/v1/detect`

**Phase 7.** Accepts a multipart image upload; runs material detection and safety check.

**Request** — `multipart/form-data`
| Field | Type | Required | Notes |
|---|---|---|---|
| `file` | file | yes | JPEG / PNG image |
| `run_safety_check` | boolean | no | default `true` |

**Response 200**
```json
{
  "is_safe": true,
  "safety_reason": "Contains only recyclable items",
  "detections": [
    {
      "label": "plastic_bottle",
      "label_vi": "Chai nhựa",
      "confidence": 0.87,
      "bbox": [120, 45, 300, 400]
    }
  ],
  "gemini_labels": [
    { "key": "plastic_bottle", "name_vi": "Chai nhựa" }
  ],
  "annotated_image_base64": "<base64-jpeg>"
}
```

**Response 400** — image too small / unsupported format  
**Response 503** — detection model not loaded

---

## Recommendation — `POST /api/v1/recommend`

**Phase 7/8.** Returns project recommendations given detected materials.

**Request**
```json
{
  "detected_labels": ["plastic_bottle", "cardboard"],
  "user_id": "uid123",
  "difficulty": "medium"
}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `detected_labels` | string[] | yes | Material keys from `/detect` |
| `user_id` | string | no | If provided, excludes already-completed projects |
| `difficulty` | string | no | `"easy"` \| `"medium"` \| `"hard"` — omit to return all |

**Response 200**
```json
{
  "recommendations": [
    {
      "project_id": "proj_abc",
      "name": "Đèn lồng tái chế",
      "description": "...",
      "difficulty": "medium",
      "matched_materials": ["plastic_bottle"],
      "missing_materials": ["paint"],
      "score": 0.92
    }
  ]
}
```

---

## Curriculum — Core

### `POST /api/v1/curriculum/generate`

**Phase 8/9.** Generate a full curriculum outline + per-lecture content.

**Auth required.**

**Request**
```json
{
  "track": "stem",
  "subject": "Tái chế nhựa",
  "requirements": "Học sinh lớp 6, tập trung vào kỹ năng thực hành",
  "lecture_count": 5,
  "difficulty": "medium"
}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `track` | string | yes | `"stem"` \| `"code"` |
| `subject` | string | yes | Topic / course title |
| `requirements` | string | no | Teacher free-text requirements |
| `lecture_count` | number | no | Default 5 |
| `difficulty` | string | no | `"easy"` \| `"medium"` \| `"hard"` |

**Response 202** — generation is async; the job is queued and runs when the
worker reaches it. Jobs execute one at a time across all teachers, so
`estimated_seconds` scales with queue position.
```json
{
  "curriculum_id": "curr_xyz",
  "status": "queued",
  "estimated_seconds": 30
}
```

**Response 400** — invalid track / missing required fields

Poll `GET /api/v1/curriculum/{id}` for status:
`queued` → `generating` → `draft` (outline ready for the teacher to edit).

---

### `PATCH /api/v1/curriculum/{curriculum_id}/outline`

Replace the AI-drafted outline with the teacher's edited version. This is the
human step: the model drafts, the teacher reworks it, and approval then
generates lectures from the **edited** outline.

**Auth required** — owner or admin.

**Request** — full replacement; entry `order` values are renumbered 1..N server-side.
```json
{
  "outline": [
    {"order": 1, "title": "Bài mở đầu", "objectives": ["Hiểu khái niệm"]},
    {"order": 2, "title": "Thực hành", "objectives": []}
  ]
}
```

**Response 200**
```json
{
  "curriculum_id": "curr_xyz",
  "outline": [{"order": 1, "title": "Bài mở đầu", "objectives": ["Hiểu khái niệm"]}],
  "lecture_count": 1
}
```

**Response 409** — outline is frozen once generation has started (editable only
while status is `draft` or `failed`).
**Response 403** — not the owner.
**Response 422** — empty outline.

---

### `GET /api/v1/curriculum/{curriculum_id}`

**Auth required.** Poll this for generation progress.

| Field | When present | Notes |
|---|---|---|
| `queue_position` | `status == "queued"` | 1 = next to run (counts the job currently generating) |
| `error` | `status == "failed"` | Human-readable reason, safe to show the teacher |

**Response 200**
```json
{
  "curriculum_id": "curr_xyz",
  "track": "stem",
  "subject": "Tái chế nhựa",
  "status": "approved",
  "outline": [
    {
      "order": 1,
      "title": "Giới thiệu tái chế nhựa",
      "objectives": ["Hiểu các loại nhựa", "Phân loại rác nhựa"]
    }
  ],
  "lecture_count": 5,
  "author_id": "uid123",
  "created_at": "2026-07-17T10:00:00Z"
}
```

**Response 404** — curriculum not found  
**Response 403** — not owner / not admin

---

### `PATCH /api/v1/curriculum/{curriculum_id}/status`

**Owner or admin.** Owner may set `"approved"` on their own draft (approval gate). Admin may approve or reject any curriculum.

**Request**
```json
{ "status": "approved" }
```

`status` values: `"pending"` | `"approved"` | `"rejected"` | `"draft"` (pipeline also uses `"generating"` / `"failed"` internally)

**Response 200**
```json
{ "curriculum_id": "curr_xyz", "status": "approved" }
```

---

### `POST /api/v1/curriculum/{curriculum_id}/regenerate/{lecture_order}`

**Auth required.** Regenerate a single lecture without re-running the full pipeline (C13).

**Request**
```json
{ "reason": "Too difficult for target audience" }
```

**Response 202**
```json
{ "lecture_id": "lec_abc", "status": "queued" }
```

**Response 409** — curriculum status is not `approved` (lectures must exist before
one can be regenerated).
**Response 404** — no lecture at that order.

Note: a failed regeneration records `lastError` on the curriculum, exposes it as
`last_error` from `GET /curriculum/{id}`, but leaves its
`status` as `approved` — one bad lecture does not invalidate the curriculum.

---

## Lectures

### `GET /api/v1/curriculum/{curriculum_id}/lectures`

**Auth required.**

**Response 200**
```json
{
  "lectures": [
    {
      "lecture_id": "lec_abc",
      "curriculum_id": "curr_xyz",
      "order": 1,
      "title": "Giới thiệu tái chế nhựa",
      "content": "<html>...</html>",
      "exercises": [
        { "prompt": "...", "answer_key": "...", "type": "short_answer" }
      ],
      "quiz": [
        {
          "id": "q1",
          "prompt": "Nhựa PET có ký hiệu tái chế số mấy?",
          "type": "mcq",
          "options": ["1", "2", "3", "4"],
          "correct": "1",
          "explanation": "PET = Polyethylene Terephthalate, ký hiệu số 1."
        }
      ],
      "video_script": null,
      "script_summary": null,
      "infographic_script": null,
      "slides": null,
      "created_at": "2026-07-17T10:05:00Z"
    }
  ]
}
```

---

## Progress (mark-as-complete)

### `POST /api/v1/progress`

**Auth required.** Mark a lecture as complete.

**Request**
```json
{
  "lecture_id": "lec_abc",
  "curriculum_id": "curr_xyz",
  "quiz_score": 85
}
```

`quiz_score` is optional (omit if no quiz was taken).

**Response 201**
```json
{
  "progress_id": "prog_123",
  "lecture_id": "lec_abc",
  "curriculum_id": "curr_xyz",
  "completed_at": "2026-07-17T11:00:00Z"
}
```

**Response 409** — already marked complete (idempotent: re-marking is a no-op returning 200 instead)

---

### `GET /api/v1/progress/{curriculum_id}`

**Auth required.** Returns completion rollup for the requesting user.

**Response 200**
```json
{
  "curriculum_id": "curr_xyz",
  "total_lectures": 5,
  "completed_lectures": 3,
  "completion_pct": 60,
  "completed": [
    { "lecture_id": "lec_abc", "completed_at": "2026-07-17T11:00:00Z", "quiz_score": 85 }
  ]
}
```

---

## Diagnostics

### `POST /api/v1/diagnostics`

**Auth required.** Submit a diagnostic test and receive a mastery band.

**Request**
```json
{
  "track": "stem",
  "answers": [
    { "question_id": "q1", "selected_option": "1" },
    { "question_id": "q2", "selected_option": "recycling" }
  ]
}
```

**Response 200**
```json
{
  "diagnostic_id": "diag_abc",
  "score": 72,
  "mastery_band": "intermediate",
  "band_thresholds": { "beginner": 0, "intermediate": 50, "advanced": 80 },
  "recommended_difficulty": "medium"
}
```

---

### `GET /api/v1/diagnostics/{user_id}`

**Auth required (own uid or admin).**

**Response 200**
```json
{
  "user_id": "uid123",
  "diagnostics": [
    {
      "diagnostic_id": "diag_abc",
      "track": "stem",
      "score": 72,
      "mastery_band": "intermediate",
      "created_at": "2026-07-17T09:00:00Z"
    }
  ]
}
```

---

## Grading

### `POST /api/v1/grade/text`

**Auth required.** Auto-grade a text answer against a quiz question.

**Request**
```json
{
  "question_id": "q1",
  "question_prompt": "Nhựa PET có ký hiệu số mấy?",
  "correct_answer": "1",
  "student_answer": "số 1",
  "type": "short_answer"
}
```

**Response 200**
```json
{
  "is_correct": true,
  "score": 100,
  "feedback": "Đúng! PET = số 1."
}
```

---

### `POST /api/v1/grade/image`

**Auth required.** Grade a submitted worksheet image.  
**Request** — `multipart/form-data`

| Field | Type | Required | Notes |
|---|---|---|---|
| `file` | file | yes | JPEG/PNG of student worksheet |
| `lesson_project_id` | string | yes | FK → `lesson_projects` |

**Response 200**
```json
{
  "lesson_project_id": "lp_abc",
  "score": 85,
  "feedback": "Bài làm đầy đủ. Cần bổ sung phần kết luận.",
  "annotated_image_base64": "<base64-jpeg>"
}
```

---

## GraphRAG (Phase 11 — teammate-owned)

### `POST /api/v1/graphrag/roadmap`

**Auth required.**

**Request**
```json
{
  "user_id": "uid123",
  "track": "stem",
  "mastery_band": "intermediate"
}
```

**Response 200**
```json
{
  "recommended_path": [
    { "curriculum_id": "curr_xyz", "reason": "Builds on your existing knowledge of sorting." }
  ]
}
```

---

### `POST /api/v1/graphrag/compatibility`

**Auth required.** Check if a set of detected materials is compatible with a project's requirements.

**Request**
```json
{
  "detected_labels": ["plastic_bottle", "cardboard"],
  "project_id": "proj_abc"
}
```

**Response 200**
```json
{
  "compatible": true,
  "missing_materials": [],
  "substitutions": []
}
```

---

## STEM Curriculum Track (Phase 8 — teammate-owned)

### `POST /api/v1/curriculum/stem/generate`

Delegates to `curriculum_stem/` after the core pipeline selects `track="stem"`.  
Shape identical to `POST /api/v1/curriculum/generate` with `track` locked to `"stem"`.  
Additional field in response:

```json
{ "slides_included": true }
```

---

## Code-Track Curriculum (Phase 9)

### `POST /api/v1/curriculum/code/generate`

Delegates to `curriculum_code/` after the core pipeline selects `track="code"`.  
Shape identical to `POST /api/v1/curriculum/generate` with `track` locked to `"code"`.  
Additional field in response:

```json
{ "knowledge_base_version": "w3schools-2026-07" }
```

---

## Error Envelope (all endpoints)

On non-2xx responses the body is always:

```json
{
  "detail": "Human-readable message"
}
```

FastAPI's default validation error (422) follows the standard Pydantic shape:
```json
{
  "detail": [
    { "loc": ["body", "track"], "msg": "field required", "type": "value_error.missing" }
  ]
}
```
