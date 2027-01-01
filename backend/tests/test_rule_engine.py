"""TDD rule_engine R0–R12 + QUIZ_NEXT/QUIZ_STD — data-driven từ rules_config.

Hợp đồng (specs/p2-personalization/spec.md + specs/refs/rules-r0-r12.md):
- Xét theo priority tăng dần, first-match; R0 override còn hạn đứng đầu;
  R7b/R12 xét TRƯỚC R11; R11 luôn là fallback cuối.
- Mỗi ruleId một evaluator cố định; MỌI ngưỡng/cửa sổ/bật-tắt/thứ tự từ config.
- content_gap: cần biến thể thiếu trong Bank → biến thể gần nhất + cờ.
- CHỈ chọn content status=='published' trong lessons đã mở (mọi prerequisite
  đạt mastery ≥ 0.6 trên các skill của prerequisite).
- Engine nhận now từ ctx (D9) — không đọc đồng hồ hệ thống.
- Dữ liệu bẩn/rỗng → luôn có kết quả (R11), không exception.
"""
from __future__ import annotations

import copy
from datetime import datetime, timedelta


from backend.reco import constants as C
from backend.reco import service as reco_service
from backend.shared.demo_firestore import DemoFirestore
from backend.reco.rule_engine import evaluate, unlocked_lesson_ids

NOW = "2026-07-18T10:00:00+00:00"
_NOW_DT = datetime.fromisoformat(NOW)


def _ago(**kw) -> str:
    return (_NOW_DT - timedelta(**kw)).isoformat()


LESSONS = [
    {"id": "les_a", "course_id": "c1", "title_vi": "Vòng lặp", "order": 10,
     "kind": "lesson", "concept_tags": ["vong_lap"], "prerequisites": [],
     "est_minutes": 30, "status": "published"},
    {"id": "les_b", "course_id": "c1", "title_vi": "Hàm", "order": 20,
     "kind": "lesson", "concept_tags": ["ham"], "prerequisites": ["les_a"],
     "est_minutes": 30, "status": "published"},
    {"id": "les_nhap", "course_id": "c1", "title_vi": "Bản nháp", "order": 1,
     "kind": "lesson", "concept_tags": ["bien_so"], "prerequisites": [],
     "est_minutes": 10, "status": "draft"},
]


def _item(item_id, lesson, typ, diff, skills, *, status="published", est=10, payload=None):
    return {
        "id": item_id, "lesson_id": lesson, "type": typ,
        "variant": {"difficulty": diff}, "skill": list(skills),
        "est_minutes": est, "status": status, "payload": payload or {},
    }


BANK = [
    _item("it_video_vl_cc", "les_a", "video", "cung_co", ["vong_lap"], est=2),
    _item("it_ex_vl_cc", "les_a", "exercise", "cung_co", ["vong_lap"], est=8),
    _item("it_ex_vl_ch", "les_a", "exercise", "chuan", ["vong_lap"], est=10),
    _item("it_quiz_vl_ch", "les_a", "quiz", "chuan", ["vong_lap"], est=5),
    _item("it_video_vl_ch", "les_a", "video", "chuan", ["vong_lap"], est=6),
    _item("it_slide_vl_ch", "les_a", "slide", "chuan", ["vong_lap"], est=6),
    _item("it_ex_vl_tt", "les_a", "exercise", "thu_thach", ["vong_lap"], est=15),
    _item("it_ex_ham_ch", "les_b", "exercise", "chuan", ["ham"], est=10),
    _item("it_bridge", "les_a", "exercise", "chuan", ["vong_lap"],
          payload={"cau_noi": True}),
    _item("it_stem_link", "les_a", "slide", "chuan", ["vong_lap"],
          payload={"stem_linked": True}),
    _item("it_draft", "les_a", "exercise", "cung_co", ["vong_lap"], status="draft"),
]

PUBLISHED_IDS = {i["id"] for i in BANK if i["status"] == "published"}


