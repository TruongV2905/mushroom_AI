#pragma once
#include "esp_http_server.h"

void setupNetwork();
void pollNetwork();
esp_err_t wifiSetupHandler(httpd_req_t* request);
esp_err_t wifiStatusHandler(httpd_req_t* request);
esp_err_t wifiScanHandler(httpd_req_t* request);
esp_err_t wifiResetHandler(httpd_req_t* request);
esp_err_t captivePortalHandler(httpd_req_t* request);
