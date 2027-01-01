"""Nạp seed vào Firebase THẬT (không phải emulator) — CỘNG THÊM, KHÔNG XOÁ.

Khác ``emulator_seed.py`` ở ba điểm, và cả ba đều có chủ đích:

  1. KHÔNG gọi ``reset_emulator_data()``. Hàm đó xoá sạch 27 collection, kể cả
     ``users``/``progress``/``attempts``/``events`` — trên project thật đó là
     mất dữ liệu người dùng, không hoàn tác được. Seed ở đây chỉ ``set()`` đè
     đúng những document có id cố định của bộ seed.
  2. Khởi tạo Admin SDK qua ``backend.shared.firestore_client.ensure_firebase_app()``
     — cùng một đường credentials mà backend dùng lúc chạy, nên nếu seed ghi
     được thì backend cũng đọc được (không có chuyện lệch project).
  3. Bỏ qua fixture E2E (``seed_test_users``/``seed_test_curriculum``/
     ``seed_test_lectures``/``seed_test_progress``) — đó là dữ liệu dựng cho
     test chạy, không thuộc về project thật.

Chốt an toàn: script TỪ CHỐI chạy khi ``DEMO_MODE=true`` hoặc khi còn trỏ
emulator — hai trường hợp đó "seed lên Firebase" là sai đối tượng.

Chạy:
    SEED_PASSWORD=... python db/seed/prod_seed.py   # nội dung + 5 vai + lớp TRQK5Y
    python db/seed/prod_seed.py --skip-auth     # chỉ nội dung Firestore
    python db/seed/prod_seed.py --skip-profiles # bỏ 20 hồ sơ mẫu learner_profiles
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys

MIN_SEED_PASSWORD_LENGTH = 12
SEED_DIR = os.path.dirname(os.path.abspath(__file__))
_REPO_ROOT = os.path.dirname(os.path.dirname(SEED_DIR))
for _p in (_REPO_ROOT, SEED_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _load_emulator_seed():
    """Nạp emulator_seed.py theo đường dẫn để tái dùng các hàm seed_*.

    Import theo path chứ không theo tên package: db/seed không phải package
    (không có __init__.py), nên ``import emulator_seed`` chỉ chạy khi cwd tình
    cờ đúng chỗ.
    """
    spec = importlib.util.spec_from_file_location(
        "emulator_seed", os.path.join(SEED_DIR, "emulator_seed.py")
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["emulator_seed"] = module
    spec.loader.exec_module(module)
    return module


def _assert_targeting_real_firebase() -> None:
    """Dừng sớm nếu cấu hình đang trỏ demo/emulator thay vì project thật."""
    from backend.shared.config import settings

    if settings.demo_mode:
        raise SystemExit(
            "❌ DEMO_MODE=true — DemoFirestore là in-memory, seed sẽ bay mất khi "
            "tiến trình kết thúc. Đặt DEMO_MODE=false trong .env rồi chạy lại."
        )
    if settings.use_emulator or os.getenv("FIRESTORE_EMULATOR_HOST"):
        raise SystemExit(
            "❌ Đang trỏ Firebase emulator (FIREBASE_USE_EMULATOR / "
            "FIRESTORE_EMULATOR_HOST). Muốn seed emulator thì dùng "
            "db/seed/emulator_seed.py."
        )
    if not str(settings.firebase_project_id or "").strip():
        raise SystemExit("❌ Thiếu FIREBASE_PROJECT_ID.")


def _require_own_password() -> None:
    """Stop unless SEED_PASSWORD holds a private value of reasonable length.

    The accounts made here include an admin, and the default password is in
    this public repository.
    """
    password = os.environ.get("SEED_PASSWORD", "")
    if len(password) < MIN_SEED_PASSWORD_LENGTH or password == "demo-password":
        raise SystemExit(
            "❌ Đặt SEED_PASSWORD (ít nhất "
            f"{MIN_SEED_PASSWORD_LENGTH} ký tự) trước khi tạo tài khoản, "
            "hoặc dùng --skip-auth."
        )


def _seed_demo_access(es) -> tuple[dict[str, str], dict[str, str]]:
    """Seed deterministic role identities, profiles, and the demo classroom."""
    uids = es.seed_demo_users()
    es.seed_demo_user_docs(uids)
    demo_class = es.seed_demo_class(uids)
    return uids, demo_class


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-auth",
        action="store_true",
        help="Không tạo 5 tài khoản ReSTEM AI + custom claim role trên Firebase Auth.",
    )
    parser.add_argument(
        "--skip-profiles",
        action="store_true",
        help="Không nạp 20 hồ sơ learner_profiles mẫu (dữ liệu dựng để demo rule engine).",
    )
    args = parser.parse_args()

    _assert_targeting_real_firebase()
    if not args.skip_auth:
        _require_own_password()

    from backend.shared.config import settings
    from backend.shared.firestore_client import ensure_firebase_app

    ensure_firebase_app()
    print(f"🌍 Seeding Firebase THẬT — project={settings.firebase_project_id}")
    print("   (cộng thêm/đè theo id, KHÔNG xoá collection nào)\n")

    es = _load_emulator_seed()
    result: dict[str, object] = {"project_id": settings.firebase_project_id}

    if args.skip_auth:
        print("  ⏭  Bỏ qua tài khoản Auth (--skip-auth)")
    else:
        uids, demo_class = _seed_demo_access(es)
        print(f"  ✓ {len(uids)} tài khoản ReSTEM AI + custom claim role (mật khẩu seed dùng chung)")
        result["demo_uids"] = uids

        print(
            f"  ✓ Lớp demo '{demo_class['code']}' "
            f"(id={demo_class['id']}, giáo viên teacher1@example.com)"
        )
        result["demo_class"] = demo_class

    course_counts = es.seed_course_nhap_mon_lap_trinh()
    print(
        f"  ✓ Khóa 'Nhập môn lập trình': {course_counts['courses']} course "
        f"+ {course_counts['lessons']} lessons (published)"
    )
    result["course_counts"] = course_counts

    content_counts = es.seed_content_items()
    print(
        f"  ✓ content_items: {content_counts['items']} item published "
        f"+ {content_counts['answer_keys']} answer_keys"
    )
    result["content_counts"] = content_counts

    from seed_frontend_curriculum import seed_frontend_curriculum

    frontend_counts = seed_frontend_curriculum()
    print(
        f"  ✓ Giáo trình frontend: {frontend_counts['courses']} course "
        f"+ {frontend_counts['lessons']} lessons "
        f"+ {frontend_counts['content_items']} items "
        f"+ {frontend_counts['answer_keys']} answer_keys"
    )
    result["frontend_counts"] = frontend_counts

    placement_counts = es.seed_placement_bank_collections()
    print(
        f"  ✓ placement_bank: {placement_counts['questions']} câu "
        f"+ {placement_counts['answer_keys']} answer_keys"
    )
    result["placement_counts"] = placement_counts

    n_rules = es.seed_rules_config()
    print(f"  ✓ rules_config: {n_rules} rule R0–R12")
    result["n_rules"] = n_rules

    if args.skip_profiles:
        print("  ⏭  Bỏ qua learner_profiles mẫu (--skip-profiles)")
    else:
        profile_counts = es.seed_learner_profiles()
        print(
            f"  ✓ learner_profiles: {profile_counts['profiles']} hồ sơ mẫu "
            f"+ {profile_counts['events']} events"
        )
        result["profile_counts"] = profile_counts

    stem_counts = es.seed_stem_projects()
    print(
        f"  ✓ stem_projects: {stem_counts['projects']} dự án "
        f"({stem_counts['materials']} vật liệu)"
    )
    result["stem_counts"] = stem_counts

    n_praise = es.seed_stem_praise_templates()
    print(f"  ✓ praise_template: {n_praise} lời khen mẫu (published)")
    result["n_praise"] = n_praise

    print("\n✅ Seed Firebase thật xong.")
    print(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
