#include <cassert>
#include <map>
#include <string>
#include <vector>
#include <iostream>
#include <cstring>
#include "Arduino.h"
#include "WiFi.h"
#include "esp_camera.h"
#include "esp_http_server.h"
#include "esp_jpg_decode.h"
#include "freertos/semphr.h"

// Mock hardware and HTTP transport: execute the real firmware handlers on host C++.
unsigned long mockMillis=0; SerialType Serial; ESPType ESP; WiFiType WiFi;
static int registers[65536];
static bool allocated=false,locked=false,failInit=false,failAf=false,badImage=false;
static int initCount=0,deinitCount=0,frames=0,returned=0;
static camera_config_t cfg;
static sensor_t sensor;
static std::vector<uint8_t> jpeg;
static camera_fb_t frame;
static std::map<std::string,httpd_uri_t> routes;
static int readRegister(sensor_t*,int reg,int){return registers[reg];}
static int writeRegister(sensor_t*,int reg,int,int val){
    if(failAf && reg==0x8000)return -1;
    registers[reg]=val;
    if(reg==0x3000 && val==0)registers[0x3029]=0x70;
    if(reg==0x3022 && val){registers[0x3023]=0; if(val==3)registers[0x3029]=0x10;}
    return 0;
}
static int control(sensor_t*,int){return 0;}
esp_err_t esp_camera_init(const camera_config_t* c){
    assert(locked && !allocated);
    if(failInit)return ESP_FAIL;
    allocated=true;cfg=*c;++initCount;
    registers[0x300a]=0x56;registers[0x300b]=0x40;
    sensor.id.PID=OV5640_PID;sensor.get_reg=readRegister;sensor.set_reg=writeRegister;
    sensor.set_brightness=sensor.set_contrast=sensor.set_saturation=sensor.set_sharpness=
    sensor.set_whitebal=sensor.set_exposure_ctrl=sensor.set_gain_ctrl=sensor.set_aec_value=
    sensor.set_vflip=sensor.set_hmirror=sensor.set_quality=control;
    return ESP_OK;
}
esp_err_t esp_camera_deinit(){assert(locked && allocated);assert(frames==returned);allocated=false;++deinitCount;return ESP_OK;}
sensor_t* esp_camera_sensor_get(){assert(locked);return allocated?&sensor:nullptr;}
camera_fb_t* esp_camera_fb_get(){
    assert(locked&&allocated&&frames==returned);
    unsigned w=640,h=480;
    if(cfg.frame_size==FRAMESIZE_SVGA){w=800;h=600;}
    if(cfg.frame_size==FRAMESIZE_HD){w=1280;h=720;}
    if(cfg.frame_size==FRAMESIZE_UXGA){w=1600;h=1200;}
    if(cfg.frame_size==FRAMESIZE_QSXGA){w=2560;h=1920;}
    if(badImage)w=160;
    // Minimal structural JPEG fixture for MCU marker validation, not a decodable photograph.
    jpeg={0xff,0xd8,0xff,0xc0,0,0x0b,8,uint8_t(h>>8),uint8_t(h),uint8_t(w>>8),uint8_t(w),
          1,1,0x11,0,0xff,0xda,0,8,1,1,0,0,0x3f,0,0xab,0xff,0xd9};
    frame={jpeg.data(),jpeg.size(),PIXFORMAT_JPEG};++frames;
    return &frame;
}
void esp_camera_fb_return(camera_fb_t* f){assert(locked&&f==&frame&&frames==returned+1);++returned;}
SemaphoreHandle_t xSemaphoreCreateMutex(){return reinterpret_cast<void*>(1);}
int xSemaphoreTake(SemaphoreHandle_t,unsigned){assert(!locked);locked=true;return pdTRUE;}
void xSemaphoreGive(SemaphoreHandle_t){assert(locked);assert(frames==returned);locked=false;}
esp_err_t esp_jpg_decode(size_t,int,size_t(*)(void*,size_t,uint8_t*,size_t),bool(*)(void*,uint16_t,uint16_t,uint16_t,uint16_t,uint8_t*),void*){return ESP_OK;}
esp_err_t httpd_resp_set_status(httpd_req_t* r,const char* s){r->status=s;return ESP_OK;}
esp_err_t httpd_resp_set_type(httpd_req_t* r,const char* s){r->type=s;return ESP_OK;}
esp_err_t httpd_resp_set_hdr(httpd_req_t* r,const char* k,const char* s){r->headers[k]=s;return ESP_OK;}
esp_err_t httpd_resp_sendstr(httpd_req_t* r,const char* s){r->body=s;return ESP_OK;}
esp_err_t httpd_resp_send(httpd_req_t* r,const char* s,ssize_t n){r->body.assign(s,n);return ESP_OK;}
static int allowedChunks=0;
esp_err_t httpd_resp_send_chunk(httpd_req_t*,const char*,ssize_t){
    if(allowedChunks<=0)return ESP_FAIL;
    --allowedChunks;mockMillis+=100;return ESP_OK;
}
size_t httpd_req_get_url_query_len(httpd_req_t* r){return r->query.size();}
esp_err_t httpd_req_get_url_query_str(httpd_req_t* r,char* s,size_t n){
    if(r->query.size()>=n)return ESP_FAIL;
    memcpy(s,r->query.c_str(),r->query.size()+1);return ESP_OK;
}
esp_err_t httpd_query_key_value(const char* buf,const char* key,char* out,size_t n){
    std::string input(buf), k(key);size_t from=0;
    while(from<input.size()){
        size_t end=input.find('&',from);if(end==std::string::npos)end=input.size();
        std::string chunk=input.substr(from,end-from);
        size_t eq=chunk.find('=');
        if(eq!=std::string::npos&&chunk.substr(0,eq)==k){
            std::string val=chunk.substr(eq+1);if(val.size()>=n)return ESP_FAIL;
            memcpy(out,val.c_str(),val.size()+1);return ESP_OK;
        }from=end+1;
    }return ESP_ERR_NOT_FOUND;
}
esp_err_t httpd_start(httpd_handle_t* out,const httpd_config_t*){*out=reinterpret_cast<void*>(1);return ESP_OK;}
esp_err_t httpd_register_uri_handler(httpd_handle_t,const httpd_uri_t* route){routes[route->uri]=*route;return ESP_OK;}

