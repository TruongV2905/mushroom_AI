#pragma once
#include <stdint.h>
#include <stddef.h>

// A bounded JPEG structure/dimension check, not a full JPEG decoder.
// No dynamic allocation: suitable for the ESP32 and native unit tests.
inline bool jpegDimensions(const uint8_t* data, size_t length, unsigned& width, unsigned& height) {
    width = height = 0;
    if (!data || length < 12 || data[0] != 0xff || data[1] != 0xd8 ||
        data[length-2] != 0xff || data[length-1] != 0xd9) return false;
    size_t i = 2;
    bool sof = false;
    while (i < length - 2) {
        if (data[i++] != 0xff) return false;
        while (i < length-2 && data[i]==0xff) ++i;
        if (i >= length-2) return false;
        const uint8_t marker = data[i++];
        if (marker == 0x00 || marker == 0xd8 || marker == 0xd9 || marker == 0x01 ||
            (marker >= 0xd0 && marker <= 0xd7)) return false;
        if (i + 2 > length - 2) return false;
        const size_t size = (size_t(data[i])<<8) | data[i+1];
        if (size < 2 || size > length-2-i) return false;
        if (marker == 0xc0 || marker == 0xc1 || marker == 0xc2) {
            if (size < 8 || sof) return false;
            height = (unsigned(data[i+3])<<8) | data[i+4];
            width = (unsigned(data[i+5])<<8) | data[i+6];
            if (!height || !width) return false;
            sof = true;
        }
        if (marker == 0xda) return sof && size >= 6 && i+size < length-2;
        i += size;
    }
    return false;
}