def make_ctx(*, profile=None, events=None, trigger=None, overrides=None,
             bank=BANK, lessons=LESSONS, config=None, recent_logs=None,
             now=NOW, extra_inputs=None):
    base_profile = {
        "mastery": {"vong_lap": 0.5},
        "n_obs": {"vong_lap": 8},
        "last_active_at": _ago(hours=1),
        "pref_format": "video",
        "streak_days": 2,
        "completed_lessons": [],
    }
    if profile is not None:
        base_profile = profile
    return {
        "profile": base_profile,
        "events": events or [],
        "trigger_event": trigger,
        "overrides": overrides or [],
        "content_bank": bank,
        "lessons": lessons,
        "rules_config": config,
        "recent_logs": recent_logs or [],
        "now": now,
        "extra_inputs": extra_inputs or {},
    }


def _ev(typ, at, payload=None):
    return {"student_uid": "hs1", "type": typ, "at": at, "payload": payload or {}}


def _assert_published_or_none(result):
    assert result.content_id is None or result.content_id in PUBLISHED_IDS


# ── unlock DAG ───────────────────────────────────────────────────────────────


def test_unlock_khong_prerequisite_luon_mo_va_draft_lesson_bi_loai():
    ids = unlocked_lesson_ids({"mastery": {}}, LESSONS)
    assert "les_a" in ids
    assert "les_nhap" not in ids  # lesson draft không bao giờ mở


def test_unlock_can_moi_prerequisite_dat_06():
    assert "les_b" not in unlocked_lesson_ids({"mastery": {"vong_lap": 0.59}}, LESSONS)
    assert "les_b" in unlocked_lesson_ids({"mastery": {"vong_lap": 0.6}}, LESSONS)


def test_unlock_prerequisite_khong_co_tag_phai_cho_hoan_thanh():
    lessons = [
        {"id": "generated_1", "status": "published", "concept_tags": [],
         "prerequisites": []},
        {"id": "generated_2", "status": "published", "concept_tags": [],
         "prerequisites": ["generated_1"]},
    ]
    assert unlocked_lesson_ids({}, lessons) == {"generated_1"}
    assert unlocked_lesson_ids(
        {"completed_lessons": ["generated_1"]}, lessons
    ) == {"generated_1", "generated_2"}


def test_lesson_done_event_does_not_grant_completed_lesson_access():
    db = DemoFirestore(seed={})
    reco_service.record_event(
        db, student_uid="hs1", event_type="lesson_done",
        payload={"lesson_id": "generated_1"}, run_engine=False,
    )
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert "completed_lessons" not in profile

    # Legacy event shapes likewise remain analytics only, never access grants.
    reco_service.record_event(
        db, student_uid="hs1", event_type="lesson_done",
        payload={"node_id": "generated_1"}, run_engine=False,
    )
    profile = db.collection("learner_profiles").document("hs1").get().to_dict()
    assert "completed_lessons" not in profile


# ── R0 — giáo viên override ──────────────────────────────────────────────────


def test_r0_override_con_han_dung_dau():
    ctx = make_ctx(overrides=[{
        "student_uid": "hs1", "teacher_uid": "gv1", "content_id": "it_ex_vl_ch",
        "until": _ago(days=-2), "reason_vi": "Cô muốn em ôn lại", "at": _ago(days=1),
    }])
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R0
    assert r.content_id == "it_ex_vl_ch"
    assert r.teacher_override is not None
    assert r.teacher_override["teacher_uid"] == "gv1"


def test_r0_override_het_han_khong_kich_hoat():
    ctx = make_ctx(overrides=[{
        "student_uid": "hs1", "teacher_uid": "gv1", "content_id": "it_ex_vl_ch",
        "until": _ago(hours=1), "at": _ago(days=8),
    }])
    assert evaluate(ctx).rule_fired != C.RULE_R0


def test_r0_override_tro_content_chua_published_bo_qua():
    ctx = make_ctx(overrides=[{
        "student_uid": "hs1", "teacher_uid": "gv1", "content_id": "it_draft",
        "until": _ago(days=-2), "at": _ago(days=1),
    }])
    r = evaluate(ctx)
    assert r.rule_fired != C.RULE_R0
    _assert_published_or_none(r)


