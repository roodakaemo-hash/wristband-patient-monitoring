// MAX30102 test. Put a fingertip on the window and hold still.
// Expect IR > ~50000 with a finger, then a stable BPM after ~10 s.
#include <Wire.h>
#include "MAX30105.h"
#include "heartRate.h"

MAX30105 sensor;
const byte RATE_SIZE = 4;
byte rates[RATE_SIZE];
byte rateSpot = 0;
long lastBeat = 0;
int beatAvg = 0;
unsigned long lastPrint = 0;

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  if (!sensor.begin(Wire, I2C_SPEED_FAST)) {
    Serial.println("MAX30102 not found at 0x57");
    while (1) delay(1000);
  }
  sensor.setup();                    // default: LEDs on, 400 Hz, 4x averaging
  sensor.setPulseAmplitudeRed(0x0A); // low red LED, used to see it is on
  Serial.println("MAX30102 OK. Place finger.");
}

void loop() {
  long ir = sensor.getIR();
  if (checkForBeat(ir)) {
    long delta = millis() - lastBeat;
    lastBeat = millis();
    float bpm = 60.0 / (delta / 1000.0);
    if (bpm > 20 && bpm < 255) {
      rates[rateSpot++] = (byte)bpm;
      rateSpot %= RATE_SIZE;
      beatAvg = 0;
      for (byte i = 0; i < RATE_SIZE; i++) beatAvg += rates[i];
      beatAvg /= RATE_SIZE;
    }
  }
  if (millis() - lastPrint > 500) {
    lastPrint = millis();
    Serial.print("IR: "); Serial.print(ir);
    Serial.print("  avg BPM: "); Serial.print(beatAvg);
    Serial.println(ir < 50000 ? "  (no finger)" : "");
  }
}
