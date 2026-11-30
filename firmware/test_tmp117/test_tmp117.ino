// TMP117 test. Expect room temp 24-28 C, rising when you touch the sensor.
#include <Wire.h>
#include <Adafruit_TMP117.h>

Adafruit_TMP117 tmp;

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  if (!tmp.begin(0x48)) {
    Serial.println("TMP117 not found at 0x48");
    while (1) delay(1000);
  }
  Serial.println("TMP117 OK");
}

void loop() {
  sensors_event_t t;
  tmp.getEvent(&t);
  Serial.print("Temp C: ");
  Serial.println(t.temperature, 2);
  delay(1000);
}
