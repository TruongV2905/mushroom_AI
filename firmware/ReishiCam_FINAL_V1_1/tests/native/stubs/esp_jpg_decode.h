#pragma once
#include "esp_camera.h"
constexpr int JPG_SCALE_8X=3;
esp_err_t esp_jpg_decode(size_t,int,size_t(*)(void*,size_t,uint8_t*,size_t),bool(*)(void*,uint16_t,uint16_t,uint16_t,uint16_t,uint8_t*),void*);
