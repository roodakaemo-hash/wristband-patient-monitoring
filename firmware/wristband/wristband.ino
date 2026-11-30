// Wristband main firmware (XIAO nRF52840, Seeed nRF52 non-mbed core).
// Reads MAX30102 (HR/SpO2), TMP117 (skin temp), BMI270 (motion + falls), battery,
// and sends it over BLE. No delay() in loop: everything runs on millis() timers.
// Alert logic is NOT here. It runs on the backend.
//
// BLE packet formats are documented in gateway/protocol.md. Keep them in sync.

#include <Wire.h>
#include <bluefruit.h>
#include "MAX30105.h"
#include "spo2_algorithm.h"
#include <Adafruit_TMP117.h>
#include "SparkFun_BMI270_Arduino_Library.h"

// ---------- Settings ----------
#define DEVICE_NAME        "WristBand"
#define IR_FINGER_MIN      50000   // IR below this = no skin contact = bad signal
#define SETTLE_MS          8000    // ignore HR/SpO2 for this long after contact starts (tests: ~8 s noisy)
#define CONTACT_LOSS_MS    1000    // IR must stay low this long before contact counts as lost
// Stale readings: HR / SpO2 expire this long after the last good (clean) reading. Before this
// fix the median of old readings kept being sent as valid while the signal was bad (seen in the
// 2026-11-12 log: quality 0.17, HR 78 still sent), which also stopped the "no pulse" alarm.
#define READING_MAX_AGE_MS 5000
#define TEMP_PERIOD_MS     10000   // proposal: 10-30 s
#define BATT_PERIOD_MS     10000
#define VITALS_PERIOD_MS   1000    // proposal: HR/SpO2 every 1-2 s
#define IMU_PERIOD_MS      20      // 50 Hz
// Fall = impact spike, then near-stillness. Tune these with real drop tests.
#define FALL_IMPACT_G      2.5f    // |a| above this = impact
#define FALL_QUIET_START   1000    // ms after impact to start checking stillness
#define FALL_QUIET_END     3000    // ms after impact to finish checking
#define FALL_QUIET_RANGE_G 0.30f   // max-min of |a| in the quiet window must be below this
#define MOVING_MG          50      // per-second |a| std dev above this = "moving"
// Sleep mode: band not worn (no skin contact) and not moved for SLEEP_AFTER_MS. Contact WITHOUT a
// pulse never counts: that is the "no pulse" alarm case and the band must stay fully awake.
#define SLEEP_AFTER_MS     120000  // 2 min
#define SLEEP_CHECK_MS     2000    // in sleep: switch the MAX30102 on briefly this often to look for skin
#define SLEEP_VITALS_MS    5000    // in sleep: one packet every 5 s (still under the 25 s offline alarm)
#define WAKE_MOTION_MG     50      // in sleep: activity above this wakes the band (picked up)

// ---------- BLE ----------
// Custom service. Base UUID a3c8xxxx-5d2b-4c8e-9f1a-1b2c3d4e5f60
const uint8_t UUID_SVC[]    = {0x60,0x5f,0x4e,0x3d,0x2c,0x1b,0x1a,0x9f,0x8e,0x4c,0x2b,0x5d,0x00,0x00,0xc8,0xa3};
const uint8_t UUID_VITALS[] = {0x60,0x5f,0x4e,0x3d,0x2c,0x1b,0x1a,0x9f,0x8e,0x4c,0x2b,0x5d,0x01,0x00,0xc8,0xa3};
const uint8_t UUID_EVENT[]  = {0x60,0x5f,0x4e,0x3d,0x2c,0x1b,0x1a,0x9f,0x8e,0x4c,0x2b,0x5d,0x02,0x00,0xc8,0xa3};

BLEService        svc(UUID_SVC);
BLECharacteristic chrVitals(UUID_VITALS);
BLECharacteristic chrEvent(UUID_EVENT);
BLEBas            bas;  // standard Battery Service (0x180F / 0x2A19)

// Flags bits in the vitals packet
#define F_CONTACT   0x01  // IR above threshold
#define F_HR_OK     0x02
#define F_SPO2_OK   0x04
#define F_CHARGING  0x08
#define F_MOVING    0x10
#define F_SETTLING  0x20  // contact but still inside SETTLE_MS
#define F_TEMP_OK   0x40
#define F_SLEEP     0x80  // sleep mode: not worn, MAX30102 off, packets every 5 s