# ── R1 — mastery thấp ────────────────────────────────────────────────────────


def _profile_yeu(n_obs=8):
    return {"mastery": {"vong_lap": 0.3}, "n_obs": {"vong_lap": n_obs},
            "last_active_at": _ago(hours=1), "pref_format": "video",
            "completed_lessons": []}


def test_r1_kich_hoat_chon_bien_the_cung_co_dung_skill():
    ctx = make_ctx(profile=_profile_yeu(),
                   trigger=_ev("quiz_result", NOW, {"skill": "vong_lap", "n_correct": 1, "n_total": 4}))
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R1
    assert r.skill == "vong_lap"
    assert r.content_id == "it_ex_vl_cc"  # exercise 🟢 ưu tiên trước video
    assert r.variant == "🟢 củng cố"
    assert r.content_gap is False
    assert "vòng lặp" in r.reason_vi


def test_r1_gate_n_obs_duoi_6_khong_kich_hoat():
    ctx = make_ctx(profile=_profile_yeu(n_obs=5),
                   trigger=_ev("quiz_result", NOW, {"skill": "vong_lap", "n_correct": 1, "n_total": 4}))
    assert evaluate(ctx).rule_fired != C.RULE_R1


def test_r1_nguong_doc_tu_config():
    cfg = copy.deepcopy(C.DEFAULT_RULES_CONFIG)
    cfg[C.RULE_R1]["params"]["mastery_max"] = 0.25  # admin hạ ngưỡng
    ctx = make_ctx(profile=_profile_yeu(), config=cfg)
    assert evaluate(ctx).rule_fired != C.RULE_R1


def test_r1_khong_lap_lai_trong_buoi_khi_da_log_r1_cung_skill():
    ctx = make_ctx(
        profile=_profile_yeu(),
        recent_logs=[{"rule_fired": C.RULE_R1, "timestamp": _ago(minutes=20),
                      "inputs": {"skill": "vong_lap"}, "student_id": "hs1"}],
    )
    assert evaluate(ctx).rule_fired != C.RULE_R1


# ── R2 — sai liên tiếp cùng skill trong buổi ─────────────────────────────────


def _wrong_ex(at):
    return _ev("exercise_result", at, {"skill": "vong_lap", "correct": False,
                                       "difficulty": "cung_co", "content_id": "it_ex_vl_cc"})


def test_r2_sai_2_lan_doi_hinh_thuc_sang_video():
    events = [_wrong_ex(_ago(minutes=15)), _wrong_ex(_ago(minutes=5))]
    ctx = make_ctx(profile=_profile_yeu(), events=events, trigger=events[-1])
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R2
    assert r.content_id == "it_video_vl_cc"  # video, KHÔNG giao thêm bài tập cùng dạng
    assert "vòng lặp" in r.reason_vi


def test_r2_uu_tien_truoc_r1_khi_ca_hai_cung_khop():
    # mastery thấp + 2 lần sai → phải đổi hình thức (R2), không giao thêm bài (R1)
    events = [_wrong_ex(_ago(minutes=15)), _wrong_ex(_ago(minutes=5))]
    ctx = make_ctx(profile=_profile_yeu(), events=events, trigger=events[-1])
    assert evaluate(ctx).rule_fired == C.RULE_R2


def test_r2_thanh_cong_sau_do_reset_chuoi_sai():
    events = [
        _wrong_ex(_ago(minutes=30)), _wrong_ex(_ago(minutes=20)),
        _ev("quiz_result", _ago(minutes=5), {"skill": "vong_lap", "n_correct": 3, "n_total": 4}),
    ]
    ctx = make_ctx(events=events)
    assert evaluate(ctx).rule_fired != C.RULE_R2


