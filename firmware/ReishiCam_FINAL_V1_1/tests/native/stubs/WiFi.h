#pragma once
enum {WIFI_AP_STA,WIFI_AP,WL_CONNECTED};
struct WiFiType{
    void mode(int){} void setSleep(bool){} bool softAP(const char*,const char*){return true;}
    const char* softAPIP(){return "192.168.4.1";} const char* localIP(){return "10.0.0.20";}
    void setAutoReconnect(bool){}void begin(const char*,const char*){}int status(){return WL_CONNECTED;}
    bool reconnect(){return true;}
};
extern WiFiType WiFi;
