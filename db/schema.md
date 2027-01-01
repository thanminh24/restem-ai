# Firestore Schema — restem-local

Hand-maintained NoSQL schema for project `restem-local`. Update this file as part of every phase's Definition of Done when a collection is added or its fields change. This document is the substitute for a SQL migration history — field-name drift across `frontend/` and three separate backend curriculum folders is the primary risk it mitigates.

**Update policy:** any PR that reads from or writes to Firestore must verify the fields used match those documented here.

## V2 naming, ownership, and rollout contract

The v2 contract uses lower-camel-case Firestore fields, Firebase/Firestore timestamps,
and `schemaVersion: 2`. These names are reserved now; Phase 02 creates the repositories,
migration/backfill, and indexes. Existing documents remain v1 until explicitly migrated.
Never infer layered prerequisites from a legacy global `difficulty` value.

| Record | Canonical writer | Client access |
|---|---|---|
| published curriculum graph | FastAPI publisher | teacher/admin author APIs; learner-safe projection only |
| verified attempt/evidence | FastAPI grading/progress | no direct writes; learner may read own safe history later |
| learner-state snapshot | teammate learner-state component through trusted backend integration | no direct writes; no raw cross-user reads |
| selection decision | teammate selector through trusted backend integration | no direct Firestore authority |
| learner access/progress projection | FastAPI access policy | authenticated learner reads own projection only |
| `lessonDrafts` author workspace | teacher client | private owner CRUD; never publish/authorize directly |

The backend derives the learner ID from a verified Firebase token for public requests.
Service-owned records may contain `learnerId`, but clients cannot choose it. Backend
Admin SDK/service calls and teammate service integration must authenticate separately.

### `curricula/{curriculumId}` v2 additions

| Field | Type | Notes |
|---|---|---|
| `schemaVersion` | number | Literal `2` for layered curricula |
| `curriculumVersion` | number | Monotonic published content version |
| `graphVersion` | number | Monotonic prerequisite projection version |
| `nodes` | array<map> | Ordered frozen node summaries; full shape below |
| `publishedAt` | timestamp | Set only after the approval/publish transaction succeeds |

`nodes[n]` contains `nodeId`, `lectureId`, `order`, `layer`, `title`,
`learningObjectiveIds`, `skillIds`, `prerequisiteNodeIds`, `activityIds`, and
`variantIds`. `layer` is `start | easy | medium | hard`. At least one `start` node is
required; start nodes have no prerequisites; every other node references earlier nodes.
There is no curriculum-level difficulty in v2.

### `learnerEvidenceEvents/{eventId}` (reserved v2)

Immutable backend-written events with `schemaVersion`, `eventId`, `idempotencyKey`,
`learnerId`, `curriculumId`, `curriculumVersion`, `nodeId`, `attemptId`, `provenance`,
`skillResults`, `occurredAt`, `recordedAt`, and `graderVersion`. `provenance` is
`placement | verified_assessment | verified_completion | teacher_override`.
`skillResults` contains server-calculated `skillId`, normalized `score`, `passed`, and
`confidence`. Store no client-provided answer key.

### `learnerStateSnapshots/{snapshotId}` (reserved v2)

Teammate-owned immutable snapshots with `schemaVersion`, `snapshotId`, `learnerId`,
`curriculumId`, `curriculumVersion`, `sourceEventIds`, `skills`,
`satisfiedPrerequisiteNodeIds`, `activeMisconceptionCodes`, `reviewDueAt`,
`modelVersion`, `generatedAt`, and `freshUntil`. `skills` contains `skillId`, `mastery`,
`confidence`, and `updatedAt`. A snapshot is model state, not an unlock grant.

### `learnerAccess/{learnerId_curriculumId}` (reserved v2 projection)

Backend-written read projection with `schemaVersion`, `curriculumId`,
`curriculumVersion`, `graphVersion`, `policyVersion`, `evaluatedAt`, `freshUntil`,
`selectorDegraded`, `nodes`, and `nextNodeIds`. Node entries contain safe metadata,
state/reason codes, and missing prerequisite IDs only. Locked content and answer keys
must never be copied into this projection. The server-derived learner ID is encoded in
the document ID and is not duplicated in the learner-safe payload.

Selection requests/decisions are transient by default. If operational persistence is
needed for audit, store them in a backend-only collection with the exact v2 fixture
shape and retention policy; their presence never substitutes for `learnerAccess`.

---

## P1 Content Factory (specs/p1-content-factory/spec.md — schema pydantic chuẩn ở `backend/content/schemas.py`)

### `courses/{courseId}` (schema mới — seed `db/seed/course_nhap_mon_lap_trinh.json`)

