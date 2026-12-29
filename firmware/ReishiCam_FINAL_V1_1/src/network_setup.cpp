#include <Arduino.h>
#include <WiFi.h>
#include <DNSServer.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <atomic>
#include <algorithm>
#include <cstring>
#include <lwip/sockets.h>
#include "network_setup.h"
#include "settings.h"

struct Credentials {
    char ssid[33];
    char password[65];
};

struct ScanItem {
    char ssid[33];
    int rssi;
    bool open;
};

static Credentials saved{}, candidate{};
static QueueHandle_t requests = nullptr;
static SemaphoreHandle_t netMutex = nullptr;
static DNSServer dnsServer;
static Preferences prefs;

static bool storageReady = false;
static bool testing = false;
static bool apActive = false;
static bool mdnsActive = false;
static bool apShutdownPending = false;
static bool resetRequested = false;

static unsigned long joinStartedAt = 0;
static unsigned long lastRetryAt = 0;
static unsigned long apShutdownAt = 0;
static unsigned long disconnectedSince = 0;
static unsigned long buttonPressedSince = 0;

enum Result { Idle, Joining, Joined, Failed, StorageError };
static std::atomic<int> result{Idle};

static void jsonEscape(const char* src, char* dst, size_t dstSize) {
    if (!dstSize) return;
    size_t j = 0;
    for (size_t i = 0; src && src[i] && j + 2 < dstSize; ++i) {
        unsigned char ch = static_cast<unsigned char>(src[i]);
        if (ch == '"' || ch == '\\') {
            if (j + 3 >= dstSize) break;
            dst[j++] = '\\';
            dst[j++] = static_cast<char>(ch);
        } else if (ch >= 0x20) {
            dst[j++] = static_cast<char>(ch);
        }
    }
    dst[j] = '\0';
}

static bool extractJsonField(const char* json, const char* key, char* out, size_t outSize) {
    if (!json || !key || !out || !outSize) return false;
    char pattern[32];
    snprintf(pattern, sizeof(pattern), "\"%s\"", key);
    const char* p = strstr(json, pattern);
    if (!p) return false;
    p += strlen(pattern);
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') ++p;
    if (*p != ':') return false;
    ++p;
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') ++p;
    if (*p != '"') return false;
    ++p;
    size_t j = 0;
    while (*p && *p != '"') {
        if (*p == '\\' && p[1]) ++p;
        if (j + 1 >= outSize) return false;
        out[j++] = *p++;
    }
    if (*p != '"') return false;
    out[j] = '\0';
    return true;
}

static bool viaAccessPoint(httpd_req_t* r) {
    if (!apActive) return false;
    sockaddr_storage addr{};
    socklen_t size = sizeof(addr);
    if (getsockname(httpd_req_to_sockfd(r), reinterpret_cast<sockaddr*>(&addr), &size) != 0) return false;
    uint32_t ap = WiFi.softAPIP();
    if (addr.ss_family == AF_INET)
        return reinterpret_cast<const sockaddr_in*>(&addr)->sin_addr.s_addr == ap;
    if (addr.ss_family == AF_INET6) {
        const auto& ip = reinterpret_cast<const sockaddr_in6*>(&addr)->sin6_addr;
        constexpr uint8_t mappedPrefix[12] = {0,0,0,0,0,0,0,0,0,0,0xff,0xff};
        return memcmp(ip.s6_addr, mappedPrefix, 12) == 0 && memcmp(ip.s6_addr + 12, &ap, 4) == 0;
    }
    return false;
}

static void startSetupAp() {
    if (apActive) return;
    WiFi.mode(WIFI_AP_STA);
    WiFi.setSleep(false);
    if (WiFi.softAP(AP_SSID, AP_PASS)) {
        apActive = true;
        apShutdownPending = false;
        dnsServer.setErrorReplyCode(DNSReplyCode::NoError);
        dnsServer.start(53, "*", WiFi.softAPIP());
        Serial.print("AP_URL:http://");
        Serial.println(WiFi.softAPIP());
    } else {
        Serial.println("AP_START_FAILED");
    }
}

static void stopSetupAp() {
    if (!apActive) return;
    dnsServer.stop();
    WiFi.softAPdisconnect(true);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    apActive = false;
    apShutdownPending = false;
    Serial.println("AP_STOPPED:STA_ONLY");
}

static void ensureMdns() {
    if (mdnsActive) return;
    if (MDNS.begin(MDNS_HOST)) {
        MDNS.addService("http", "tcp", 80);
        MDNS.addService("reishicam-stream", "tcp", 81);
        mdnsActive = true;
        Serial.printf("MDNS_URL:http://%s.local\n", MDNS_HOST);
    }
}