def test_r2_sai_ngoai_cua_so_buoi_khong_tinh():
    events = [_wrong_ex(_ago(hours=6)), _wrong_ex(_ago(hours=5))]
    ctx = make_ctx(events=events)
    assert evaluate(ctx).rule_fired != C.RULE_R2


# ── R3 — học vượt ────────────────────────────────────────────────────────────


def _profile_gioi():
    return {"mastery": {"vong_lap": 0.9}, "n_obs": {"vong_lap": 12},
            "last_active_at": _ago(hours=1), "pref_format": "video",
            "pace_sec_per_unit": 40, "completed_lessons": []}


def _quiz_nhanh(skill="vong_lap"):
    return _ev("quiz_result", NOW, {
        "skill": skill, "n_correct": 4, "n_total": 4,
        "avg_time_per_q_sec": 38, "standard_time_per_q_sec": 90,
    })


def test_r3_mastery_cao_toc_do_nhanh_mo_thu_thach():
    ctx = make_ctx(profile=_profile_gioi(), trigger=_quiz_nhanh())
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R3
    assert r.content_id == "it_ex_vl_tt"
    assert r.variant == "🔴 thử thách"


def test_r3_chi_xet_khi_trigger_la_quiz():
    ctx = make_ctx(profile=_profile_gioi(),
                   trigger=_ev("code_submit", NOW, {"skill": "vong_lap", "score": 1.0}))
    assert evaluate(ctx).rule_fired != C.RULE_R3


def test_r3_gate_n_obs_duoi_6():
    profile = _profile_gioi()
    profile["n_obs"]["vong_lap"] = 5
    ctx = make_ctx(profile=profile, trigger=_quiz_nhanh())
    assert evaluate(ctx).rule_fired != C.RULE_R3


# ── R4 — đúng hết nhưng chậm ─────────────────────────────────────────────────


def test_r4_dung_het_nhung_cham_giu_chuan():
    trigger = _ev("quiz_result", NOW, {
        "skill": "vong_lap", "n_correct": 4, "n_total": 4,
        "avg_time_per_q_sec": 200, "standard_time_per_q_sec": 90,
    })
    r = evaluate(make_ctx(trigger=trigger))
    assert r.rule_fired == C.RULE_R4
    assert r.variant == "🟡 chuẩn"  # KHÔNG đẩy lên 🔴


def test_r4_khong_cham_thi_khong_kich_hoat():
    trigger = _ev("quiz_result", NOW, {
        "skill": "vong_lap", "n_correct": 4, "n_total": 4,
        "avg_time_per_q_sec": 60, "standard_time_per_q_sec": 90,
    })
    r = evaluate(make_ctx(trigger=trigger))
    assert r.rule_fired != C.RULE_R4
    assert r.rule_fired == C.RULE_QUIZ_NEXT  # ≥80% → NEXT


# ── R5 — bỏ ngang 2 lần liên tiếp ────────────────────────────────────────────


def test_r5_bo_ngang_2_lan_moi_bang_ban_ngan_nhat():
    events = [_ev("lesson_abandon", _ago(hours=2), {"lesson_id": "les_a"}),
              _ev("lesson_abandon", _ago(hours=1), {"lesson_id": "les_a"})]
    r = evaluate(make_ctx(events=events))
    assert r.rule_fired == C.RULE_R5
    assert r.content_id == "it_video_vl_cc"  # video 2 phút — ngắn nhất trong Bank


def test_r5_hoan_thanh_bai_o_giua_reset_chuoi_bo_ngang():
    events = [_ev("lesson_abandon", _ago(hours=3)),
              _ev("lesson_done", _ago(hours=2), {"lesson_id": "les_a"}),
              _ev("lesson_abandon", _ago(hours=1))]
    assert evaluate(make_ctx(events=events)).rule_fired != C.RULE_R5


# ── R6 — vắng 3 ngày ─────────────────────────────────────────────────────────


def _profile_vang(days):
    return {"mastery": {"vong_lap": 0.65}, "n_obs": {"vong_lap": 10},
            "last_active_at": _ago(days=days), "streak_days": 21,
            "pref_format": "video", "completed_lessons": []}


