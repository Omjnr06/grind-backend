"""Notification gate. Phase 1 only supports NOTIFY_MODE=off: everything is decided and
logged as "would send", nothing is sent. Real delivery (web push + email) is Phase 3."""
import os

MODES = ("off",)


def mode():
    m = (os.environ.get("NOTIFY_MODE") or "off").strip().lower()
    if m not in MODES:
        raise SystemExit(f"NOTIFY_MODE={m!r} isn't available yet (Phase 1 supports: {', '.join(MODES)})")
    return m


def deliver(result, notify_mode):
    assert notify_mode == "off"
    if not result.should_notify:
        return
    if result.flood:
        print(f"[would send] flood summary: {len(result.a_new)} target / {len(result.b_new)} other")
        return
    for p in result.a_new:
        print(f"[would send] TARGET {p['company']} | {p['title']} | {p['location']}")
    for p in result.b_new:
        print(f"[would send] new {p['company']} | {p['title']} | {p['location']}")
