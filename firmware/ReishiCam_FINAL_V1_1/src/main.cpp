#include <Arduino.h>
#include <WiFi.h>
#include "esp_camera.h"
#include "esp_http_server.h"
#include "esp_jpg_decode.h"
#include "driver/ledc.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "settings.h"
#include "network_setup.h"
#include "jpeg_check.h"
#include "af_driver.h"
#include "web_ui.h"
#include <cstring>
#include <cstdio>
#include <cstdlib>

struct Profile {
    const char* name;
    framesize_t size;
    unsigned width, height;
    int quality;
    bool preview;
};
constexpr Profile PREVIEW{"preview", FRAMESIZE_VGA, 640, 480, 16, true};
constexpr Profile PREVIEW_SVGA{"preview_svga", FRAMESIZE_SVGA, 800, 600, 16, true};
constexpr Profile PREVIEW_HD{"preview_hd", FRAMESIZE_HD, 1280, 720, 18, true};
constexpr Profile STILL_5MP{"5MP", FRAMESIZE_QSXGA, 2560, 1920, 10, false};
constexpr Profile STILL_UXGA{"UXGA", FRAMESIZE_UXGA, 1600, 1200, 10, false};
constexpr Profile STILL_HD{"HD", FRAMESIZE_HD, 1280, 720, 10, false};

struct Controls {
    int brightness=0, contrast=0, saturation=0, sharpness=0;
    int awb=1, aec=1, agc=1, exposure=300;
};
static Controls controls;
static Profile active=PREVIEW;
static AfDriver af;
static bool cameraReady=false, cameraAllocated=false, continuous=false;
static const char* lastError="NOT_INITIALIZED";
static const char* lastAf="NOT_REQUESTED";
static unsigned goodFrames=0, badFrames=0;
// Protected by cameraMutex, as are mode and buffer ownership.
static uint32_t streamGeneration=0;
static unsigned streamFrames=0, fpsPeriodFrames=0;
static unsigned long fpsPeriodStart=0, lastStreamFrame=0;
static float streamFps=0;
static void resetStreamStats() {
    ++streamGeneration;
    streamFrames=0; fpsPeriodFrames=0;
    fpsPeriodStart=millis(); lastStreamFrame=0; streamFps=0;
}
static void markStreamFrame() {
    ++streamFrames; ++fpsPeriodFrames; lastStreamFrame=millis();
    const unsigned long dt=lastStreamFrame-fpsPeriodStart;
    if(dt>=1000) {streamFps=1000.0f*fpsPeriodFrames/dt;fpsPeriodFrames=0;fpsPeriodStart=lastStreamFrame;}
}
static SemaphoreHandle_t cameraMutex=nullptr;
static SemaphoreHandle_t servoMutex=nullptr;
static httpd_handle_t httpServer=nullptr, streamServer=nullptr;
static int servoAngle=SERVO_DEFAULT_ANGLE;
static bool servoHolding=false;
static bool servoAttached=false;

static constexpr ledc_mode_t SERVO_LEDC_MODE = LEDC_LOW_SPEED_MODE;
static constexpr ledc_timer_t SERVO_LEDC_TIMER = LEDC_TIMER_2;
static constexpr ledc_channel_t SERVO_LEDC_CHANNEL = LEDC_CHANNEL_2;

static uint32_t angleToDuty(int angle) {
    if (angle < 0) angle = 0;
    if (angle > 180) angle = 180;
    uint32_t pulseUs = static_cast<uint32_t>(SERVO_MIN_US) +
                       (static_cast<uint32_t>(angle) * static_cast<uint32_t>(SERVO_MAX_US - SERVO_MIN_US)) / 180UL;
    // 14-bit resolution (16384 ticks) at 50 Hz (20000 us period)
    return (pulseUs * 16384UL) / 20000UL;
}