void setupNetwork() {}
void pollNetwork() {}
esp_err_t wifiStatusHandler(httpd_req_t*) {return ESP_OK;}
esp_err_t wifiSetupHandler(httpd_req_t*) {return ESP_OK;}
esp_err_t wifiScanHandler(httpd_req_t*) {return ESP_OK;}
esp_err_t wifiResetHandler(httpd_req_t*) {return ESP_OK;}
esp_err_t captivePortalHandler(httpd_req_t*) {return ESP_OK;}
extern void setup();
static httpd_req_t req(const char* path,const char* query=""){
    httpd_req_t r;r.query=query;routes.at(path).handler(&r);assert(!locked);assert(frames==returned);return r;
}
int main(){
    setup();assert(initCount==1 && cfg.frame_size==FRAMESIZE_VGA && cfg.fb_count==2);
    assert(routes.at("/shot").method==HTTP_POST);
    auto status=req("/status");assert(status.body.find("\"camera_ready\":true")!=std::string::npos);
    auto preview=req("/capture");assert(preview.status=="200 OK"&&preview.headers["X-Image-Width"]=="640");
    // Change to full-size mode; only one PSRAM frame buffer for still capture.
    auto full=req("/shot","size=5MP&quality=10&focus=1");
    assert(full.status=="200 OK"&&full.headers["X-Image-Width"]=="2560"&&full.headers["X-AF-State"]=="FOCUS_REPORTED_LOCKED");
    assert(initCount==2&&deinitCount==1&&cfg.fb_count==1);
    auto again=req("/shot","size=5MP&quality=12");assert(again.status=="200 OK"&&initCount==2);
    assert(again.headers["X-JPEG-Quality"]=="12");
    assert(req("/stream").status=="409 Conflict");
    assert(req("/shot","size=BAD").status=="400 Bad Request");
    assert(req("/shot","quality=0").status=="400 Bad Request");
    assert(req("/shot","quality=123456789012345678901234").status=="400 Bad Request");
    assert(req("/shot","focus=3").status=="400 Bad Request");
    assert(req("/control","var=brightness&val=3").status=="400 Bad Request");
    assert(req("/control","var=brightness&val=1").status=="200 OK");
    badImage=true;
    assert(req("/shot","size=5MP").status=="503 Service Unavailable");
    badImage=false;
    assert(req("/mode","value=preview").status=="200 OK"&&cfg.fb_count==2);
    req("/stream");assert(frames==returned);
    failInit=true;
    assert(req("/shot","size=UXGA").status=="503 Service Unavailable");
    assert(req("/capture").status=="503 Service Unavailable");
    failInit=false;assert(req("/recover").status=="200 OK");
    failAf=true;
    assert(req("/shot","size=HD").status=="422 Unprocessable Entity");
    auto diagnostic=req("/shot","size=HD&focus=0");assert(diagnostic.status=="200 OK"&&diagnostic.headers["X-AF-State"]=="NOT_REQUESTED");
    failAf=false;assert(req("/recover").status=="200 OK");
    assert(req("/shot","size=HD").status=="200 OK");
    int before=initCount;
    assert(req("/mode","value=preview_hd").status=="200 OK");
    assert(initCount==before+1 && cfg.fb_count==2 && cfg.frame_size==FRAMESIZE_HD);
    assert(req("/capture").headers["X-Image-Width"]=="1280");
    auto hdshot=req("/shot","size=HD");
    assert(hdshot.status=="200 OK" && cfg.fb_count==1 && initCount==before+2);
    assert(req("/stream").status=="409 Conflict");
    assert(req("/mode","value=preview_svga&quality=18").status=="200 OK");
    assert(cfg.frame_size==FRAMESIZE_SVGA && cfg.fb_count==2);
    assert(req("/capture").headers["X-Image-Width"]=="800");
    allowedChunks=12;
    req("/stream");
    auto liveStatus=req("/status");
    assert(liveStatus.body.find("\"stream_frames\":4")!=std::string::npos);
    assert(liveStatus.body.find("\"stream_fps\":0.00")==std::string::npos);
    assert(req("/stream_stop").status=="200 OK");
    assert(req("/status").body.find("\"stream_frames\":0")!=std::string::npos);
    assert(req("/mode","value=preview_vga").status=="200 OK");
    assert(cfg.frame_size==FRAMESIZE_VGA);
    assert(req("/mode","value=preview_hd&quality=100").status=="400 Bad Request");
    std::cout<<"PASS: firmware HTTP handlers and profile lifecycle (mock hardware); 5MP, strict AF, bad JPEG, invalid parameters, recovery\n";
}
