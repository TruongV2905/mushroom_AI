#pragma once
#include <Arduino.h>
#include "esp_camera.h"

class AfDriver {
public:
    bool init(sensor_t* sensor);
    bool single(unsigned timeoutMs);
    bool continuous();
    bool pause();
    int status() const;
    bool ready() const { return ready_; }
    const char* error() const { return error_; }
    void reset() { sensor_ = nullptr; ready_ = false; error_ = "NOT_INITIALIZED"; }
private:
    sensor_t* sensor_ = nullptr;
    bool ready_ = false;
    const char* error_ = "NOT_INITIALIZED";
    bool write(int reg, int value);
    int read(int reg) const;
    bool waitAck(unsigned timeoutMs);
    bool command(int cmd, unsigned timeoutMs=1500);
    bool release();
};