static void initServo() {
    servoMutex = xSemaphoreCreateMutex();
    ledc_timer_config_t tcfg = {};
    tcfg.speed_mode = SERVO_LEDC_MODE;
    tcfg.duty_resolution = LEDC_TIMER_14_BIT;
    tcfg.timer_num = SERVO_LEDC_TIMER;
    tcfg.freq_hz = 50;
    tcfg.clk_cfg = LEDC_AUTO_CLK;
    if (ledc_timer_config(&tcfg) != ESP_OK) {
        Serial.println("SERVO_TIMER_FAILED");
        return;
    }
    ledc_channel_config_t ccfg = {};
    ccfg.gpio_num = PIN_SERVO_TILT;
    ccfg.speed_mode = SERVO_LEDC_MODE;
    ccfg.channel = SERVO_LEDC_CHANNEL;
    ccfg.intr_type = LEDC_INTR_DISABLE;
    ccfg.timer_sel = SERVO_LEDC_TIMER;
    ccfg.duty = 0;
    ccfg.hpoint = 0;
    if (ledc_channel_config(&ccfg) != ESP_OK) {
        Serial.println("SERVO_CHANNEL_FAILED");
        return;
    }
    servoAttached = true;
    Serial.printf("SERVO_READY:GPIO%d (LEDC_TIMER_2 50Hz)\n", PIN_SERVO_TILT);
}

static bool moveServoSmooth(int targetAngle, bool hold) {
    if (!servoAttached || !servoMutex) return false;
    if (targetAngle < 0) targetAngle = 0;
    if (targetAngle > 180) targetAngle = 180;
    if (xSemaphoreTake(servoMutex, pdMS_TO_TICKS(3000)) != pdTRUE) return false;

    int cur = servoAngle;
    const int step = (targetAngle >= cur) ? 3 : -3;
    while (cur != targetAngle) {
        if ((step > 0 && cur + step >= targetAngle) || (step < 0 && cur + step <= targetAngle)) {
            cur = targetAngle;
        } else {
            cur += step;
        }
        ledc_set_duty(SERVO_LEDC_MODE, SERVO_LEDC_CHANNEL, angleToDuty(cur));
        ledc_update_duty(SERVO_LEDC_MODE, SERVO_LEDC_CHANNEL);
        delay(18);
    }
    servoAngle = targetAngle;
    servoHolding = hold;
    if (!hold) {
        delay(140);
        ledc_set_duty(SERVO_LEDC_MODE, SERVO_LEDC_CHANNEL, 0);
        ledc_update_duty(SERVO_LEDC_MODE, SERVO_LEDC_CHANNEL);
    }
    xSemaphoreGive(servoMutex);
    Serial.printf("SERVO_MOVE:angle=%d hold=%d\n", servoAngle, servoHolding ? 1 : 0);
    return true;
}


class Guard {
    bool locked_;
public:
    explicit Guard(unsigned ms=CAMERA_LOCK_MS)
        : locked_(cameraMutex && xSemaphoreTake(cameraMutex, pdMS_TO_TICKS(ms))==pdTRUE) {}
    ~Guard(){ if(locked_) xSemaphoreGive(cameraMutex); }
    explicit operator bool() const {return locked_;}
    Guard(const Guard&)=delete;
    Guard& operator=(const Guard&)=delete;
};
class Frame {
public:
    camera_fb_t* fb=nullptr;
    ~Frame(){if(fb) esp_camera_fb_return(fb);}
    Frame()=default;
    Frame(const Frame&)=delete;
    Frame& operator=(const Frame&)=delete;
};

static bool applyControls(sensor_t* s) {
    // Preserve user settings across preview/still reinitialization.
    if (!s) return false;
    int rc=0;
    rc |= s->set_brightness(s,controls.brightness);
    rc |= s->set_contrast(s,controls.contrast);
    rc |= s->set_saturation(s,controls.saturation);
    rc |= s->set_sharpness(s,controls.sharpness);
    rc |= s->set_whitebal(s,controls.awb);
    rc |= s->set_exposure_ctrl(s,controls.aec);
    rc |= s->set_gain_ctrl(s,controls.agc);
    if (!controls.aec) rc |= s->set_aec_value(s,controls.exposure);
    rc |= s->set_vflip(s,CAMERA_VFLIP);
    rc |= s->set_hmirror(s,CAMERA_HMIRROR);
    return rc==0;
}