def test_r6_vang_3_ngay_nhiem_vu_de_thang_co_cam():
    r = evaluate(make_ctx(profile=_profile_vang(3)))
    assert r.rule_fired == C.RULE_R6
    assert r.flag == C.FLAG_CAM
    assert r.content_id is not None
    assert "10 phút" in r.reason_vi
    assert "21" in r.reason_vi  # streak được bảo lưu


def test_r6_vang_1_ngay_khong_kich_hoat():
    assert evaluate(make_ctx(profile=_profile_vang(1))).rule_fired != C.RULE_R6


def test_r6_khong_co_du_lieu_hoat_dong_khong_kich_hoat():
    profile = {"mastery": {}, "n_obs": {}, "completed_lessons": []}
    r = evaluate(make_ctx(profile=profile))
    assert r.rule_fired == C.RULE_R11


# ── R7 — vắng 7 ngày / bỏ ngang 4 bài trong tuần ─────────────────────────────


def test_r7_vang_7_ngay_co_do_may_dung():
    r = evaluate(make_ctx(profile=_profile_vang(8)))
    assert r.rule_fired == C.RULE_R7
    assert r.flag == C.FLAG_DO
    assert r.content_id is None  # máy NGỪNG tự xử lý — GV liên hệ trực tiếp


def test_r7_bo_ngang_4_bai_trong_tuan():
    events = [_ev("lesson_abandon", _ago(days=d)) for d in (1, 2, 3, 4)]
    events += [_ev("lesson_done", _ago(hours=2))]
    r = evaluate(make_ctx(events=events))
    assert r.rule_fired == C.RULE_R7


def test_r7_chi_2_lan_bo_ngang_khong_du():
    events = [_ev("lesson_abandon", _ago(hours=2)), _ev("lesson_abandon", _ago(hours=1))]
    assert evaluate(make_ctx(events=events)).rule_fired != C.RULE_R7


# ── R7b — mô-đun đuổi kịp quá 2 tuần chưa đạt ────────────────────────────────


def _profile_duoi_kip(mastery_bien_so, started_days=15):
    return {"mastery": {"bien_so": mastery_bien_so, "dieu_kien": 0.0},
            "n_obs": {"bien_so": 5, "dieu_kien": 0},
            "catchup_started_at": _ago(days=started_days),
            "catchup_skills": ["bien_so", "dieu_kien"],
            "last_active_at": _ago(hours=20), "pref_format": "video",
            "completed_lessons": []}


def test_r7b_qua_2_tuan_mastery_nen_chua_dat():
    r = evaluate(make_ctx(profile=_profile_duoi_kip(0.3)))
    assert r.rule_fired == C.RULE_R7B
    assert r.flag == C.FLAG_DO
    assert r.content_id is None


def test_r7b_chua_du_2_tuan_khong_kich_hoat():
    r = evaluate(make_ctx(profile=_profile_duoi_kip(0.3, started_days=10)))
    assert r.rule_fired != C.RULE_R7B


def test_r7b_da_dat_nen_khong_kich_hoat():
    profile = _profile_duoi_kip(0.7)
    profile["mastery"]["dieu_kien"] = 0.65
    assert evaluate(make_ctx(profile=profile)).rule_fired != C.RULE_R7B


# ── R8 — đảo hình thức video↔slide ───────────────────────────────────────────


def test_r8_video_duoi_50_slide_tot_dao_sang_slide():
    events = [_ev("video_progress", _ago(days=d), {"completion": 0.3}) for d in (1, 2, 3)]
    events += [_ev("slide_progress", _ago(days=d), {"completion": 0.95}) for d in (1, 2)]
    events += [_ev("lesson_done", _ago(hours=1))]
    r = evaluate(make_ctx(events=events))
    assert r.rule_fired == C.RULE_R8
    assert r.content_id == "it_slide_vl_ch"