struct __attribute__((packed)) VitalsPacket {   // 17 bytes, little-endian
  uint8_t  version;     // 1
  uint8_t  flags;
  uint16_t seq;
  uint8_t  hr;          // bpm, 0 = invalid
  uint8_t  spo2;        // %, 0 = invalid
  int16_t  temp_c100;   // C x100
  uint8_t  batt_pct;
  uint16_t batt_mv;
  uint32_t ir;          // raw IR level (signal strength)
  uint16_t activity_mg; // std dev of |a| over the last second, milli-g
};

struct __attribute__((packed)) EventPacket {    // 9 bytes
  uint8_t  type;        // 1 = fall
  uint16_t seq;
  uint16_t peak_mg;     // impact peak, milli-g
  uint32_t uptime_ms;
};

// ---------- Sensors ----------
MAX30105        ppg;
Adafruit_TMP117 tmp;
BMI270          imu;
bool okPpg = false, okTmp = false, okImu = false;

// PPG ring buffer at 25 Hz. 200 samples = 8 s for our HR estimate.
// The Maxim algorithm (SpO2 only) gets the newest 100 samples = 4 s (its internal buffers are 100).
const int RING_N = 200;
const int PPG_N = 100;
uint32_t irRing[RING_N], redRing[RING_N];
int ringHead = 0, ringCount = 0, newSamples = 0;
uint32_t irLin[PPG_N], redLin[PPG_N];
uint32_t lastIr = 0;
unsigned long contactSince = 0;
unsigned long lastGoodHrMs = 0, lastGoodSpo2Ms = 0;   // time of the last accepted (clean) reading

// HR by autocorrelation (see estimateHr). Debug values for the serial line.
#define HR_MIN_QUALITY  0.50f   // autocorrelation peak below this = noisy signal, no HR/SpO2
float hrBuf[RING_N], hpBuf[RING_N];
float dbgHr = 0, dbgQ = 0; int32_t dbgMaximHr = 0;

// Median filters for HR / SpO2
const int MED_N = 5;
int hrHist[MED_N], spo2Hist[MED_N];
int hrCount = 0, spo2Count = 0, hrIdx = 0, spo2Idx = 0;
uint8_t hrOut = 0, spo2Out = 0;

// IMU
float sumA = 0, sumA2 = 0; int nA = 0;     // per-second activity stats
uint16_t activityMg = 0;
unsigned long impactAt = 0; float impactPeak = 0;
float quietMin = 99, quietMax = 0;

// Temp / battery
int16_t tempC100 = 0; bool tempOk = false;
uint8_t battPct = 0; uint16_t battMv = 0; bool charging = false;

uint16_t vitalsSeq = 0, eventSeq = 0;

// Sleep mode state
bool sleeping = false;
unsigned long lastActiveMs = 0;      // last time there was skin contact or movement
unsigned long tSleepCheck = 0;
uint16_t lastActivityMg = 0;         // activity of the last sent packet
unsigned long tVitals = 0, tTemp = 0, tBatt = 0, tImu = 0;

// ---------- Helpers ----------
int median(int *a, int n) {
  int b[MED_N];
  for (int i = 0; i < n; i++) b[i] = a[i];
  for (int i = 1; i < n; i++) { int v = b[i], j = i - 1; while (j >= 0 && b[j] > v) { b[j + 1] = b[j]; j--; } b[j + 1] = v; }
  return b[n / 2];
}

void resetFilters() {
  hrCount = spo2Count = hrIdx = spo2Idx = 0;
  hrOut = spo2Out = 0;
}

uint8_t lipoPercent(uint16_t mv) {
  // Rough LiPo curve (resting voltage)
  const uint16_t v[] = {3300, 3600, 3700, 3750, 3800, 3850, 3900, 4000, 4100, 4200};
  const uint8_t  p[] = {0,    5,    15,   25,   40,   55,   65,   80,   92,   100};
  if (mv <= v[0]) return 0;
  for (int i = 1; i < 10; i++)
    if (mv <= v[i]) return p[i - 1] + (uint32_t)(p[i] - p[i - 1]) * (mv - v[i - 1]) / (v[i] - v[i - 1]);
  return 100;
}

