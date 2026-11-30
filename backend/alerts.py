"""Alert engine. Runs on the backend, not the wristband. Thresholds come from the proposal.

Safeguards:
- Signal quality: HR/SpO2 rules only judge readings with skin contact, past the settling
  time, and while the wearer is not moving (motion-aware filtering). Otherwise the timer resets.
- Persistence timers: a condition must hold for hold_s before an alert is raised.
- Escalation: a critical alert replaces the warning of the same group (hr, spo2, pulse).
"""
from dataclasses import dataclass, asdict
from typing import Callable, Optional

OFFLINE_S = 25          # proposal: device offline >= 20-30 s


@dataclass
class Rule:
    key: str
    group: str
    level: str                                   # "warning" or "critical"
    hold_s: float
    check: Callable[[dict], Optional[bool]]      # True abnormal, False normal, None can't judge
    message: Callable[[dict], str]


def good_signal(v: dict) -> bool:
    return bool(v.get("contact")) and not v.get("settling") and not v.get("moving")


def _judge(v, field, test):
    if not good_signal(v) or v.get(field) is None:
        return None
    return test(v[field])


def _temp(v):
    if not v.get("contact") or v.get("temp_c") is None:
        return None
    return v["temp_c"] >= 38.0


def _no_pulse(v):
    # Skin contact, settled, wearer still, but the firmware found no clean pulse.
    # Could be a sensor placement problem OR a real loss of pulse, so it starts as a warning
    # and escalates. Motion or no contact = can't judge (other rules cover those).
    if not good_signal(v):
        return None
    return v.get("hr") is None


def _battery(v):
    if not v.get("battery_mv"):
        return None
    return v["battery_pct"] < 20 and not v.get("charging")


RULES = [
    Rule("hr_critical", "hr", "critical", 10,
         lambda v: _judge(v, "hr", lambda h: h < 35 or h > 160),
         lambda v: f"Heart rate {v['hr']} bpm for 10 s (critical: below 35 or above 160)"),
    Rule("hr_warning", "hr", "warning", 90,
         lambda v: _judge(v, "hr", lambda h: h < 45 or h > 130),
         lambda v: f"Heart rate {v['hr']} bpm for 90 s (below 45 or above 130)"),
    Rule("spo2_critical", "spo2", "critical", 10,
         lambda v: _judge(v, "spo2", lambda s: s < 85),
         lambda v: f"SpO2 {v['spo2']} % for 10 s (critical: below 85)"),
    Rule("spo2_warning", "spo2", "warning", 60,
         lambda v: _judge(v, "spo2", lambda s: s <= 92),
         lambda v: f"SpO2 {v['spo2']} % for 60 s (92 or below)"),
    # Not in the proposal: added 2026-11-12 so a lost pulse is not only a "signal" warning.
    Rule("no_pulse_critical", "pulse", "critical", 40, _no_pulse,
         lambda v: "No pulse found for 40 s with skin contact and no motion. Check the patient now"),
    Rule("no_pulse_warning", "pulse", "warning", 15, _no_pulse,
         lambda v: "No pulse found for 15 s with skin contact. Check the patient and the band"),
    Rule("temp_warning", "temp", "warning", 180, _temp,
         lambda v: f"Skin temperature {v['temp_c']:.1f} C for 3 min (38.0 or above)"),
    Rule("battery_low", "battery", "warning", 30, _battery,
         lambda v: f"Battery low ({v['battery_pct']} %)"),
    Rule("poor_signal", "signal", "warning", 30,
         lambda v: not v.get("contact"),
         lambda v: "No skin contact for 30 s (wristband loose or not worn)"),
]


@dataclass
class Alert:
    key: str
    group: str
    level: str
    message: str
    started: float      # when the condition began
    raised: float       # when the alert fired
    acked: bool = False

    def to_dict(self):
        return asdict(self)


class AlertEngine:
    """Feed it vitals/events with a timestamp. Calls log(action, alert, now, note) on changes."""

    def __init__(self, log=lambda *a: None):
        self.log = log
        self.since: dict[str, float] = {}
        self.active: dict[str, Alert] = {}
        self.last_seen: Optional[float] = None

    # ----- inputs -----
    def on_vitals(self, v: dict, now: float):
        self.last_seen = now
        if "offline" in self.active:
            self._resolve("offline", now, "device back online")

        for r in RULES:
            res = r.check(v)
            if res is None:
                self.since.pop(r.key, None)          # can't judge: restart the timer
                continue
            if not res:
                self.since.pop(r.key, None)
                if r.key in self.active:
                    self._resolve(r.key, now, "back to normal")
                continue
            start = self.since.setdefault(r.key, now)
            if now - start < r.hold_s or r.key in self.active:
                continue
            if r.level == "warning" and self._critical_in(r.group):
                continue                             # already escalated
            self._raise(Alert(r.key, r.group, r.level, r.message(v), start, now))
            if r.level == "critical":
                for k, a in list(self.active.items()):
                    if a.group == r.group and a.level == "warning":
                        self._resolve(k, now, "escalated to critical")

    def on_event(self, ev: dict, now: float):
        self.last_seen = now
        if ev.get("type") == "fall":
            msg = f"Fall detected (impact {ev.get('peak_g', 0):.1f} g)"
            if "fall" in self.active:                # another fall before ack: refresh it
                a = self.active["fall"]
                a.message, a.raised, a.acked = msg, now, False
                self.log("raised", a, now, "repeat fall")
            else:
                self._raise(Alert("fall", "fall", "critical", msg, now, now))

    def tick(self, now: float):
        if self.last_seen is not None and now - self.last_seen >= OFFLINE_S \
                and "offline" not in self.active:
            self._raise(Alert("offline", "device", "critical",
                              f"No data from wristband for {OFFLINE_S} s",
                              self.last_seen, now))

    def end_all(self, now: float, note: str):
        """Close every active alert and pending timer (used when the patient is discharged)."""
        for key in list(self.active):
            self._resolve(key, now, note)
        self.since.clear()

    def ack(self, key: str, now: float, by: str = "") -> bool:
        a = self.active.get(key)
        if a is None:
            return False
        who = f" by {by}" if by else ""
        if key == "fall":                            # a fall stays until someone acknowledges it
            self._resolve(key, now, "acknowledged" + who)
        else:
            a.acked = True
            self.log("acked", a, now, who.strip())
        return True

    # ----- helpers -----
    def _critical_in(self, group):
        return any(a.group == group and a.level == "critical" for a in self.active.values())

    def _raise(self, a: Alert):
        self.active[a.key] = a
        self.log("raised", a, a.raised, "")

    def _resolve(self, key, now, note):
        a = self.active.pop(key)
        self.log("resolved", a, now, note)

    def active_list(self):
        order = {"critical": 0, "warning": 1}
        return sorted((a.to_dict() for a in self.active.values()),
                      key=lambda a: (order[a["level"]], -a["raised"]))