def test_r8_hoan_thanh_video_tot_khong_kich_hoat():
    events = [_ev("video_progress", _ago(days=d), {"completion": 0.9}) for d in (1, 2, 3)]
    assert evaluate(make_ctx(events=events)).rule_fired != C.RULE_R8


# ── R9 — sau thực hành STEM ──────────────────────────────────────────────────


def test_r9_stem_done_chon_bai_gan_san_pham():
    trigger = _ev("stem_done", NOW, {"skill": "vong_lap", "project": "chau_cay_tai_che"})
    r = evaluate(make_ctx(trigger=trigger))
    assert r.rule_fired == C.RULE_R9
    assert r.content_id == "it_stem_link"
    assert r.content_gap is False


def test_r9_bank_thieu_ban_gan_san_pham_dung_gan_nhat_va_co_gap():
    bank = [i for i in BANK if not i["payload"].get("stem_linked")]
    trigger = _ev("stem_done", NOW, {"skill": "vong_lap"})
    r = evaluate(make_ctx(trigger=trigger, bank=bank))
    assert r.rule_fired == C.RULE_R9
    assert r.content_gap is True
    assert r.content_id is None or r.content_id in PUBLISHED_IDS


# ── R10 — cầu nối block → Python ─────────────────────────────────────────────


def _block_ok(at):
    return _ev("code_submit", at, {"mode": "block", "passed": True,
                                   "first_try": True, "skill": "vong_lap", "score": 1.0})


def test_r10_3_bai_block_dung_ngay_lan_dau():
    events = [_block_ok(_ago(minutes=30)), _block_ok(_ago(minutes=20)), _block_ok(_ago(minutes=10))]
    ctx = make_ctx(events=events, trigger=events[-1])
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R10
    assert r.content_id == "it_bridge"


def test_r10_moi_2_bai_khong_kich_hoat():
    events = [_block_ok(_ago(minutes=20)), _block_ok(_ago(minutes=10))]
    ctx = make_ctx(events=events, trigger=events[-1])
    assert evaluate(ctx).rule_fired != C.RULE_R10


# ── R12 — đường cong quên ────────────────────────────────────────────────────


def _profile_on_dinh():
    return {"mastery": {"vong_lap": 0.7}, "n_obs": {"vong_lap": 12},
            "last_active_at": _ago(days=1), "pref_format": "video",
            "completed_lessons": []}


def test_r12_skill_dat_nhung_bo_lau_14_ngay_chen_quiz_on():
    events = [
        _ev("quiz_result", _ago(days=20), {"skill": "vong_lap", "n_correct": 4, "n_total": 4}),
        _ev("login", _ago(days=1)),
    ]
    r = evaluate(make_ctx(profile=_profile_on_dinh(), events=events))
    assert r.rule_fired == C.RULE_R12
    assert r.content_id == "it_quiz_vl_ch"  # quiz ôn từ Bank


def test_r12_moi_luyen_5_ngay_truoc_khong_kich_hoat():
    events = [
        _ev("quiz_result", _ago(days=5), {"skill": "vong_lap", "n_correct": 4, "n_total": 4}),
        _ev("login", _ago(days=1)),
    ]
    assert evaluate(make_ctx(profile=_profile_on_dinh(), events=events)).rule_fired != C.RULE_R12


# ── QUIZ_NEXT / QUIZ_STD — rẽ nhánh quiz ─────────────────────────────────────


def test_quiz_next_tren_80_sang_cum_ke():
    profile = _profile_on_dinh()
    trigger = _ev("quiz_result", NOW, {"skill": "vong_lap", "lesson_id": "les_a",
                                       "n_correct": 5, "n_total": 6})
    r = evaluate(make_ctx(profile=profile, trigger=trigger))
    assert r.rule_fired == C.RULE_QUIZ_NEXT
    assert r.content_id == "it_ex_ham_ch"  # cụm kế tiếp (les_b đã mở nhờ mastery 0.7)