// All camera/AF access occurs while holding cameraMutex (including frame lifetime).
// Reinitialize rather than down/up-sizing a DMA/PSRAM buffer allocated for another mode.
static bool initCamera(Profile target) {
    cameraReady=false;
    resetStreamStats();
    continuous=false;
    lastAf="NOT_REQUESTED";
    af.reset();
    active=target;
    if(cameraAllocated) {
        if (esp_camera_deinit()!=ESP_OK) {
            lastError="CAMERA_DEINIT_FAILED";
            return false;
        }
        cameraAllocated=false;
    }
    if(!psramFound()) {
        lastError="PSRAM_REQUIRED";
        return false;
    }
    camera_config_t c={};
    c.ledc_channel=LEDC_CHANNEL_0; c.ledc_timer=LEDC_TIMER_0;
    c.pin_d0=PIN_D0; c.pin_d1=PIN_D1; c.pin_d2=PIN_D2; c.pin_d3=PIN_D3;
    c.pin_d4=PIN_D4; c.pin_d5=PIN_D5; c.pin_d6=PIN_D6; c.pin_d7=PIN_D7;
    c.pin_xclk=PIN_XCLK; c.pin_pclk=PIN_PCLK; c.pin_vsync=PIN_VSYNC; c.pin_href=PIN_HREF;
    c.pin_sccb_sda=PIN_SDA; c.pin_sccb_scl=PIN_SCL;
    c.pin_pwdn=PIN_PWDN; c.pin_reset=PIN_RESET;
    c.xclk_freq_hz=XCLK_HZ;
    c.pixel_format=PIXFORMAT_JPEG;
    c.frame_size=target.size;
    c.jpeg_quality=target.quality;
    c.fb_location=CAMERA_FB_IN_PSRAM;
    c.fb_count=target.preview?2:1;
    c.grab_mode=target.preview?CAMERA_GRAB_LATEST:CAMERA_GRAB_WHEN_EMPTY;
    esp_err_t rc=esp_camera_init(&c);
    if(rc!=ESP_OK) {
        Serial.printf("CAMERA_INIT_FAILED 0x%x mode=%s\n",unsigned(rc),target.name);
        lastError="CAMERA_INIT_FAILED";
        return false;
    }
    cameraAllocated=true;
    sensor_t* s=esp_camera_sensor_get();
    if(!s || s->id.PID!=OV5640_PID) {
        lastError="EXPECTED_OV5640"; return false;
    }
    if(!applyControls(s)) {
        lastError="SENSOR_CONTROL_INIT_FAILED"; return false;
    }
    bool afOk=af.init(s);
    lastAf=afOk?"READY":af.error();
    cameraReady=true; // AF unavailable is explicit; raw capture is still available.
    lastError=afOk?"OK":"AF_INIT_FAILED";
    Serial.printf("MODE:%s %ux%u quality=%d AF=%s\n",active.name,active.width,active.height,
                  active.quality,lastAf);
    return true;
}
static bool ensureProfile(Profile p) {
    if(!cameraReady || active.size!=p.size || active.preview!=p.preview) return initCamera(p);
    if(active.quality!=p.quality) {
        sensor_t* s=esp_camera_sensor_get();
        if(!s || s->set_quality(s,p.quality)!=0) {lastError="JPEG_QUALITY_FAILED"; return false;}
        active.quality=p.quality;
    }
    return true;
}

