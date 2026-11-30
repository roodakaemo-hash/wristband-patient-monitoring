// Diagnostic: check MAX30102 registers and real sample rate.
#include <Wire.h>
#include "MAX30105.h"

MAX30105 sensor;

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  if (!sensor.begin(Wire, I2C_SPEED_FAST)) { Serial.println("not found"); while (1) delay(1000); }
  sensor.setup(60, 4, 2, 100, 411, 4096);
  Serial.print("PartID 0x"); Serial.print(sensor.readPartID(), HEX);
  Serial.print("  Rev "); Serial.println(sensor.getRevisionID());
  Serial.print("FIFO cfg 0x08 = 0x"); Serial.println(sensor.readRegister8(0x57, 0x08), HEX);
  Serial.print("MODE    0x09 = 0x"); Serial.println(sensor.readRegister8(0x57, 0x09), HEX);
  Serial.print("SPO2    0x0A = 0x"); Serial.println(sensor.readRegister8(0x57, 0x0A), HEX);
}

void loop() {
  // Count samples for 2 s while polling as fast as possible
  unsigned long t = millis(), maxCheck = 0;
  long n = 0, calls = 0;
  while (millis() - t < 2000) {
    unsigned long a = micros();
    sensor.check();
    unsigned long d = micros() - a;
    if (d > maxCheck) maxCheck = d;
    calls++;
    while (sensor.available()) { n++; sensor.nextSample(); }
  }
  Serial.print("samples/s: "); Serial.print(n / 2.0);
  Serial.print("  check calls: "); Serial.print(calls);
  Serial.print("  max check us: "); Serial.println(maxCheck);
}