static void stopMdns() {
    if (!mdnsActive) return;
    MDNS.end();
    mdnsActive = false;
}

static void clearSavedWifiAndEnterAp() {
    if (storageReady) {
        prefs.remove("wifi");
    }
    memset(&saved, 0, sizeof(saved));
    memset(&candidate, 0, sizeof(candidate));
    testing = false;
    apShutdownPending = false;
    result = Idle;
    stopMdns();
    WiFi.disconnect(false, true);
    startSetupAp();
    disconnectedSince = millis();
    Serial.println("WIFI_RESET:SETUP_AP_READY");
}

esp_err_t captivePortalHandler(httpd_req_t* r) {
    if (viaAccessPoint(r)) {
        httpd_resp_set_status(r, "302 Found");
        httpd_resp_set_hdr(r, "Location", "http://192.168.4.1/");
        httpd_resp_set_hdr(r, "Cache-Control", "no-store");
        return httpd_resp_send(r, nullptr, 0);
    }
    httpd_resp_set_status(r, "204 No Content");
    return httpd_resp_send(r, nullptr, 0);
}

esp_err_t wifiStatusHandler(httpd_req_t* r) {
    const char* states[] = {"idle", "joining", "joined", "failed", "storage"};
    bool connected = WiFi.status() == WL_CONNECTED && uint32_t(WiFi.localIP()) != 0;
    String ip = connected ? WiFi.localIP().toString() : String("");
    String connSsid = connected ? WiFi.SSID() : String("");

    char savedEsc[70]{}, connEsc[70]{}, apSsidEsc[70]{};
    if (netMutex) xSemaphoreTake(netMutex, pdMS_TO_TICKS(500));
    jsonEscape(saved.ssid, savedEsc, sizeof(savedEsc));
    bool apNow = apActive;
    bool pendingOff = apShutdownPending;
    unsigned long remainMs = (pendingOff && apShutdownAt > millis()) ? (apShutdownAt - millis()) : 0;
    if (netMutex) xSemaphoreGive(netMutex);

    jsonEscape(connSsid.c_str(), connEsc, sizeof(connEsc));
    jsonEscape(AP_SSID, apSsidEsc, sizeof(apSsidEsc));

    char response[512];
    snprintf(
        response,
        sizeof(response),
        "{\"setup\":%s,\"ap_active\":%s,\"ap_ssid\":\"%s\",\"state\":\"%s\","
        "\"saved_ssid\":\"%s\",\"connected_ssid\":\"%s\",\"ip\":\"%s\","
        "\"hostname\":\"%s.local\",\"lan_url\":\"%s%s\","
        "\"stream_url\":\"%s%s%s\",\"ap_off_in_ms\":%lu}",
        viaAccessPoint(r) ? "true" : "false",
        apNow ? "true" : "false",
        apSsidEsc,
        states[result.load()],
        savedEsc,
        connEsc,
        ip.c_str(),
        MDNS_HOST,
        connected ? "http://" : "",
        ip.c_str(),
        connected ? "http://" : "",
        ip.c_str(),
        connected ? ":81/stream" : "",
        remainMs
    );
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, response);
}

esp_err_t wifiScanHandler(httpd_req_t* r) {
    int n = WiFi.scanNetworks(false, false);
    ScanItem items[16]{};
    int count = 0;

    for (int i = 0; i < n; ++i) {
        String s = WiFi.SSID(i);
        if (s.length() == 0 || s.length() > 32) continue;
        int rssi = WiFi.RSSI(i);
        bool open = (WiFi.encryptionType(i) == WIFI_AUTH_OPEN);

        int existing = -1;
        for (int k = 0; k < count; ++k) {
            if (strcmp(items[k].ssid, s.c_str()) == 0) {
                existing = k;
                break;
            }
        }
        if (existing >= 0) {
            if (rssi > items[existing].rssi) {
                items[existing].rssi = rssi;
                items[existing].open = open;
            }
        } else if (count < 16) {
            strlcpy(items[count].ssid, s.c_str(), sizeof(items[count].ssid));
            items[count].rssi = rssi;
            items[count].open = open;
            ++count;
        }
    }
    WiFi.scanDelete();

    std::sort(items, items + count, [](const ScanItem& a, const ScanItem& b) {
        return a.rssi > b.rssi;
    });

    char buf[1600];
    size_t pos = 0;
    pos += snprintf(buf + pos, sizeof(buf) - pos, "{\"networks\":[");
    for (int i = 0; i < count && pos + 110 < sizeof(buf); ++i) {
        char esc[70];
        jsonEscape(items[i].ssid, esc, sizeof(esc));
        pos += snprintf(
            buf + pos,
            sizeof(buf) - pos,
            "%s{\"ssid\":\"%s\",\"rssi\":%d,\"open\":%s}",
            i ? "," : "",
            esc,
            items[i].rssi,
            items[i].open ? "true" : "false"
        );
    }
    snprintf(buf + pos, sizeof(buf) - pos, "]}");
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, buf);
}

