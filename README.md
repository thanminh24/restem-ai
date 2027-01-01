# ReSTEM AI

A learning site for STEM and programming, in Vietnamese. Teachers let AI draft a course and approve it. Students get a next lesson that fits what they already know. A student can also take a photo of old materials, and the app suggests a project to build from them.

![AI drafts a course and the teacher approves it. Fixed rules choose each student's next lesson. A photo of old materials becomes a project](figures/overview.png)

- **Courses.** AI writes an outline, the teacher changes and approves it, then AI writes the lessons, exercises and quizzes. One lesson can be made again without touching the rest.
- **Next lesson.** Each skill has a score from 0 to 1. Fixed rules read the scores and choose the next step, with a reason. A teacher can overrule them. This part uses no AI model.
- **Grading.** The server grades. Answer keys never reach the browser.
- **Roles.** Student, teacher and admin rights are checked on the server and again by the database rules.

## 1. Install

You need Python 3.11, Node and Java 21. Java runs the local test database.

```bash
git clone https://github.com/thanminh24/restem-ai.git
cd restem-ai
pip install -r backend/requirements.txt
npm install
```

## 2. Run on your computer

No keys are needed. The data lives in the Firebase emulator and is gone when you stop it. Use one terminal for each block.

```bash
cd db && npx firebase emulators:start --config firebase.docker.json \
  --only firestore,auth --project restem-local
```

```bash
export FIREBASE_USE_EMULATOR=true FIREBASE_PROJECT_ID=restem-local
export FIRESTORE_EMULATOR_HOST=localhost:8080 FIREBASE_AUTH_EMULATOR_HOST=localhost:9099
python db/seed/emulator_seed.py                    # sample course and accounts
uvicorn backend.main:app --port 8000
```

```bash
python3 -m http.server --directory frontend 5173
```

Open <http://localhost:5173/login.html?firebaseEmulator=1> and sign in as `student1@example.com`, `teacher1@example.com` or `admin1@example.com` with the password `demo-password`. Writing courses and checking photos need a Gemini key.

## 3. Settings

To use your own Firebase project, copy `.env.example`, fill it in, put the public web settings in `frontend/shared/config.js`, and run `docker compose up --build`. The page is then at <http://localhost:5175>.

| Setting | Meaning |
|---|---|
| `GEMINI_API_KEYS` | One or more Gemini keys |
| `FIREBASE_PROJECT_ID` | Your Firebase project |
| `FIREBASE_SERVICE_ACCOUNT_HOST_PATH` | Path of its service account file |
| `IMGBB_API_KEYS` | Storage for pictures |
| `DETECTION_BACKEND` | `local`, or `hosted` for a separate detection server |
| `CORS_ORIGINS` | Web addresses that may call the server |
| `SEED_PASSWORD` | Password of the sample accounts, 12 letters or more. Needed to fill a real project |

All values in this repo are examples. Keys stay on the server.

## 4. Tests

```bash
DEMO_MODE=true python3 -m pytest backend/tests db/seed -q -m "not llm and not slow"
cd db && npm install && npm run test:rules        # database rules; stop the emulator first
```

Some server tests need the emulator and are skipped without it.

## 5. Code layout

```text
backend/curriculum_core/   drafting, approval and lessons
backend/reco/              skill scores and the rules for the next lesson
backend/learn/             quizzes, grading and points
backend/detection/         finding materials in photos, with YOLO
backend/detection-service/ the same finder as a separate service, with its own copy of the model
backend/stem/              projects to build
backend/classes/           classes and join codes
backend/users/, admin/     accounts and rights
frontend/                  the pages, one folder each, plain HTML and JavaScript
db/                        database rules, their tests and sample data
prompts/                   the instructions for Gemini
```

## Known limits

- The rules for the next lesson were never tested with real students.
- The quality of AI-written lessons was not measured. A teacher must read them.
- The accuracy of the material model is not recorded in this repo.
- This is a demo: anyone can register as a teacher, and a teacher can read the next-lesson suggestions of any student.
- The Gemini library in use is the older one, which Google has replaced.

## License

[AGPL-3.0](LICENSE). A group project by the ReSTEM AI team.