static size_t jpegReader(void* arg,size_t index,uint8_t* dest,size_t len){
    auto* fb=static_cast<camera_fb_t*>(arg);
    if(index>=fb->len)return 0;
    if(len>fb->len-index)len=fb->len-index;
    if(dest)memcpy(dest,fb->buf+index,len);
    return len;
}
static bool discardPixels(void*,uint16_t,uint16_t,uint16_t,uint16_t,uint8_t*){return true;}
static bool frameValid(camera_fb_t* fb) {
    unsigned w=0,h=0;
    if(!fb || fb->format!=PIXFORMAT_JPEG ||
        !jpegDimensions(fb->buf,fb->len,w,h) || w!=active.width || h!=active.height)
        return false;
    // Full host decoding is mandatory for accepted still images.
    // This downsampled preview check preserves the original custom firmware's validation.
    if(active.preview && VERIFY_PREVIEW_JPEG &&
       esp_jpg_decode(fb->len,JPG_SCALE_8X,jpegReader,discardPixels,fb)!=ESP_OK)
        return false;
    return true;
}
static bool acquire(Frame& frame, unsigned tries=3) {
    for(unsigned i=0;i<tries;++i) {
        frame.fb=esp_camera_fb_get();
        if(frameValid(frame.fb)){++goodFrames; lastError=af.ready()?"OK":"AF_INIT_FAILED"; return true;}
        ++badFrames;
        if(frame.fb)esp_camera_fb_return(frame.fb);
        frame.fb=nullptr;
        delay(30);
    }
    lastError="JPEG_CAPTURE_FAILED";
    return false;
}
static void drainFrames(unsigned count) {
    for(unsigned i=0;i<count;++i) {
        camera_fb_t* fb=esp_camera_fb_get();
        if(fb)esp_camera_fb_return(fb);
        else {++badFrames; break;}
    }
}
static bool focusOnce() {
    if(!af.ready() || !af.single(AF_TIMEOUT_MS)) {
        lastAf=af.ready()?af.error():"AF_NOT_READY";
        continuous=false;
        return false;
    }
    continuous=false;
    // Completion status is not proof of optical sharpness.
    if(!af.pause()){lastAf=af.error();return false;}
    lastAf="FOCUS_REPORTED_LOCKED";
    return true;
}