// ---------- PPG ----------
bool initPpg() {
  if (!ppg.begin(Wire, I2C_SPEED_FAST)) return false;
  ppg.softReset();                              // clear any half-finished state
  ppg.setup(60, 4, 2, 100, 411, 4096);          // 100 Hz / 4 avg = 25 Hz, Red+IR
  ringHead = ringCount = newSamples = 0;
  return true;
}

// Heart rate from the last 8 s of IR by autocorrelation. Returns bpm (0 = none) and a quality
// 0..1 (height of the autocorrelation peak; low = motion or bad contact).
// Autocorrelation finds the repeat period of the whole pulse shape, so the small second bump
// in each beat (dicrotic notch) is not counted as an extra beat, unlike peak counting.
float estimateHr(float *quality) {
  const int N = RING_N, H = 12;           // high-pass: subtract a centered 1 s moving average
  // Lag in samples at 25 Hz: 187 .. 30 bpm. Capped at 187: a lag of 7 (214 bpm) let a strong
  // dicrotic notch at ~105 bpm read as 210 in synthetic tests.
  const int LMIN = 8, LMAX = 50;
  *quality = 0;
  for (int i = 0; i < N; i++) hrBuf[i] = (float)irRing[(ringHead + i) % N];  // oldest first

  int M = 0;
  float run = 0;
  for (int j = 0; j <= 2 * H; j++) run += hrBuf[j];
  for (int i = H; i < N - H; i++) {
    hpBuf[M++] = hrBuf[i] - run / (2 * H + 1);
    if (i + H + 1 < N) run += hrBuf[i + H + 1] - hrBuf[i - H];
  }

  float r[LMAX + 2];
  for (int L = LMIN - 1; L <= LMAX + 1; L++) {
    float num = 0, e1 = 0, e2 = 0;
    for (int i = 0; i + L < M; i++) {
      num += hpBuf[i] * hpBuf[i + L];
      e1  += hpBuf[i] * hpBuf[i];
      e2  += hpBuf[i + L] * hpBuf[i + L];
    }
    r[L] = (e1 > 0 && e2 > 0) ? num / sqrtf(e1 * e2) : 0;
  }

  // Strongest local peak, then prefer the shortest lag that is nearly as strong
  // (so a 2-beat repeat doesn't halve the HR).
  float gmax = 0;
  for (int L = LMIN; L <= LMAX; L++)
    if (r[L] > r[L - 1] && r[L] >= r[L + 1] && r[L] > gmax) gmax = r[L];
  if (gmax <= 0) return 0;
  int best = 0;
  for (int L = LMIN; L <= LMAX && !best; L++)
    if (r[L] > r[L - 1] && r[L] >= r[L + 1] && r[L] >= 0.85f * gmax) best = L;

  // Parabolic interpolation for sub-sample lag (finer than whole-sample bpm steps)
  float a = r[best - 1], b = r[best], c = r[best + 1];
  float den = a - 2 * b + c;
  float lag = best + (den != 0 ? 0.5f * (a - c) / den : 0);
  *quality = b;
  return 1500.0f / lag;                   // 25 Hz * 60 s
}

