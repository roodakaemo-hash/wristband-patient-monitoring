// BMI270 test. Flat and still: accel Z about 1 g, X and Y near 0, gyro near 0.
#include <Wire.h>
#include "SparkFun_BMI270_Arduino_Library.h"

BMI270 imu;

void setup() {
  Serial.begin(115200);
  while (!Serial) delay(10);
  Wire.begin();
  // Scan found it at 0x69 (SDO high) = BMI2_I2C_SEC_ADDR
  while (imu.beginI2C(BMI2_I2C_SEC_ADDR) != BMI2_OK) {
    Serial.println("BMI270 not found at 0x69, retrying");
    delay(1000);
  }
  Serial.println("BMI270 OK");
}

void loop() {
  imu.getSensorData();
  Serial.print("Accel g: ");
  Serial.print(imu.data.accelX, 3); Serial.print(" ");
  Serial.print(imu.data.accelY, 3); Serial.print(" ");
  Serial.print(imu.data.accelZ, 3);
  Serial.print("  Gyro dps: ");
  Serial.print(imu.data.gyroX, 1); Serial.print(" ");
  Serial.print(imu.data.gyroY, 1); Serial.print(" ");
  Serial.println(imu.data.gyroZ, 1);
  delay(200);
}
