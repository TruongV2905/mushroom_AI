#include "af_driver.h"
#include "ESP32_OV5640_cfg.h"

// AF blob from the user-supplied public-domain OV5640 AF library (Eric Nam).
// Unlike its original uint8_t return-code handling, preserve signed SCCB errors.
bool AfDriver::write(int reg, int value) {
    return sensor_ && sensor_->set_reg(sensor_, reg, 0xff, value) == 0;
}
int AfDriver::read(int reg) const {
    return sensor_ ? sensor_->get_reg(sensor_, reg, 0xff) : -1;
}
bool AfDriver::waitAck(unsigned timeoutMs) {
    const unsigned long started = millis();
    do {
        int ack = read(OV5640_CMD_ACK);
        if (ack < 0) { error_ = "AF_SCCB_READ"; return false; }
        if (ack == 0) return true;
        delay(15);
    } while (millis() - started < timeoutMs);
    error_ = "AF_ACK_TIMEOUT";
    return false;
}
bool AfDriver::command(int cmd, unsigned timeoutMs) {
    if (!ready_) { error_ = "AF_NOT_READY"; return false; }
    if (!write(OV5640_CMD_ACK, 1) || !write(OV5640_CMD_MAIN, cmd)) {
        error_ = "AF_SCCB_WRITE"; return false;
    }
    return waitAck(timeoutMs);
}
bool AfDriver::init(sensor_t* sensor) {
    reset();
    sensor_ = sensor;
    if (!sensor_ || read(OV5640_CHIPID_HIGH) != 0x56 || read(OV5640_CHIPID_LOW) != 0x40) {
        error_ = "NOT_OV5640"; return false;
    }
    if (!write(0x3000, 0x20)) { error_ = "AF_RESET_FAILED"; return false; }
    for (size_t i=0; i<sizeof(OV5640_AF_Config); ++i) {
        if (!write(0x8000 + i, OV5640_AF_Config[i])) {
            error_ = "AF_FIRMWARE_WRITE_FAILED";
            write(0x3000, 0); // best-effort restart
            return false;
        }
        if ((i & 63) == 0) delay(1); // yield during SCCB upload
    }
    for (int reg=OV5640_CMD_MAIN; reg<=OV5640_CMD_PARA4; ++reg) {
        if (!write(reg, 0)) { error_ = "AF_REGISTER_INIT_FAILED"; write(0x3000, 0); return false; }
    }
    if (!write(OV5640_CMD_FW_STATUS, 0x7f) || !write(0x3000, 0)) {
        error_ = "AF_START_FAILED"; return false;
    }
    unsigned long start = millis();
    do {
        int st = status();
        if (st < 0) { error_ = "AF_STATUS_READ_FAILED"; return false; }
        if (st == FW_STATUS_S_IDLE) { ready_ = true; error_ = "OK"; return true; }
        delay(20);
    } while (millis()-start < 5000);
    error_ = "AF_INIT_TIMEOUT";
    return false;
}
int AfDriver::status() const { return read(OV5640_CMD_FW_STATUS); }

bool AfDriver::release() {
    // Preserve the initialization sequence in both supplied custom AF sources.
    if (!write(OV5640_CMD_MAIN, 0x01) || !write(OV5640_CMD_MAIN, 0x08)) {
        error_ = "AF_ZONE_RELEASE_FAILED"; return false;
    }
    if (!waitAck(1500)) return false;
    delay(80);
    return true;
}
bool AfDriver::single(unsigned timeoutMs) {
    if (!ready_) { error_ = "AF_NOT_READY"; return false; }
    if (!release() || !command(AF_TRIG_SINGLE_AUTO_FOCUS, timeoutMs)) return false;
    unsigned long start = millis();
    do {
        const int st = status();
        if (st < 0) { error_ = "AF_STATUS_READ_FAILED"; return false; }
        if (st == FW_STATUS_S_FOCUSED) { error_ = "OK"; return true; }
        delay(40);
    } while (millis()-start < timeoutMs);
    error_ = "AF_FOCUS_TIMEOUT";
    return false;
}
bool AfDriver::continuous() {
    if (!ready_ || !release() || !command(AF_CONTINUE_AUTO_FOCUS)) return false;
    error_ = "OK"; return true;
}
bool AfDriver::pause() {
    if (!command(0x06)) return false;
    error_ = "OK"; return true;
}