unsigned long tPpgRetry = 0;
void pollPpg() {
  if (!okPpg) {                                  // keep retrying every 5 s
    if (millis() - tPpgRetry > 5000) {
      tPpgRetry = millis();
      okPpg = initPpg();
      Serial.println(okPpg ? "MAX30102 recovered" : "MAX30102 still not responding");
    }
    return;
  }
  ppg.check();
  while (ppg.available()) {
    // getFIFO* reads the buffered sample. getIR()/getRed() would wait for a NEW one and drop the rate.
    redRing[ringHead] = ppg.getFIFORed();
    irRing[ringHead]  = ppg.getFIFOIR();
    lastIr = irRing[ringHead];
    ppg.nextSample();
    ringHead = (ringHead + 1) % RING_N;
    if (ringCount < RING_N) ringCount++;
    newSamples++;
  }

  // Contact tracking. A short dip (finger shifts) doesn't reset everything.
  static unsigned long lowSince = 0;
  if (lastIr >= IR_FINGER_MIN) {
    lowSince = 0;
    if (contactSince == 0) contactSince = millis();
  } else if (contactSince != 0) {
    if (lowSince == 0) lowSince = millis();
    if (millis() - lowSince >= CONTACT_LOSS_MS) {
      contactSince = 0;
      lowSince = 0;
      resetFilters();
    }
  }

  // Run the algorithms once per second of new data (needs a full 8 s window)
  if (ringCount == RING_N && newSamples >= 25) {
    newSamples = 0;
    for (int i = 0; i < PPG_N; i++) {
      int k = (ringHead + RING_N - PPG_N + i) % RING_N;   // newest 100, oldest first
      irLin[i] = irRing[k]; redLin[i] = redRing[k];
    }
    int32_t spo2, maximHr; int8_t spo2Valid, maximHrValid;
    maxim_heart_rate_and_oxygen_saturation(irLin, PPG_N, redLin, &spo2, &spo2Valid, &maximHr, &maximHrValid);
    dbgMaximHr = maximHrValid ? maximHr : 0;

    // HR from our own estimator. Maxim's HR double-counts beats (70 -> 140) and is coarse.
    float q = 0;
    float hrF = estimateHr(&q);
    dbgHr = hrF; dbgQ = q;
    bool clean = q >= HR_MIN_QUALITY;

    bool settled = contactSince && (millis() - contactSince >= SETTLE_MS);
    int hr = (int)lroundf(hrF);
    if (settled && clean && hr >= 30 && hr <= 220) {
      hrHist[hrIdx] = hr; hrIdx = (hrIdx + 1) % MED_N; if (hrCount < MED_N) hrCount++;
      lastGoodHrMs = millis();
    }
    // SpO2 only from clean windows: Maxim's ratio goes wrong when its peak finding does.
    if (settled && clean && spo2Valid && spo2 >= 70 && spo2 <= 100) {
      spo2Hist[spo2Idx] = spo2; spo2Idx = (spo2Idx + 1) % MED_N; if (spo2Count < MED_N) spo2Count++;
      lastGoodSpo2Ms = millis();
    }
    hrOut   = hrCount   >= 3 ? median(hrHist, hrCount)     : 0;
    spo2Out = spo2Count >= 3 ? median(spo2Hist, spo2Count) : 0;
  }
}

// Called before every packet (also when the PPG code isn't running, e.g. sensor failure or sleep):
// a value with no good reading for READING_MAX_AGE_MS is dropped and its history cleared, so the
// packet says "not valid" instead of repeating an old number.
void expireStaleReadings() {
  unsigned long now = millis();
  if (hrCount && now - lastGoodHrMs > READING_MAX_AGE_MS) { hrCount = hrIdx = 0; hrOut = 0; }
  if (spo2Count && now - lastGoodSpo2Ms > READING_MAX_AGE_MS) { spo2Count = spo2Idx = 0; spo2Out = 0; }
}

// Same bytes as BLE, as one hex line on USB serial ("PKT V ..." / "PKT E ...").
// Lets gateway.py --serial work on a PC without Bluetooth.
void printPacketHex(char kind, const void *data, size_t len) {
  if (!Serial) return;
  Serial.print("PKT "); Serial.print(kind); Serial.print(' ');
  const uint8_t *b = (const uint8_t *)data;
  for (size_t i = 0; i < len; i++) { if (b[i] < 16) Serial.print('0'); Serial.print(b[i], HEX); }
  Serial.println();
}

// ---------- IMU / fall ----------
void sendFall(float peak) {
  EventPacket e = {1, eventSeq++, (uint16_t)min(peak * 1000.0f, 65535.0f), millis()};
  if (Bluefruit.connected()) chrEvent.notify(&e, sizeof(e));
  printPacketHex('E', &e, sizeof(e));
  Serial.print("FALL detected, peak g = "); Serial.println(peak, 2);
}

void pollImu() {
  if (!okImu || millis() - tImu < IMU_PERIOD_MS) return;
  tImu = millis();
  if (imu.getSensorData() != BMI2_OK) return;
  float a = sqrtf(imu.data.accelX * imu.data.accelX + imu.data.accelY * imu.data.accelY +
                  imu.data.accelZ * imu.data.accelZ);
  sumA += a; sumA2 += a * a; nA++;

  unsigned long now = millis();
  if (impactAt == 0) {
    if (a > FALL_IMPACT_G) { impactAt = now; impactPeak = a; quietMin = 99; quietMax = 0; }
  } else {
    unsigned long dt = now - impactAt;
    if (dt < FALL_QUIET_START) {
      if (a > impactPeak) impactPeak = a;
    } else if (dt < FALL_QUIET_END) {
      if (a < quietMin) quietMin = a;
      if (a > quietMax) quietMax = a;
    } else {
      if (quietMax - quietMin < FALL_QUIET_RANGE_G) sendFall(impactPeak);
      impactAt = 0;
    }
  }
}