def test_quiz_std_40_79_luyen_chuan_dung_skill():
    trigger = _ev("quiz_result", NOW, {"skill": "vong_lap", "lesson_id": "les_a",
                                       "n_correct": 3, "n_total": 5})
    r = evaluate(make_ctx(trigger=trigger))
    assert r.rule_fired == C.RULE_QUIZ_STD
    assert r.content_id == "it_ex_vl_ch"
    assert r.variant == "🟡 chuẩn"


# ── R11 — fallback lộ trình chuẩn ────────────────────────────────────────────


def test_r11_ho_so_trong_van_co_de_xuat_bai_dau_lo_trinh():
    r = evaluate(make_ctx(profile={}, events=[]))
    assert r.rule_fired == C.RULE_R11
    assert r.content_id in PUBLISHED_IDS
    assert r.variant == "🟡 chuẩn"
    assert r.reason_vi  # luôn có reason_vi


def test_r11_bank_rong_khong_exception_content_gap():
    r = evaluate(make_ctx(profile={}, events=[], bank=[]))
    assert r.rule_fired == C.RULE_R11
    assert r.content_id is None
    assert r.content_gap is True
    assert r.reason_vi


def test_r11_bo_qua_lesson_da_hoan_thanh():
    profile = {"mastery": {"vong_lap": 0.7}, "n_obs": {"vong_lap": 10},
               "last_active_at": _ago(hours=1), "pref_format": "video",
               "completed_lessons": ["les_a"]}
    r = evaluate(make_ctx(profile=profile))
    assert r.rule_fired == C.RULE_R11
    assert r.content_id == "it_ex_ham_ch"  # les_b — les_a đã xong và đã đạt 0.6


def test_r11_khong_de_xuat_lesson_chua_mo_khoa():
    # chỉ còn les_b có bài nhưng chưa mở (mastery 0.3) → không được rò rỉ les_b
    bank = [_item("it_ex_ham_ch", "les_b", "exercise", "chuan", ["ham"])]
    r = evaluate(make_ctx(profile=_profile_yeu(n_obs=5), bank=bank))
    assert r.rule_fired == C.RULE_R11
    assert r.content_id is None
    assert r.content_gap is True


# ── Bất biến published-only + content_gap ────────────────────────────────────


def test_khong_bao_gio_chon_content_draft_du_dung_bien_the():
    # biến thể 🟢 cần cho R1 chỉ có bản draft → dùng 🟡 gần nhất + cờ gap
    bank = [
        _item("it_draft", "les_a", "exercise", "cung_co", ["vong_lap"], status="draft"),
        _item("it_ex_vl_ch", "les_a", "exercise", "chuan", ["vong_lap"]),
    ]
    ctx = make_ctx(profile=_profile_yeu(), bank=bank)
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R1
    assert r.content_id == "it_ex_vl_ch"
    assert r.content_gap is True


# ── Rule-as-config: enabled / priority ───────────────────────────────────────


def test_rule_tat_enabled_false_bi_bo_qua():
    cfg = copy.deepcopy(C.DEFAULT_RULES_CONFIG)
    cfg[C.RULE_R1]["enabled"] = False
    r = evaluate(make_ctx(profile=_profile_yeu(), config=cfg))
    assert r.rule_fired != C.RULE_R1


def test_priority_tu_config_quyet_dinh_thu_tu():
    cfg = copy.deepcopy(C.DEFAULT_RULES_CONFIG)
    cfg[C.RULE_R11]["priority"] = -1  # admin đẩy fallback lên đầu
    r = evaluate(make_ctx(profile=_profile_yeu()))
    assert r.rule_fired == C.RULE_R1  # config mặc định: R1 thắng
    r2 = evaluate(make_ctx(profile=_profile_yeu(), config=cfg))
    assert r2.rule_fired == C.RULE_R11


def test_config_none_dung_default_noi_bo():
    r = evaluate(make_ctx(profile={}, events=[], config=None))
    assert r.rule_fired == C.RULE_R11


# ── Dữ liệu bẩn — không exception ────────────────────────────────────────────