static esp_err_t reply(httpd_req_t* r,const char* status,const char* msg) {
    httpd_resp_set_status(r,status);
    httpd_resp_set_type(r,"text/plain; charset=utf-8");
    httpd_resp_set_hdr(r,"Cache-Control","no-store");
    return httpd_resp_sendstr(r,msg);
}
static esp_err_t busy(httpd_req_t* r){return reply(r,"503 Service Unavailable","CAMERA_BUSY");}
static esp_err_t fail(httpd_req_t* r){return reply(r,"503 Service Unavailable",lastError);}
static esp_err_t bad(httpd_req_t* r){return reply(r,"400 Bad Request","INVALID_PARAMETERS");}
// 1 = present, 0 = absent, -1 = malformed/truncated.
static int query(httpd_req_t* r,const char* key,char* out,size_t count) {
    char buf[160]={};
    if(httpd_req_get_url_query_len(r)==0) return 0;
    if(httpd_req_get_url_query_len(r)>=sizeof(buf) ||
       httpd_req_get_url_query_str(r,buf,sizeof(buf))!=ESP_OK) return -1;
    esp_err_t rc=httpd_query_key_value(buf,key,out,count);
    if(rc==ESP_ERR_NOT_FOUND)return 0;
    return rc==ESP_OK?1:-1;
}
static bool parseInt(const char* s,int min,int max,int& out) {
    if(!s || !*s) return false;
    char* end=nullptr;
    long value=strtol(s,&end,10);
    if(!end || *end || value<min || value>max) return false;
    out=int(value); return true;
}
static bool selectPreview(const char* s, Profile& p) {
    if(!strcmp(s,"preview") || !strcmp(s,"preview_vga"))p=PREVIEW;
    else if(!strcmp(s,"preview_svga"))p=PREVIEW_SVGA;
    else if(!strcmp(s,"preview_hd"))p=PREVIEW_HD;
    else return false;
    return true;
}
static bool selectStill(const char* s, Profile& p) {
    if(!strcmp(s,"5MP") || !strcmp(s,"QSXGA")) p=STILL_5MP;
    else if(!strcmp(s,"UXGA"))p=STILL_UXGA;
    else if(!strcmp(s,"HD"))p=STILL_HD;
    else return false;
    return true;
}
static esp_err_t sendImage(httpd_req_t* r,Frame& f,const char* afState) {
    char width[12],height[12],quality[12];
    snprintf(width,sizeof(width),"%u",active.width);
    snprintf(height,sizeof(height),"%u",active.height);
    snprintf(quality,sizeof(quality),"%d",active.quality);
    httpd_resp_set_type(r,"image/jpeg");
    httpd_resp_set_hdr(r,"Cache-Control","no-store");
    httpd_resp_set_hdr(r,"Content-Disposition","inline; filename=reishi.jpg");
    httpd_resp_set_hdr(r,"X-Image-Width",width);
    httpd_resp_set_hdr(r,"X-Image-Height",height);
    httpd_resp_set_hdr(r,"X-JPEG-Quality",quality);
    httpd_resp_set_hdr(r,"X-AF-State",afState);
    return httpd_resp_send(r,reinterpret_cast<const char*>(f.fb->buf),f.fb->len);
}
static esp_err_t indexHandler(httpd_req_t* r) {
    httpd_resp_set_type(r,"text/html; charset=utf-8");
    return httpd_resp_send(r,INDEX_HTML,strlen(INDEX_HTML));
}
static esp_err_t statusHandler(httpd_req_t* r) {
    char json[920];
    {
        Guard g(1500); if(!g)return busy(r);
        snprintf(json,sizeof(json),
            "{\"version\":\"1.2.3-slave\",\"camera_ready\":%s,\"mode\":\"%s\",\"width\":%u,\"height\":%u,"
            "\"quality\":%d,\"af_ready\":%s,\"af_state\":\"%s\",\"af_status_register\":%d,"
            "\"continuous_af\":%s,\"good_frames\":%u,\"bad_frames\":%u,\"psram_bytes\":%lu,"
            "\"free_psram_bytes\":%lu,\"wifi_station_connected\":%s,\"last_error\":\"%s\","
            "\"preview\":%s,\"stream_frames\":%u,\"stream_fps\":%.2f,"
            "\"servo_pin\":%d,\"servo_angle\":%d,\"servo_hold\":%s}",
            cameraReady?"true":"false",active.name,active.width,active.height,active.quality,
            af.ready()?"true":"false",lastAf,af.ready()?af.status():-1,continuous?"true":"false",
            goodFrames,badFrames,(unsigned long)ESP.getPsramSize(),(unsigned long)ESP.getFreePsram(),
            WiFi.status()==WL_CONNECTED?"true":"false",lastError,
            active.preview?"true":"false",streamFrames,
            (lastStreamFrame && millis()-lastStreamFrame<3000)?double(streamFps):0.0,
            PIN_SERVO_TILT,servoAngle,servoHolding?"true":"false");
    }
    httpd_resp_set_type(r,"application/json");
    httpd_resp_set_hdr(r,"Cache-Control","no-store");
    return httpd_resp_sendstr(r,json);
}
static esp_err_t servoGetHandler(httpd_req_t* r) {
    char json[192];
    snprintf(json, sizeof(json),
        "{\"ok\":true,\"ready\":%s,\"pin\":%d,\"angle\":%d,\"hold\":%s,\"min_angle\":0,\"max_angle\":180}",
        servoAttached ? "true" : "false",
        PIN_SERVO_TILT,
        servoAngle,
        servoHolding ? "true" : "false");
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, json);
}
static esp_err_t servoPostHandler(httpd_req_t* r) {
    char val[16] = {};
    int angle = servoAngle;
    int hold = 1;
    int qa = query(r, "angle", val, sizeof(val));
    if (qa == 1) {
        if (!parseInt(val, 0, 180, angle)) return bad(r);
    }
    int qh = query(r, "hold", val, sizeof(val));
    if (qh < 0 || (qh == 1 && !parseInt(val, 0, 1, hold))) return bad(r);
    if (qa != 1 && qh != 1) return bad(r);

    if (qa != 1 && hold == 0) {
        if (!servoAttached || !servoMutex) return reply(r, "503 Service Unavailable", "SERVO_NOT_READY");
        if (xSemaphoreTake(servoMutex, pdMS_TO_TICKS(1500)) != pdTRUE) return busy(r);
        ledc_set_duty(SERVO_LEDC_MODE, SERVO_LEDC_CHANNEL, 0);
        ledc_update_duty(SERVO_LEDC_MODE, SERVO_LEDC_CHANNEL);
        servoHolding = false;
        xSemaphoreGive(servoMutex);
    } else if (!moveServoSmooth(angle, hold == 1)) {
        return reply(r, "503 Service Unavailable", "SERVO_BUSY");
    }

    char json[192];
    snprintf(json, sizeof(json),
        "{\"ok\":true,\"pin\":%d,\"angle\":%d,\"hold\":%s}",
        PIN_SERVO_TILT,
        servoAngle,
        servoHolding ? "true" : "false");
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, json);
}
static esp_err_t modeHandler(httpd_req_t* r) {
    char value[20]={};
    if(query(r,"value",value,sizeof(value))!=1)return bad(r);
    Profile p=PREVIEW;
    if(!selectPreview(value,p) && !selectStill(value,p))return bad(r);
    char quality[12]={};
    int q=query(r,"quality",quality,sizeof(quality));
    if(q<0 || (q==1 && !parseInt(quality,8,30,p.quality)))return bad(r);
    Guard g; if(!g)return busy(r);
    if(!ensureProfile(p))return fail(r);
    // Explicit mode selection ends previous stream (even at the same size).
    resetStreamStats();
    return reply(r,"200 OK","MODE_READY");
}
static esp_err_t stopStreamHandler(httpd_req_t* r) {
    Guard g; if(!g)return busy(r);
    resetStreamStats();
    return reply(r,"200 OK","STREAM_STOPPED");
}
static esp_err_t captureHandler(httpd_req_t* r) {
    Guard g; if(!g)return busy(r);
    if(!cameraReady)return fail(r);
    Frame frame;
    if(!acquire(frame))return fail(r);
    return sendImage(r,frame,"NOT_REQUESTED");
}
static esp_err_t shotHandler(httpd_req_t* r) {
    Profile p=STILL_5MP;
    char val[20]={};
    int q=query(r,"size",val,sizeof(val));
    if(q<0 || (q==1 && !selectStill(val,p)))return bad(r);
    q=query(r,"quality",val,sizeof(val));
    if(q<0 || (q==1 && !parseInt(val,8,30,p.quality)))return bad(r);
    int focus=1;
    q=query(r,"focus",val,sizeof(val));
    if(q<0 || (q==1 && !parseInt(val,0,1,focus)))return bad(r);
    Guard g; if(!g)return busy(r);
    if(!ensureProfile(p))return fail(r);
    drainFrames(2); // sensor/exposure settling after switching or gantry motion
    delay(SETTLE_MS);
    if(focus) {
        if(!focusOnce())return reply(r,"422 Unprocessable Entity",lastAf);
        delay(SETTLE_MS);
        drainFrames(2);
    } else if(continuous) {
        if(!af.pause())return reply(r,"422 Unprocessable Entity",af.error());
        continuous=false;
    }
    Frame frame;
    if(!acquire(frame))return fail(r);
    return sendImage(r,frame,focus?lastAf:"NOT_REQUESTED");
}
static esp_err_t afHandler(httpd_req_t* r) {
    Guard g;if(!g)return busy(r);
    if(!cameraReady)return fail(r);
    drainFrames(1);
    if(!focusOnce())return reply(r,"422 Unprocessable Entity",lastAf);
    drainFrames(2);
    return reply(r,"200 OK",lastAf);
}
static esp_err_t continuousHandler(httpd_req_t* r) {
    Guard g;if(!g)return busy(r);
    if(!cameraReady)return fail(r);
    continuous=af.continuous();
    lastAf=continuous?"CONTINUOUS":af.error();
    return reply(r,continuous?"200 OK":"422 Unprocessable Entity",lastAf);
}
static esp_err_t pauseHandler(httpd_req_t* r) {
    Guard g;if(!g)return busy(r);
    if(!cameraReady)return fail(r);
    if(!af.pause()) {lastAf=af.error();return reply(r,"422 Unprocessable Entity",lastAf);}
    continuous=false; lastAf="PAUSED";
    return reply(r,"200 OK",lastAf);
}
static esp_err_t recoveryHandler(httpd_req_t* r) {
    Guard g;if(!g)return busy(r);
    if(!initCamera(active))return fail(r);
    return reply(r,"200 OK","CAMERA_REINITIALIZED");
}
static esp_err_t controlHandler(httpd_req_t* r) {
    char var[24]={},val[24]={};
    if(query(r,"var",var,sizeof(var))!=1 || query(r,"val",val,sizeof(val))!=1)return bad(r);
    Guard g;if(!g)return busy(r);
    if(!cameraReady)return fail(r);
    sensor_t* s=esp_camera_sensor_get();
    if(!s)return fail(r);
    int v=0,rc=-1;
    if(!strcmp(var,"quality")) {
        if(!parseInt(val,8,30,v))return bad(r);
        rc=s->set_quality(s,v); if(!rc)active.quality=v;
    } else if(!strcmp(var,"brightness") || !strcmp(var,"contrast") ||
              !strcmp(var,"saturation") || !strcmp(var,"sharpness")) {
        if(!parseInt(val,-2,2,v))return bad(r);
        if(!strcmp(var,"brightness")) {rc=s->set_brightness(s,v);if(!rc)controls.brightness=v;}
        else if(!strcmp(var,"contrast")) {rc=s->set_contrast(s,v);if(!rc)controls.contrast=v;}
        else if(!strcmp(var,"saturation")) {rc=s->set_saturation(s,v);if(!rc)controls.saturation=v;}
        else {rc=s->set_sharpness(s,v);if(!rc)controls.sharpness=v;}
    } else if(!strcmp(var,"awb") || !strcmp(var,"aec") || !strcmp(var,"agc")) {
        if(!parseInt(val,0,1,v))return bad(r);
        if(!strcmp(var,"awb")) {rc=s->set_whitebal(s,v);if(!rc)controls.awb=v;}
        else if(!strcmp(var,"aec")) {
            rc=s->set_exposure_ctrl(s,v);
            if(!rc){controls.aec=v;if(!v)rc=s->set_aec_value(s,controls.exposure);}
        } else {rc=s->set_gain_ctrl(s,v);if(!rc)controls.agc=v;}
    } else if(!strcmp(var,"exposure")) {
        if(!parseInt(val,0,1200,v) || controls.aec)return bad(r);
        rc=s->set_aec_value(s,v);if(!rc)controls.exposure=v;
    } else return bad(r);
    if(rc) return reply(r,"422 Unprocessable Entity","SENSOR_CONTROL_FAILED");
    drainFrames(2);
    return reply(r,"200 OK","CONTROL_OK");
}