// ---------- Temp / battery ----------
void pollTemp() {
  if (!okTmp || (tTemp && millis() - tTemp < TEMP_PERIOD_MS)) return;
  tTemp = millis();
  sensors_event_t t;
  tempOk = tmp.getEvent(&t);
  if (tempOk) tempC100 = (int16_t)lroundf(t.temperature * 100.0f);
}

void pollBattery() {
  if (tBatt && millis() - tBatt < BATT_PERIOD_MS) return;
  tBatt = millis();
  charging = digitalRead(23) == LOW;          // D23 = P0.17 = ~CHG
  uint32_t sum = 0;
  for (int i = 0; i < 8; i++) sum += analogRead(PIN_VBAT);
  float vadc = (sum / 8.0f) * 3.6f / 4096.0f;  // 12-bit, default 3.6 V reference
  battMv = (uint16_t)(vadc * 1510.0f / 510.0f * 1000.0f);
  battPct = lipoPercent(battMv);
  bas.write(battPct);
}

// ---------- Vitals packet ----------
void sendVitals() {
  if (millis() - tVitals < (sleeping ? SLEEP_VITALS_MS : VITALS_PERIOD_MS)) return;
  tVitals = millis();
  expireStaleReadings();

  if (nA > 0) {
    float mean = sumA / nA, var = sumA2 / nA - mean * mean;
    activityMg = (uint16_t)min(sqrtf(max(var, 0.0f)) * 1000.0f, 65535.0f);
  }
  sumA = sumA2 = 0; nA = 0;

  bool contact = contactSince != 0;
  bool settling = contact && millis() - contactSince < SETTLE_MS;
  uint8_t f = 0;
  if (contact)              f |= F_CONTACT;
  if (hrOut)                f |= F_HR_OK;
  if (spo2Out)              f |= F_SPO2_OK;
  if (charging)             f |= F_CHARGING;
  if (activityMg > MOVING_MG) f |= F_MOVING;
  if (settling)             f |= F_SETTLING;
  if (tempOk)               f |= F_TEMP_OK;
  if (sleeping)             f |= F_SLEEP;
  lastActivityMg = activityMg;

  VitalsPacket p = {1, f, vitalsSeq++, hrOut, spo2Out, tempC100, battPct, battMv, lastIr, activityMg};
  if (Bluefruit.connected()) chrVitals.notify(&p, sizeof(p));
  printPacketHex('V', &p, sizeof(p));

  if (Serial) {
    char line[220];
    snprintf(line, sizeof(line),
             "seq %u  HR %u  SpO2 %u  T %.2f  IR %lu  act %u mg  batt %u mV %u%%%s  flags 0x%02X  BLE %s  sens %c%c%c%s"
             "  | raw HR %.1f q %.2f maxim %ld",
             p.seq, hrOut, spo2Out, tempC100 / 100.0f, (unsigned long)lastIr, activityMg, battMv, battPct,
             charging ? " CHG" : "", f, Bluefruit.connected() ? "on" : "off",
             okPpg ? 'P' : 'p', okTmp ? 'T' : 't', okImu ? 'I' : 'i',  // capital = OK
             sleeping ? "  SLEEP" : "",
             dbgHr, dbgQ, (long)dbgMaximHr);
    Serial.println(line);
  }
}

// ---------- BLE setup ----------
void onConnect(uint16_t h)   { Serial.println("BLE connected"); }
void onDisconnect(uint16_t h, uint8_t reason) { Serial.print("BLE disconnected, reason 0x"); Serial.println(reason, HEX); }

