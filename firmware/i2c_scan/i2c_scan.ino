// I2C scan for XIAO nRF52840. Expect 0x48 (TMP117), 0x57 (MAX30102), 0x68 or 0x69 (BMI270).
#include <Wire.h>

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  Wire.begin();  // D4 = SDA, D5 = SCL
  Serial.println("I2C scan start");
  int found = 0;
  for (byte a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.print("Found 0x");
      if (a < 16) Serial.print("0");
      Serial.println(a, HEX);
      found++;
    }
  }
  Serial.print("Done, devices: ");
  Serial.println(found);
}

void loop() {}
