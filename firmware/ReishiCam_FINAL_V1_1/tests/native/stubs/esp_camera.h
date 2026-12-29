#pragma once
#include <cstdint>
#include <cstddef>
typedef int esp_err_t;
constexpr int ESP_OK=0, ESP_FAIL=-1, ESP_ERR_NOT_FOUND=0x105;
constexpr int OV5640_PID=0x5640;
enum framesize_t {FRAMESIZE_VGA,FRAMESIZE_SVGA,FRAMESIZE_HD,FRAMESIZE_UXGA,FRAMESIZE_QSXGA};
enum {PIXFORMAT_JPEG,CAMERA_GRAB_LATEST,CAMERA_GRAB_WHEN_EMPTY,CAMERA_FB_IN_PSRAM,LEDC_CHANNEL_0,LEDC_TIMER_0};
struct sensor_t {
    struct {int PID;} id;
    int (*get_reg)(sensor_t*,int,int);
    int (*set_reg)(sensor_t*,int,int,int);
    int (*set_brightness)(sensor_t*,int),(*set_contrast)(sensor_t*,int),(*set_saturation)(sensor_t*,int),
        (*set_sharpness)(sensor_t*,int),(*set_whitebal)(sensor_t*,int),(*set_exposure_ctrl)(sensor_t*,int),
        (*set_gain_ctrl)(sensor_t*,int),(*set_aec_value)(sensor_t*,int),(*set_vflip)(sensor_t*,int),
        (*set_hmirror)(sensor_t*,int),(*set_quality)(sensor_t*,int);
};
struct camera_config_t {
    int ledc_channel,ledc_timer,pin_d0,pin_d1,pin_d2,pin_d3,pin_d4,pin_d5,pin_d6,pin_d7,pin_xclk,pin_pclk,
        pin_vsync,pin_href,pin_sccb_sda,pin_sccb_scl,pin_pwdn,pin_reset,xclk_freq_hz,pixel_format;
    framesize_t frame_size;
    int jpeg_quality,fb_location,fb_count,grab_mode;
};
struct camera_fb_t {uint8_t* buf;size_t len;int format;};
esp_err_t esp_camera_init(const camera_config_t*);
esp_err_t esp_camera_deinit();
sensor_t* esp_camera_sensor_get();
camera_fb_t* esp_camera_fb_get();
void esp_camera_fb_return(camera_fb_t*);
