// MAX30102 HR + SpO2 test using the Maxim algorithm (SparkFun spo2_algorithm.h).
// Finger on the window, hold still. Prints a result every ~1 s after a 4 s warm-up.
#include <Wire.h>
#include "MAX30105.h"
#include "spo2_algorithm.h"

MAX30105 sensor;
const int BUF = 100;           // 4 s at 25 Hz effective rate
uint32_t irBuf[BUF], redBuf[BUF];

// Wait for one new sample, with a timeout so a stuck I2C bus shows up instead of hanging.
bool readSample(int i) {
  unsigned long start = millis();
  while (!sensor.available()) {
    sensor.check();
    if (millis() - start > 500) {
      Serial.println("Timeout: no sample from MAX30102 (I2C problem?)");
      return false;
    }
  }
  redBuf[i] = sensor.getFIFORed();  // not getRed(): that waits for a NEW sample and halves the rate
  irBuf[i] = sensor.getFIFOIR();
  sensor.nextSample();
  return true;
}

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  if (!sensor.begin(Wire, I2C_SPEED_FAST)) {
    Serial.println("MAX30102 not found at 0x57");
    while (1) delay(1000);
  }
  // ledBrightness, sampleAverage, ledMode(2=Red+IR), sampleRate, pulseWidth, adcRange
  sensor.setup(60, 4, 2, 100, 411, 4096);
  Serial.println("MAX30102 OK. Finger on, hold still.");
  for (int i = 0; i < BUF; i++) readSample(i);
}

void loop() {
  int32_t spo2, hr;
  int8_t spo2Ok, hrOk;
  maxim_heart_rate_and_oxygen_saturation(irBuf, BUF, redBuf, &spo2, &spo2Ok, &hr, &hrOk);
  static unsigned long t0 = millis();
  Serial.print("ms/25: "); Serial.print(millis() - t0); t0 = millis();
  Serial.print("  IR: "); Serial.print(irBuf[BUF - 1]);
  Serial.print("  HR: "); Serial.print(hrOk ? String(hr) : String("--"));
  Serial.print("  SpO2: "); Serial.println(spo2Ok ? String(spo2) : String("--"));

  // Shift out the oldest 25 samples (1 s) and read 25 new ones
  for (int i = 25; i < BUF; i++) { redBuf[i - 25] = redBuf[i]; irBuf[i - 25] = irBuf[i]; }
  for (int i = 75; i < BUF; i++) readSample(i);
}