| Field | Type | Notes |
|---|---|---|
| `title_vi` | string | |
| `mo_ta_vi` | string | |
| `grade_min` / `grade_max` | number | Khóa pilot: 6–9 |
| `order` | number | |
| `status` | string | `draft` \| `in_review` \| `published` — chỉ server ghi |
| `created_at` | string | ISO 8601 UTC (`shared/timeutil.now_iso()`) |

Rules: student/teacher chỉ đọc `published`; content/reviewer/admin đọc mọi status; client write DENY.

### `lessons/{lessonId}` (schema mới — ĐÈ legacy; node DAG của course)

| Field | Type | Notes |
|---|---|---|
| `course_id` | string | FK → `courses` |
| `title_vi` | string | |
| `stage` | string | `A` (Blockly) \| `B` (Python) |
| `order` | number | |
| `kind` | string | `lesson` \| `project` |
| `concept_tags` | array<string> | ⊆ whitelist 15 tag (specs/refs/prompts-guardrails.md §3) |
| `prerequisites` | array<string> | lesson ids — DAG |
| `est_minutes` | number | |
| `status` | string | như `courses` — student/teacher chỉ đọc `published` |
| `created_at` | string | ISO 8601 UTC |

### Server-only tuyệt đối (client MỌI VAI bị DENY đọc + ghi — rules P1)

`answer_keys/{itemId}` (đáp án quiz — không bao giờ nằm chung payload client-đọc-được),
`pipeline_runs/{runId}`, `render_jobs/{jobId}`, `llm_cache/{hash}`. Chi tiết field:
`backend/content/schemas.py` (workstream A).

---

## P3 Learning flow (specs/p3-learning-flow/spec.md — rules + seed delta workstream C)

### `attempts/{attemptId}` (bài làm quiz — server ghi khi chấm)

| Field | Type | Notes |
|---|---|---|
| `student_uid` | string | Firebase Auth UID — chính chủ đọc qua rules |
| `item_id` | string | FK → `content_items` (type `quiz`) |
| `kind` | string | `quiz` |
| `answers` | array | Lựa chọn của học sinh (KHÔNG bao giờ chứa đáp án đúng) |
| `score_pct` | number | 0–100, server tính |
| `at` | string | ISO 8601 UTC (`shared/timeutil` + `get_effective_now`) |

Rules: đọc = chính chủ (`student_uid`) + teacher/admin; content KHÔNG đọc; MỌI write client DENY.

### `xp_ledger/{uid}__{reason}__{ref}` (P3 — khóa tất định, idempotent)

| Field | Type | Notes |
|---|---|---|
| `student_uid` | string | Chính chủ đọc qua rules (P0 dùng `userId` — giữ tương thích) |
| `delta` | number | Mức XP theo `backend/learn/constants.py` |
| `reason` | string | `lesson_unit_done` \| `quiz_pass` \| `login_daily` \| `badge` \| `streak_bonus` |
| `ref` | string | item_id / ngày YYYY-MM-DD / mã huy hiệu |
| `at` | string | ISO 8601 UTC |

Doc id tất định → ghi lần 2 cùng khóa là no-op (nộp lại không cộng đôi).
Rules: đọc = chính chủ + teacher/admin; write client DENY (XP chỉ backend ghi).

### `learner_profiles` mở rộng P3 (chỉ server ghi)

`xp_total` (number) · `level` (floor(xp/100)+1) · `streak_days` · `streak_last_day`
(YYYY-MM-DD theo now hiệu lực đồng hồ ảo) · `streak_freezes` · `badges[]`
(`ve_doi_hinh` | `khong_bo_cuoc` | `chuoi_7_ngay`).

### Seed `db/seed/content_items_demo.json` (P3 delta)

76 content_items published; 3 lesson đầu khóa (`ct-thinking`, `blockly-basics`,
`blockly-loops`) đủ 4 loại (video/slide/quiz/exercise) × 3 mức (🟢🟡🔴) với payload
đầy đủ + `pipeline_timestamps` giả lập hợp lệ; map `answer_keys` (23 entry) nạp vào
collection `answer_keys/{item_id}` server-only — đáp án + `explain_vi` KHÔNG BAO GIỜ
nằm trong payload. Validator fail-fast: `db/seed/emulator_seed.py::_validate_content_items`.

---

## P5 STEM thực hành (specs/p5-stem/spec.md — rules + seed delta workstream C)

### `stem_projects/{projectId}` (thư viện dự án STEM — seed `db/seed/stem_projects.json`)

Port từ `the first frontend (steam-projects.js)` (11 vật liệu chuẩn +
7 dự án). Mỗi dự án:

| Field | Type | Notes |
|---|---|---|
| `title_vi` | string | |
| `field_vi` | string | Khoa học \| Kỹ thuật \| Nghệ thuật \| Môi trường |
| `difficulty` | string | `de` \| `trung_binh` \| `kho` (trục "kinh nghiệm" — 20 điểm khớp) |
| `difficulty_vi` | string | Nhãn hiển thị (Dễ/Trung bình/Khó) |
| `age_min` / `age_max` | number | Độ tuổi phù hợp (30 điểm khớp) |
| `time_minutes` | number | |
| `materials` | map<string,number> | key ⊆ 11 vật liệu chuẩn → số lượng (50 điểm khớp) |
| `extra_need` | array<string> | Vật liệu/dụng cụ mua thêm |
| `concept_tags` | array<string> | ⊆ whitelist 15 tag — ≥2 dự án giao bài vòng lặp (E2E) |
| `steps` | array<string> | Hướng dẫn từng bước (GET /projects/{id}) |
| `safety_warnings` | array<string> | Cảnh báo an toàn (bắt buộc, không rỗng) |
| `principle_vi`, `skills_vi`, `substitutions`, `ext_programming_vi`, `ext_robot_vi` | | Bổ trợ hướng dẫn |
| `created_at` | string | ISO 8601 UTC |

Rules: mọi user đăng nhập đọc; client write DENY (chỉ backend Admin SDK seed).
Validator fail-fast: `_validate_stem_projects`.

### `stem_submissions/{submissionId}` (bài nộp STEM — server ghi)

| Field | Type | Notes |
|---|---|---|
| `student_uid` | string | Firebase Auth UID |
| `lesson_id` / `project_id` | string | FK → lessons / stem_projects |
| `photo_path` | string | Ảnh sản phẩm ĐÃ blur mặt (bất biến §10b) |
| `praise_vi` | string | Lời khen mẫu published chọn ngẫu nhiên (khen NGAY) |
| `vision_feedback_vi` | string | Nhận xét Gemini Vision — CHỈ GV thấy khi `pending_review` |
| `status` | string | `pending_review` \| `approved` |
| `teacher_uid` / `decided_at` | string | nullable — set khi GV duyệt |
| `at` | string | ISO 8601 UTC |

Rules: **read + write DENY TUYỆT ĐỐI mọi vai** — mọi truy cập qua API backend
(GET /submissions/mine strip `vision_feedback_vi` khi pending; GET
/submissions/pending chỉ teacher/admin). Rào an toàn trẻ em: `vision_feedback_vi`
không bao giờ tới client trực tiếp.

### `feed_posts/{postId}` (feed lớp — server tạo khi GV approve)

| Field | Type | Notes |
|---|---|---|
| `student_uid` | string | |
| `ten_hien_thi` | string | Tên hiển thị |
| `project_title_vi` | string | |
| `photo_path` | string | Ảnh ĐÃ blur mặt |
| `feedback_vi` | string | Nhận xét ĐÃ duyệt (đã strip trạng thái pending) |
| `at` | string | ISO 8601 UTC |

Rules: mọi user đăng nhập đọc; client write DENY (chỉ backend tạo khi duyệt).

### 5 `praise_template` published (seed `db/seed/stem_praise_templates.json`)

5 content_items `type='praise_template'`, `status='published'` (bất biến I2 — lời
khen đã duyệt sẵn), `payload.text_vi` khen ngợi định tính (cấm điểm số x/y). Backend
workstream A chọn ngẫu nhiên 1 khi em nộp ảnh → khen NGAY. Validator fail-fast:
`_validate_stem_praise_templates`.

---

## Existing collections (pre-consolidation, from `references/`)

### `users/{userId}`

| Field | Type | Notes |
|---|---|---|
| `uid` | string | Firebase Auth UID, matches document ID |
| `email` | string | |
| `displayName` | string | |
| `photoURL` | string | nullable |
| `role` | string | `"user"` \| `"admin"` |
| `xp` | number | Community XP points |
| `level` | number | Computed from `xp` |
| `createdAt` | timestamp | |

#### `users/{userId}/history/{docId}` (subcollection)

| Field | Type | Notes |
|---|---|---|
| `type` | string | e.g. `"detection"`, `"lesson"` |
| `data` | map | Snapshot of the event payload |
| `createdAt` | timestamp | |

---

### `posts/{postId}`

| Field | Type | Notes |
|---|---|---|
| `author_id` | string | Firebase Auth UID |
| `title` | string | |
| `content` | string | |
| `imageUrl` | string | nullable |
| `likes` | number | |
| `createdAt` | timestamp | |
| `updatedAt` | timestamp | nullable |

---

### `projects/{projectId}`

| Field | Type | Notes |
|---|---|---|
| `name` | string | Material/project display name |
| `description` | string | |
| `category` | string | e.g. `"plastic"`, `"metal"` |
| `difficulty` | string | `"easy"` \| `"medium"` \| `"hard"` |
| `materials` | array<string> | Required material keys |
| `imageUrl` | string | nullable |
| `author_id` | string | Firebase Auth UID |
| `approved` | boolean | Admin-approved flag |
| `createdAt` | timestamp | |

