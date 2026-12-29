#pragma once
#include "esp_camera.h"
#include <stddef.h>
#include <sys/types.h>
#include <string>
#include <map>
using httpd_handle_t = void*;
struct httpd_req_t {std::string query,status="200 OK",type,body;std::map<std::string,std::string> headers;};
enum httpd_method_t {HTTP_GET, HTTP_POST};
struct httpd_uri_t{const char* uri;httpd_method_t method;esp_err_t (*handler)(httpd_req_t*);void* user_ctx;};
struct httpd_config_t{int server_port,ctrl_port,stack_size,max_uri_handlers,max_resp_headers;bool lru_purge_enable;int send_wait_timeout,recv_wait_timeout;};
inline httpd_config_t HTTPD_DEFAULT_CONFIG(){return {};}
esp_err_t httpd_resp_set_status(httpd_req_t*,const char*);
esp_err_t httpd_resp_set_type(httpd_req_t*,const char*);
esp_err_t httpd_resp_set_hdr(httpd_req_t*,const char*,const char*);
esp_err_t httpd_resp_sendstr(httpd_req_t*,const char*);
esp_err_t httpd_resp_send(httpd_req_t*,const char*,ssize_t);
esp_err_t httpd_resp_send_chunk(httpd_req_t*,const char*,ssize_t);
esp_err_t httpd_req_get_url_query_str(httpd_req_t*,char*,size_t);
size_t httpd_req_get_url_query_len(httpd_req_t*);
esp_err_t httpd_query_key_value(const char*,const char*,char*,size_t);
esp_err_t httpd_start(httpd_handle_t*,const httpd_config_t*);
esp_err_t httpd_register_uri_handler(httpd_handle_t,const httpd_uri_t*);