void setupBle() {
  Bluefruit.begin();
  Bluefruit.setName(DEVICE_NAME);
  Bluefruit.setTxPower(4);
  Bluefruit.Periph.setConnectCallback(onConnect);
  Bluefruit.Periph.setDisconnectCallback(onDisconnect);

  bas.begin();
  bas.write(0);

  svc.begin();
  chrVitals.setProperties(CHR_PROPS_READ | CHR_PROPS_NOTIFY);
  chrVitals.setPermission(SECMODE_OPEN, SECMODE_NO_ACCESS);
  chrVitals.setFixedLen(sizeof(VitalsPacket));
  chrVitals.begin();
  chrEvent.setProperties(CHR_PROPS_READ | CHR_PROPS_NOTIFY);
  chrEvent.setPermission(SECMODE_OPEN, SECMODE_NO_ACCESS);
  chrEvent.setFixedLen(sizeof(EventPacket));
  chrEvent.begin();

  Bluefruit.Advertising.addFlags(BLE_GAP_ADV_FLAGS_LE_ONLY_GENERAL_DISC_MODE);
  Bluefruit.Advertising.addTxPower();
  Bluefruit.Advertising.addService(svc);
  Bluefruit.ScanResponse.addName();
  Bluefruit.Advertising.restartOnDisconnect(true);
  Bluefruit.Advertising.setInterval(160, 800);  // 100 ms fast, then 500 ms (units of 0.625 ms)
  Bluefruit.Advertising.setFastTimeout(30);
  Bluefruit.Advertising.start(0);               // advertise forever
}

// If the MCU resets in the middle of an I2C read (upload, reset button), a sensor can keep
// holding SDA low and the next Wire call hangs forever. Clock SCL until the sensor lets go,
// then send a STOP. Standard I2C bus recovery, run before Wire.begin().
void i2cRecover() {
  pinMode(PIN_WIRE_SDA, INPUT_PULLUP);
  pinMode(PIN_WIRE_SCL, OUTPUT);
  digitalWrite(PIN_WIRE_SCL, HIGH);
  delayMicroseconds(10);
  for (int i = 0; i < 18 && digitalRead(PIN_WIRE_SDA) == LOW; i++) {
    digitalWrite(PIN_WIRE_SCL, LOW);  delayMicroseconds(10);
    digitalWrite(PIN_WIRE_SCL, HIGH); delayMicroseconds(10);
  }
  // STOP: SDA low -> high while SCL is high
  pinMode(PIN_WIRE_SDA, OUTPUT);
  digitalWrite(PIN_WIRE_SDA, LOW);  delayMicroseconds(10);
  digitalWrite(PIN_WIRE_SCL, HIGH); delayMicroseconds(10);
  digitalWrite(PIN_WIRE_SDA, HIGH); delayMicroseconds(10);
  pinMode(PIN_WIRE_SDA, INPUT);
  pinMode(PIN_WIRE_SCL, INPUT);
}

// ---------- Sleep mode ----------
void enterSleep() {
  sleeping = true;
  if (okPpg) ppg.shutDown();          // LEDs and ADC off: the largest sensor current
  ringHead = ringCount = newSamples = 0;
  contactSince = 0; lastIr = 0;
  resetFilters();
  tSleepCheck = millis();
  Serial.println("Sleep mode: no skin contact or movement for 2 min");
}

void exitSleep(const char *why) {
  sleeping = false;
  lastActiveMs = millis();
  if (okPpg) { ppg.wakeUp(); ringHead = ringCount = newSamples = 0; }
  Serial.print("Awake: "); Serial.println(why);
}

// Called every loop. Awake: watch for 2 min without contact or movement. Asleep: every 2 s switch
// the MAX30102 on for one reading to look for skin; movement also wakes the band.
void manageSleep() {
  unsigned long now = millis();
  if (!sleeping) {
    if (contactSince != 0 || lastActivityMg > MOVING_MG) lastActiveMs = now;
    if (now - lastActiveMs > SLEEP_AFTER_MS) enterSleep();
    return;
  }
  if (lastActivityMg > WAKE_MOTION_MG) { exitSleep("movement"); return; }
  if (okPpg && now - tSleepCheck >= SLEEP_CHECK_MS) {
    tSleepCheck = now;
    ppg.wakeUp();
    ppg.clearFIFO();
    uint32_t ir = ppg.getIR();          // waits up to ~250 ms for a fresh sample
    if (ir >= IR_FINGER_MIN) { exitSleep("skin contact"); return; }
    ppg.shutDown();
  }
}