---

### `lessons/{lessonId}`

| Field | Type | Notes |
|---|---|---|
| `authorId` | string | Firebase Auth UID |
| `title` | string | |
| `content` | string | HTML content |
| `track` | string | `"stem"` \| `"code"` |
| `status` | string | `"draft"` \| `"pending"` \| `"approved"` \| `"rejected"` |
| `isPublic` | boolean | |
| `createdAt` | timestamp | |
| `updatedAt` | timestamp | |

---

### `lesson_projects/{projectId}`

| Field | Type | Notes |
|---|---|---|
| `authorId` | string | Firebase Auth UID |
| `lessonId` | string | FK → `lessons` |
| `content` | string | HTML worksheet/exercise |
| `imageUrl` | string | nullable — submitted worksheet image |
| `score` | number | nullable — numeric score from grading |
| `createdAt` | timestamp | |

---

## New collections (added by Phases 8–10)

### `curricula/{curriculumId}`

Added by Phase 8/9 (curriculum generation).

| Field | Type | Notes |
|---|---|---|
| `authorId` | string | Firebase Auth UID |
| `title` | string | Curriculum title |
| `track` | string | `"stem"` \| `"code"` |
| `subject` | string | e.g. `"Tái chế nhựa"`, `"Python basics"` |
| `status` | string | `"draft"` \| `"pending"` \| `"approved"` \| `"generating"` |
| `outline` | array<map> | Array of `{order, title, objectives}` per lecture |
| `lectureCount` | number | |
| `createdAt` | timestamp | |
| `updatedAt` | timestamp | |

---

### `lectures/{lectureId}`

Added by Phase 8/9. Each document is one lecture within a curriculum.

| Field | Type | Notes |
|---|---|---|
| `curriculumId` | string | FK → `curricula` |
| `authorId` | string | Firebase Auth UID (inherited from curriculum) |
| `order` | number | 1-indexed position within curriculum |
| `title` | string | |
| `content` | string | HTML body |
| `exercises` | array<map> | `[{prompt, answer_key, type}]` |
| `quiz` | array<map> | See `quizzes` schema |
| `videoScript` | string | nullable — full video script |
| `scriptSummary` | string | nullable — condensed script |
| `infographicScript` | string | nullable — ≤2 min infographic |
| `slides` | array<map> | nullable — `[{title, body, notes}]` |
| `createdAt` | timestamp | |
| `updatedAt` | timestamp | |

---

### `diagnostics/{docId}`

Added by Phase 10.

| Field | Type | Notes |
|---|---|---|
| `userId` | string | Firebase Auth UID |
| `track` | string | `"stem"` \| `"code"` |
| `answers` | array<map> | `[{questionId, selectedOption, isCorrect}]` |
| `score` | number | 0–100 |
| `masteryBand` | string | `"beginner"` \| `"intermediate"` \| `"advanced"` |
| `createdAt` | timestamp | |

---

### `mastery_scores/{docId}`

Added by Phase 10.

| Field | Type | Notes |
|---|---|---|
| `userId` | string | Firebase Auth UID |
| `track` | string | `"stem"` \| `"code"` |
| `subject` | string | |
| `score` | number | Latest diagnostic score |
| `band` | string | `"beginner"` \| `"intermediate"` \| `"advanced"` |
| `updatedAt` | timestamp | |

---

### `quizzes/{quizId}`

Added by Phase 8/9/10. Structured quiz JSON (machine-gradable).

| Field | Type | Notes |
|---|---|---|
| `authorId` | string | Firebase Auth UID |
| `lectureId` | string | FK → `lectures`, nullable for standalone diagnostics |
| `track` | string | `"stem"` \| `"code"` |
| `questions` | array<map> | `[{id, prompt, type, options, correct, explanation}]` |
| `createdAt` | timestamp | |

**`questions[n]` sub-fields:**

| Field | Type | Notes |
|---|---|---|
| `id` | string | Stable local ID |
| `prompt` | string | Question text |
| `type` | string | `"mcq"` \| `"essay"` \| `"fill"` |
| `options` | array<string> | MCQ options (null for non-MCQ) |
| `correct` | string | Correct answer or index |
| `explanation` | string | nullable |

---

### `progress/{docId}`

Added by Phase 5/6 (mark-as-complete + rollup).

| Field | Type | Notes |
|---|---|---|
| `userId` | string | Firebase Auth UID |
| `lectureId` | string | FK → `lectures` |
| `curriculumId` | string | FK → `curricula` |
| `completedAt` | timestamp | When the user marked it done |
| `quizScore` | number | nullable — score if quiz was taken |