def test_ho_so_ban_khong_exception_van_co_ket_qua():
    profile = {"mastery": {"vong_lap": "abc", "ham": None}, "n_obs": "hong",
               "last_active_at": "khong-phai-iso", "streak_days": "x",
               "completed_lessons": "sai-kieu"}
    events = [{"type": "quiz_result", "at": "not-a-date", "payload": {"skill": "vong_lap", "score": "bad"}},
              {"type": None, "payload": None}]
    r = evaluate(make_ctx(profile=profile, events=events))
    assert r.rule_fired  # luôn có rule
    _assert_published_or_none(r)
    assert r.reason_vi


def test_moi_truong_rong_hoan_toan_van_ra_r11():
    ctx = {"profile": None, "events": None, "now": NOW, "content_bank": None,
           "lessons": None, "overrides": None, "rules_config": None,
           "trigger_event": None, "recent_logs": None, "extra_inputs": None}
    r = evaluate(ctx)
    assert r.rule_fired == C.RULE_R11
    assert r.content_id is None


# ── Sửa tích hợp P2 (verify): hợp đồng với seed rules_config/profiles của C ──


def test_alias_param_ten_seed_co_hieu_luc_that():
    """Admin chỉnh ngưỡng bằng TÊN SEED (min_n_obs) phải có hiệu lực (rule-as-config)."""
    profile = {"mastery": {"vong_lap": 0.3}, "n_obs": {"vong_lap": 4},
               "last_active_at": _ago(hours=1), "pref_format": "video",
               "streak_days": 1, "completed_lessons": []}
    # min_obs mặc định 6 → n_obs=4 KHÔNG kích hoạt R1
    assert evaluate(make_ctx(profile=copy.deepcopy(profile))).rule_fired != C.RULE_R1
    # seed-name min_n_obs hạ xuống 3 → R1 phải kích hoạt
    cfg = {C.RULE_R1: {"params": {"min_n_obs": 3}}}
    assert evaluate(make_ctx(profile=copy.deepcopy(profile), config=cfg)).rule_fired == C.RULE_R1
    # tên engine tường minh luôn thắng alias
    cfg2 = {C.RULE_R1: {"params": {"min_n_obs": 3, "min_obs": 6}}}
    assert evaluate(make_ctx(profile=copy.deepcopy(profile), config=cfg2)).rule_fired != C.RULE_R1


def test_r7b_nhan_ca_skill_gaps_cua_profiles_20():
    profile = {"mastery": {"bien_so": 0.3}, "n_obs": {"bien_so": 8},
               "catchup_started_at": _ago(days=15), "skill_gaps": ["dieu_kien"],
               "last_active_at": _ago(hours=1), "streak_days": 12,
               "completed_lessons": []}
    r = evaluate(make_ctx(profile=profile))
    assert r.rule_fired == C.RULE_R7B
    assert r.flag == C.FLAG_DO


def test_template_seed_vars_ten_bai_skill_vi_duoc_render():
    """Template kiểu seed rules_config ({skill} {ten_bai}) render đủ, không lỗ hổng."""
    cfg = {C.RULE_R1: {"reason_vi_template":
                       "Em luyện thêm {skill} với bài {ten_bai} nhé."}}
    profile = {"mastery": {"vong_lap": 0.3}, "n_obs": {"vong_lap": 8},
               "last_active_at": _ago(hours=1), "pref_format": "video",
               "streak_days": 1, "completed_lessons": []}
    bank = [dict(_item("it_ex_vl_cc", "les_a", "exercise", "cung_co", ["vong_lap"]),
                 title_vi="Chia kẹo bằng vòng lặp")] + [
        i for i in BANK if i["id"] != "it_ex_vl_cc"]
    r = evaluate(make_ctx(profile=profile, bank=bank, config=cfg))
    assert r.rule_fired == C.RULE_R1
    assert "vòng lặp" in r.reason_vi  # {skill} = nhãn tiếng Việt, không phải slug
    assert "Chia kẹo bằng vòng lặp" in r.reason_vi  # {ten_bai} từ title_vi