esp_err_t wifiSetupHandler(httpd_req_t* r) {
    char header[4]{};
    if (!viaAccessPoint(r) ||
        httpd_req_get_hdr_value_str(r, "X-Reishi-Setup", header, sizeof(header)) != ESP_OK ||
        strcmp(header, "1") != 0) {
        return httpd_resp_send_err(r, HTTPD_403_FORBIDDEN, "Connect to ReishiCam setup Wi-Fi first");
    }

    uint8_t body[224]{};
    size_t n = r->content_len;
    if (n < 2 || n >= sizeof(body)) {
        return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid payload length");
    }
    for (size_t offset = 0; offset < n;) {
        int count = httpd_req_recv(r, reinterpret_cast<char*>(body + offset), n - offset);
        if (count <= 0) return ESP_FAIL;
        offset += count;
    }
    body[n] = 0;

    Credentials input{};
    char contentType[40]{};
    bool isJson = (httpd_req_get_hdr_value_str(r, "Content-Type", contentType, sizeof(contentType)) == ESP_OK &&
                   strstr(contentType, "json") != nullptr) ||
                  body[0] == '{';

    if (isJson) {
        const char* text = reinterpret_cast<const char*>(body);
        if (!extractJsonField(text, "ssid", input.ssid, sizeof(input.ssid))) {
            return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Missing SSID");
        }
        extractJsonField(text, "password", input.password, sizeof(input.password));
        size_t ssidLen = strlen(input.ssid);
        size_t passLen = strlen(input.password);
        if (!ssidLen || ssidLen > 32) {
            return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid SSID");
        }
        if ((passLen && passLen < 8) || passLen > 64) {
            return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid password length");
        }
    } else {
        size_t ssidLen = body[0];
        if (!ssidLen || ssidLen > 32 || ssidLen + 1 > n || memchr(body + 1, 0, n - 1)) {
            return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid SSID");
        }
        size_t passLen = n - 1 - ssidLen;
        if ((passLen && passLen < 8) || passLen > 64) {
            return httpd_resp_send_err(r, HTTPD_400_BAD_REQUEST, "Invalid password length");
        }
        memcpy(input.ssid, body + 1, ssidLen);
        memcpy(input.password, body + 1 + ssidLen, passLen);
    }

    if (!storageReady || !requests) {
        return httpd_resp_send_err(r, HTTPD_500_INTERNAL_SERVER_ERROR, "Storage unavailable");
    }
    if (result.exchange(Joining) != Joining) {
        if (xQueueSend(requests, &input, 0) == pdTRUE) {
            httpd_resp_set_type(r, "application/json");
            httpd_resp_set_hdr(r, "Cache-Control", "no-store");
            return httpd_resp_sendstr(r, "{\"ok\":true,\"state\":\"joining\"}");
        }
        result = Failed;
    }
    httpd_resp_set_status(r, "409 Conflict");
    return httpd_resp_sendstr(r, "Busy");
}

esp_err_t wifiResetHandler(httpd_req_t* r) {
    char header[4]{};
    if (httpd_req_get_hdr_value_str(r, "X-Reishi-Setup", header, sizeof(header)) != ESP_OK ||
        strcmp(header, "1") != 0) {
        return httpd_resp_send_err(r, HTTPD_403_FORBIDDEN, "Missing X-Reishi-Setup header");
    }
    resetRequested = true;
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, "{\"ok\":true,\"ap_ssid\":\"ReishiCam-FINAL\",\"ap_url\":\"http://192.168.4.1\"}");
}

void setupNetwork() {
    netMutex = xSemaphoreCreateMutex();
    requests = xQueueCreate(1, sizeof(Credentials));
    pinMode(PIN_WIFI_RESET_BTN, INPUT_PULLUP);

    storageReady = prefs.begin("reishi-net", false);
    if (!storageReady ||
        prefs.getBytesLength("wifi") != sizeof(saved) ||
        prefs.getBytes("wifi", &saved, sizeof(saved)) != sizeof(saved)) {
        strlcpy(saved.ssid, WIFI_SSID, sizeof(saved.ssid));
        strlcpy(saved.password, WIFI_PASS, sizeof(saved.password));
    }
    saved.ssid[32] = 0;
    saved.password[64] = 0;

    WiFi.persistent(false);
    WiFi.setAutoReconnect(false);
    WiFi.setHostname(MDNS_HOST);

    disconnectedSince = millis();
    lastRetryAt = millis();

    if (saved.ssid[0]) {
        // Tapo-style boot: already provisioned -> connect directly to home Wi-Fi (AP stays OFF unless offline >= 45s).
        WiFi.mode(WIFI_STA);
        WiFi.setSleep(false);
        WiFi.begin(saved.ssid, saved.password);
        result = Joining;
        Serial.printf("WIFI_CONNECTING:%s\n", saved.ssid);
    } else {
        // Unprovisioned -> broadcast ReishiCam-FINAL Setup AP + Captive Portal immediately.
        startSetupAp();
        result = Idle;
    }
}

