"""Alert engine tests with fake time. Run: python -m pytest backend -q"""
from alerts import AlertEngine


def vit(**kw):
    v = dict(hr=72, spo2=98, temp_c=33.0, battery_pct=80, battery_mv=3950, contact=True,
             settling=False, moving=False, charging=False)
    v.update(kw)
    return v


def feed(e, seconds, start=0, **kw):
    for t in range(start, start + seconds):
        e.on_vitals(vit(**kw), float(t))
    return start + seconds


def keys(e):
    return set(e.active)


def test_normal_no_alerts():
    e = AlertEngine()
    feed(e, 300)
    assert keys(e) == set()


def test_hr_critical_needs_10s():
    e = AlertEngine()
    feed(e, 10, hr=170)               # t = 0..9 -> 9 s elapsed
    assert "hr_critical" not in keys(e)
    feed(e, 1, start=10, hr=170)      # t = 10 -> 10 s
    assert "hr_critical" in keys(e)


def test_hr_warning_needs_90s_then_escalates():
    e = AlertEngine()
    t = feed(e, 91, hr=135)
    assert keys(e) == {"hr_warning"}
    feed(e, 11, start=t, hr=165)
    assert keys(e) == {"hr_critical"}   # warning replaced by critical


def test_deescalates_back_to_warning():
    e = AlertEngine()
    t = feed(e, 11, hr=165)             # critical; 165 also counts toward the warning timer
    t = feed(e, 85, start=t, hr=140)    # critical clears, warning timer keeps running
    assert keys(e) == {"hr_warning"}


def test_moving_blocks_hr_alerts():
    e = AlertEngine()
    feed(e, 60, hr=170, moving=True)
    assert keys(e) == set()


def test_bad_signal_resets_timer():
    e = AlertEngine()
    t = feed(e, 8, spo2=80)
    t = feed(e, 1, start=t, spo2=80, contact=False)
    t = feed(e, 8, start=t, spo2=80)
    assert "spo2_critical" not in keys(e)
    feed(e, 3, start=t, spo2=80)
    assert "spo2_critical" in keys(e)


def test_spo2_warning_band_and_recovery():
    e = AlertEngine()
    t = feed(e, 61, spo2=90)
    assert keys(e) == {"spo2_warning"}
    feed(e, 1, start=t, spo2=97)
    assert keys(e) == set()


def test_temp_needs_3_min():
    e = AlertEngine()
    t = feed(e, 179, temp_c=38.2)
    assert keys(e) == set()
    feed(e, 2, start=t, temp_c=38.2)
    assert keys(e) == {"temp_warning"}


def test_no_contact_warning():
    e = AlertEngine()
    feed(e, 31, contact=False, hr=None, spo2=None)
    assert keys(e) == {"poor_signal"}


def test_fall_stays_until_ack():
    e = AlertEngine()
    e.on_event({"type": "fall", "peak_g": 3.4}, 5.0)
    feed(e, 60, start=6)
    assert "fall" in keys(e)
    assert e.ack("fall", 70.0)
    assert "fall" not in keys(e)


def test_offline_and_back():
    e = AlertEngine()
    feed(e, 5)
    e.tick(4 + 24)
    assert "offline" not in keys(e)
    e.tick(4 + 25)
    assert "offline" in keys(e)
    e.on_vitals(vit(), 40.0)
    assert "offline" not in keys(e)


def test_ack_warning_keeps_it_listed():
    e = AlertEngine()
    feed(e, 31, contact=False, hr=None, spo2=None)
    e.ack("poor_signal", 40.0)
    assert e.active["poor_signal"].acked


def test_no_pulse_warning_then_critical():
    e = AlertEngine()
    t = feed(e, 14, hr=None, spo2=None)
    assert keys(e) == set()
    t = feed(e, 2, start=t, hr=None, spo2=None)        # 15 s -> warning
    assert keys(e) == {"no_pulse_warning"}
    feed(e, 25, start=t, hr=None, spo2=None)           # 40 s -> critical replaces warning
    assert keys(e) == {"no_pulse_critical"}


def test_no_pulse_clears_when_pulse_returns():
    e = AlertEngine()
    t = feed(e, 20, hr=None, spo2=None)
    assert "no_pulse_warning" in keys(e)
    feed(e, 1, start=t, hr=75)
    assert keys(e) == set()


def test_no_pulse_not_judged_while_moving_or_settling_or_no_contact():
    e = AlertEngine()
    t = feed(e, 60, hr=None, spo2=None, moving=True)
    t = feed(e, 60, start=t, hr=None, spo2=None, settling=True)
    assert keys(e) == set()
    feed(e, 60, start=t, hr=None, spo2=None, contact=False)
    assert keys(e) == {"poor_signal"}                  # band off is the signal rule, not no-pulse


def test_log_called():
    log = []
    e = AlertEngine(lambda action, a, now, note: log.append((action, a.key, note)))
    feed(e, 11, hr=170)
    feed(e, 1, start=11, hr=80)
    assert log == [("raised", "hr_critical", ""), ("resolved", "hr_critical", "back to normal")]