static const char* boundary="\r\n--reishiFrame\r\n";
static esp_err_t streamHandler(httpd_req_t* r) {
    // A separate HTTP server prevents a stream from occupying the command server.
    uint32_t generation;
    {
        Guard g(1000);
        if(!g)return busy(r);
        if(!cameraReady || !active.preview)
            return reply(r,"409 Conflict","SELECT_PREVIEW_MODE");
        resetStreamStats();
        generation=streamGeneration;
    }
    httpd_resp_set_type(r,"multipart/x-mixed-replace;boundary=reishiFrame");
    httpd_resp_set_hdr(r,"Cache-Control","no-store");
    unsigned failures=0;
    for(;;){
        bool stop=false;
        {
            Guard g(1000);
            if(!g){if(++failures>=10)return ESP_FAIL;}
            else if(!cameraReady || !active.preview || generation!=streamGeneration)stop=true;
            else {
                Frame f;
                if(!acquire(f,1)){if(++failures>=5)return ESP_FAIL;}
                else {
                    char hdr[80];
                    int n=snprintf(hdr,sizeof(hdr),"Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n",
                                   unsigned(f.fb->len));
                    if(n<0 || n>=int(sizeof(hdr)) ||
                       httpd_resp_send_chunk(r,boundary,strlen(boundary))!=ESP_OK ||
                       httpd_resp_send_chunk(r,hdr,n)!=ESP_OK ||
                       httpd_resp_send_chunk(r,reinterpret_cast<const char*>(f.fb->buf),f.fb->len)!=ESP_OK)
                        return ESP_FAIL;
                    markStreamFrame();
                    failures=0;
                }
            }
        } // frame returned AND mutex released before the next iteration
        if(stop)return httpd_resp_send_chunk(r,nullptr,0);
        delay(PREVIEW_INTERVAL_MS);
    }
}
static void startServers() {
    httpd_config_t c=HTTPD_DEFAULT_CONFIG();
    c.server_port=80;c.ctrl_port=32768;c.stack_size=8192;c.max_uri_handlers=24;c.max_resp_headers=12;
    c.lru_purge_enable=true;c.send_wait_timeout=8;c.recv_wait_timeout=5;
    httpd_uri_t routes[]={
        {"/",HTTP_GET,indexHandler,nullptr},
        {"/status",HTTP_GET,statusHandler,nullptr},
        {"/wifi",HTTP_GET,wifiStatusHandler,nullptr},
        {"/wifi",HTTP_POST,wifiSetupHandler,nullptr},
        {"/api/v1/wifi",HTTP_POST,wifiSetupHandler,nullptr},
        {"/wifi/scan",HTTP_GET,wifiScanHandler,nullptr},
        {"/wifi/reset",HTTP_POST,wifiResetHandler,nullptr},
        {"/generate_204",HTTP_GET,captivePortalHandler,nullptr},
        {"/hotspot-detect.html",HTTP_GET,captivePortalHandler,nullptr},
        {"/connecttest.txt",HTTP_GET,captivePortalHandler,nullptr},
        {"/redirect",HTTP_GET,captivePortalHandler,nullptr},
        {"/capture",HTTP_GET,captureHandler,nullptr},
        {"/mode",HTTP_POST,modeHandler,nullptr},
        {"/stream_stop",HTTP_POST,stopStreamHandler,nullptr},
        {"/shot",HTTP_POST,shotHandler,nullptr},
        {"/af",HTTP_POST,afHandler,nullptr},
        {"/af_continuous",HTTP_POST,continuousHandler,nullptr},
        {"/af_off",HTTP_POST,pauseHandler,nullptr},
        {"/control",HTTP_POST,controlHandler,nullptr},
        {"/recover",HTTP_POST,recoveryHandler,nullptr},
        {"/servo",HTTP_GET,servoGetHandler,nullptr},
        {"/servo",HTTP_POST,servoPostHandler,nullptr},
    };
    if(httpd_start(&httpServer,&c)==ESP_OK){
        for(auto& route:routes) if(httpd_register_uri_handler(httpServer,&route)!=ESP_OK)
            Serial.printf("ROUTE_REGISTER_FAILED:%s\n",route.uri);
    }else Serial.println("HTTP_START_FAILED");
    c.server_port=81;c.ctrl_port=32769;c.send_wait_timeout=3;c.recv_wait_timeout=3;
    httpd_uri_t stream={"/stream",HTTP_GET,streamHandler,nullptr};
    if(httpd_start(&streamServer,&c)==ESP_OK) {
        if(httpd_register_uri_handler(streamServer,&stream)!=ESP_OK)Serial.println("STREAM_ROUTE_FAILED");
    }else Serial.println("STREAM_START_FAILED");
}
void setup() {
    Serial.begin(115200);
    delay(300);
    Serial.println("REISHICAM_SLAVE_1.2.3");
    cameraMutex=xSemaphoreCreateMutex();
    if(!cameraMutex){Serial.println("MUTEX_ALLOC_FAILED");return;}
    initServo();
    {Guard g;if(g)initCamera(PREVIEW);}
    setupNetwork();
    // Status and recovery remain accessible even if camera initialization fails.
    startServers();
}
void loop() {
    pollNetwork();
    delay(100);
}
