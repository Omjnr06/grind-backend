"""[ops] alerts to Junior's ntfy topic: failed runs, broken sources, shadow mismatches.

Muted (printed, not pushed) while today < OPS_MUTE_UNTIL (YYYY-MM-DD), e.g. during exams.
"""
import datetime
import os
import sys
import urllib.request


def muted(today=None):
    until = (os.environ.get("OPS_MUTE_UNTIL") or "").strip()
    if not until:
        return False
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    return today < datetime.date.fromisoformat(until)


def alert(message, title="grind-backend"):
    print(f"[ops] {title}: {message}")
    topic = (os.environ.get("NTFY_TOPIC") or "").strip()
    if not topic:
        print("[ops] NTFY_TOPIC not set; not pushed")
        return False
    if muted():
        print(f"[ops] muted until {os.environ['OPS_MUTE_UNTIL']}; not pushed")
        return False
    req = urllib.request.Request(
        f"https://ntfy.sh/{topic}", data=message.encode("utf-8"), method="POST",
        headers={"Title": f"[ops] {title}", "Priority": "3", "Tags": "wrench"})
    try:
        urllib.request.urlopen(req, timeout=20)
        return True
    except Exception as e:
        print(f"[ops] push failed: {e}")
        return False


def source_health(counts, previous, errors):
    """Problems worth an alert: a source that errored, returned 0, or dropped >50%."""
    problems = [f"{s} failed: {e[:120]}" for s, e in sorted(errors.items())]
    for s, n in sorted(counts.items()):
        before = (previous or {}).get(s)
        if n == 0:
            problems.append(f"{s} returned 0 postings")
        elif before and n < before * 0.5:
            problems.append(f"{s} dropped from {before} to {n} postings")
    return problems


if __name__ == "__main__":
    alert(" ".join(sys.argv[1:]) or "(no message)")