// ---------- Hardware watchdog ----------
// On 2026-11-26 the main loop froze after ~13 min on battery (most likely a stuck I2C read):
// BLE kept advertising but no data was sent until RST was pressed. The nRF52 watchdog resets the
// chip if the loop stops feeding it for WDT_TIMEOUT_S, so the band recovers by itself (~5 s).
// Once started the watchdog cannot be stopped; any reset (including an upload) stops it.
#define WDT_TIMEOUT_S 8
void wdtStart() {
  NRF_WDT->CONFIG = (WDT_CONFIG_SLEEP_Run << WDT_CONFIG_SLEEP_Pos) |   // keep counting in sleep
                    (WDT_CONFIG_HALT_Pause << WDT_CONFIG_HALT_Pos);    // pause under a debugger
  NRF_WDT->CRV = WDT_TIMEOUT_S * 32768UL;                               // 32.768 kHz clock
  NRF_WDT->RREN = WDT_RREN_RR0_Msk;
  NRF_WDT->TASKS_START = 1;
}
inline void wdtFeed() { NRF_WDT->RR[0] = WDT_RR_RR_Reload; }

const char *resetReason() {
  uint32_t r = NRF_POWER->RESETREAS;
  NRF_POWER->RESETREAS = 0xFFFFFFFF;   // clear (write 1s) so the next boot reports its own reason
  if (r & POWER_RESETREAS_DOG_Msk)    return "WATCHDOG (main loop had frozen)";
  if (r & POWER_RESETREAS_RESETPIN_Msk) return "reset button";
  if (r & POWER_RESETREAS_SREQ_Msk)   return "software (upload/bootloader)";
  if (r & POWER_RESETREAS_LOCKUP_Msk) return "CPU lockup";
  return r ? "other" : "power on";
}

// ---------- Setup / loop ----------
void setup() {
  const char *why = resetReason();
  wdtStart();                          // also covers a sensor hanging during setup
  Serial.begin(115200);
  unsigned long t0 = millis();
  while (!Serial && millis() - t0 < 2000) delay(10);  // don't hang on battery power
  Serial.print("Reset reason: "); Serial.println(why);

  // Battery divider: keep P0.14 LOW. Never drive it HIGH (unsafe while charging).
  pinMode(VBAT_ENABLE, OUTPUT);
  digitalWrite(VBAT_ENABLE, LOW);
  pinMode(23, INPUT);  // ~CHG
  analogReadResolution(12);

  Serial.print("I2C SDA before recovery: ");
  Serial.println(digitalRead(PIN_WIRE_SDA) ? "high (ok)" : "LOW (stuck)");
  i2cRecover();
  Wire.begin();
  Wire.setClock(400000);

  for (int i = 0; i < 5 && !okPpg; i++) { okPpg = initPpg(); if (!okPpg) delay(50); }
  wdtFeed();

  okTmp = tmp.begin(0x48);
  wdtFeed();

  for (int i = 0; i < 3 && !okImu; i++) { okImu = imu.beginI2C(BMI2_I2C_SEC_ADDR) == BMI2_OK; wdtFeed(); }  // 0x69
  if (okImu) {
    bmi2_sens_config c;
    c.type = BMI2_ACCEL;
    c.cfg.acc.odr = BMI2_ACC_ODR_100HZ;
    c.cfg.acc.bwp = BMI2_ACC_NORMAL_AVG4;
    c.cfg.acc.filter_perf = BMI2_PERF_OPT_MODE;
    c.cfg.acc.range = BMI2_ACC_RANGE_16G;  // falls can exceed 8 g
    imu.setConfig(c);
  }

  Serial.print("MAX30102 "); Serial.println(okPpg ? "OK" : "FAIL");
  Serial.print("TMP117   "); Serial.println(okTmp ? "OK" : "FAIL");
  Serial.print("BMI270   "); Serial.println(okImu ? "OK" : "FAIL");

  setupBle();
  Serial.println("Advertising as " DEVICE_NAME);
  lastActiveMs = millis();
  wdtFeed();
}

void loop() {
  wdtFeed();               // loop runs every few ms; a freeze longer than WDT_TIMEOUT_S resets the chip
  if (!sleeping) pollPpg();
  pollImu();               // stays on in sleep: movement wakes the band
  pollTemp();
  pollBattery();
  sendVitals();
  manageSleep();
  if (sleeping) delay(10); // lets the CPU idle between tasks (IMU still polled at ~50 Hz)
}