void pollNetwork() {
    unsigned long now = millis();

    if (apActive) {
        dnsServer.processNextRequest();
    }

    // Physical GIO0 button held >= 5s resets Wi-Fi back to Setup AP mode (like Tapo reset button).
    if (digitalRead(PIN_WIFI_RESET_BTN) == LOW) {
        if (!buttonPressedSince) {
            buttonPressedSince = now;
        } else if (now - buttonPressedSince >= WIFI_RESET_HOLD_MS) {
            buttonPressedSince = 0;
            resetRequested = true;
        }
    } else {
        buttonPressedSince = 0;
    }

    if (resetRequested) {
        resetRequested = false;
        if (netMutex) xSemaphoreTake(netMutex, portMAX_DELAY);
        clearSavedWifiAndEnterAp();
        if (netMutex) xSemaphoreGive(netMutex);
        return;
    }

    if (requests && xQueueReceive(requests, &candidate, 0) == pdTRUE) {
        if (!apActive) startSetupAp();
        apShutdownPending = false;
        WiFi.disconnect(false, false);
        WiFi.begin(candidate.ssid, candidate.password);
        joinStartedAt = now;
        testing = true;
    }

    bool connected = WiFi.status() == WL_CONNECTED && uint32_t(WiFi.localIP()) != 0;

    if (testing) {
        if (connected && WiFi.SSID() == candidate.ssid) {
            if (netMutex) xSemaphoreTake(netMutex, portMAX_DELAY);
            if (prefs.putBytes("wifi", &candidate, sizeof(candidate)) == sizeof(candidate)) {
                saved = candidate;
                result = Joined;
                apShutdownPending = apActive;
                apShutdownAt = now + AP_SHUTDOWN_GRACE_MS;
            } else {
                result = StorageError;
            }
            if (netMutex) xSemaphoreGive(netMutex);
            ensureMdns();
            testing = false;
            memset(&candidate, 0, sizeof(candidate));
            lastRetryAt = now;
        } else if (now - joinStartedAt >= WIFI_JOIN_TIMEOUT_MS) {
            result = Failed;
            testing = false;
            memset(&candidate, 0, sizeof(candidate));
            WiFi.disconnect(false, false);
            if (saved.ssid[0]) {
                WiFi.begin(saved.ssid, saved.password);
            }
            lastRetryAt = now;
        }
        return;
    }

    if (connected) {
        disconnectedSince = 0;
        if (result.load() == Joining || result.load() == Idle) {
            result = Joined;
        }
        ensureMdns();

        // If AP was turned on (either for onboarding or offline fallback), schedule/execute clean AP shutdown!
        if (apActive && !apShutdownPending) {
            apShutdownPending = true;
            apShutdownAt = now + AP_SHUTDOWN_GRACE_MS;
        }
        if (apActive && apShutdownPending && static_cast<long>(now - apShutdownAt) >= 0) {
            if (netMutex) xSemaphoreTake(netMutex, portMAX_DELAY);
            stopSetupAp();
            if (netMutex) xSemaphoreGive(netMutex);
        }
    } else {
        stopMdns();
        if (!disconnectedSince) disconnectedSince = now;
        apShutdownPending = false;

        // If home Wi-Fi stays unreachable for >= 45s, automatically re-open Setup AP so user can reconfigure!
        if (saved.ssid[0] && !apActive && (now - disconnectedSince >= WIFI_OFFLINE_FALLBACK_MS)) {
            Serial.println("WIFI_OFFLINE_FALLBACK:STARTING_AP");
            if (netMutex) xSemaphoreTake(netMutex, portMAX_DELAY);
            startSetupAp();
            if (netMutex) xSemaphoreGive(netMutex);
        }

        if (saved.ssid[0] && (now - lastRetryAt >= WIFI_RETRY_MS)) {
            WiFi.disconnect(false, false);
            WiFi.begin(saved.ssid, saved.password);
            lastRetryAt = now;
        }
    }

    static bool wasConnected = false;
    if (connected && !wasConnected) {
        Serial.print("STA_URL:http://");
        Serial.println(WiFi.localIP());
    }
    wasConnected = connected;
}
