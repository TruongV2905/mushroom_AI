#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <ESPmDNS.h>
#include <Preferences.h>
#include <atomic>
#include <algorithm>
#include <cstring>
#include <lwip/sockets.h>
#include <fcntl.h>
#include <errno.h>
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
static Preferences prefs;

static bool storageReady = false;
static bool testing = false;
static bool mdnsActive = false;
static bool resetRequested = false;
static bool onMasterAp = false;
static bool fallbackMasterMode = false;
static bool masterRegistered = false;

static IPAddress cachedMasterIp(0, 0, 0, 0);
static unsigned long joinStartedAt = 0;
static unsigned long lastRetryAt = 0;
static unsigned long disconnectedSince = 0;
static unsigned long lastApProbeAt = 0;
static unsigned long lastRegisterAt = 0;
static unsigned long lastMasterCheckAt = 0;
static unsigned long lastHeartbeatAt = 0;
static unsigned long buttonPressedSince = 0;
static uint8_t masterMissedCount = 0;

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

static void connectToMasterAp() {
    WiFi.disconnect(true, true);
    delay(100);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.config(
        IPAddress(SLAVE_AP_IP[0], SLAVE_AP_IP[1], SLAVE_AP_IP[2], SLAVE_AP_IP[3]),
        IPAddress(SLAVE_AP_GW[0], SLAVE_AP_GW[1], SLAVE_AP_GW[2], SLAVE_AP_GW[3]),
        IPAddress(SLAVE_AP_MASK[0], SLAVE_AP_MASK[1], SLAVE_AP_MASK[2], SLAVE_AP_MASK[3])
    );
    WiFi.begin(MASTER_AP_SSID, MASTER_AP_PASS);
    onMasterAp = true;
    masterRegistered = false;
    masterMissedCount = 0;
    cachedMasterIp = IPAddress(0, 0, 0, 0);
    lastRetryAt = millis();
    Serial.printf("SLAVE_JOINING_MASTER:%s (static %u.%u.%u.%u)\n",
                  MASTER_AP_SSID, SLAVE_AP_IP[0], SLAVE_AP_IP[1], SLAVE_AP_IP[2], SLAVE_AP_IP[3]);
}

static void connectToHomeWifi(const char* ssid, const char* pass, bool forceDhcpReset = true) {
    WiFi.disconnect(false, false);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    if (forceDhcpReset) {
        // Must pass 0.0.0.0 (not INADDR_NONE / 255.255.255.255) so esp_netif restarts DHCPC!
        WiFi.config(IPAddress(0, 0, 0, 0), IPAddress(0, 0, 0, 0), IPAddress(0, 0, 0, 0));
    }
    WiFi.begin(ssid, (pass && pass[0]) ? pass : nullptr);
    onMasterAp = false;
    masterRegistered = false;
    cachedMasterIp = IPAddress(0, 0, 0, 0);
    lastRetryAt = millis();
    Serial.printf("WIFI_CONNECTING:%s\n", ssid);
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

static void clearSavedWifiAndJoinMaster() {
    if (storageReady) {
        prefs.remove("wifi");
    }
    memset(&saved, 0, sizeof(saved));
    memset(&candidate, 0, sizeof(candidate));
    testing = false;
    fallbackMasterMode = false;
    result = Idle;
    stopMdns();
    WiFi.disconnect(true, true);
    // Give Master ~1.4s to shut down STA and bring up PhenoSenz-Chamber-01 AP
    delay(1400);
    connectToMasterAp();
    disconnectedSince = millis();
    Serial.println("WIFI_RESET:SLAVE_JOIN_MASTER");
}

static bool probeMasterHealth(const IPAddress& ip) {
    WiFiClient client;
    client.setTimeout(600);
    if (!client.connect(ip, 80)) {
        return false;
    }
    client.print("GET /api/v1/health HTTP/1.1\r\nHost: ");
    client.print(ip.toString());
    client.print("\r\nConnection: close\r\n\r\n");

    const unsigned long deadline = millis() + 700;
    String resp;
    while (client.connected() && millis() < deadline) {
        while (client.available()) {
            resp += static_cast<char>(client.read());
            if (resp.length() > 512) break;
        }
        if (resp.indexOf("\"CH01-") >= 0 || resp.indexOf("mushroom") >= 0) {
            client.stop();
            return true;
        }
        delay(5);
    }
    client.stop();
    return resp.indexOf("\"CH01-") >= 0 || resp.indexOf("mushroom") >= 0;
}

static IPAddress findMasterIpOnLan() {
    if (cachedMasterIp != IPAddress(0, 0, 0, 0) && probeMasterHealth(cachedMasterIp)) {
        return cachedMasterIp;
    }

    IPAddress mdnsIp = MDNS.queryHost(MASTER_MDNS_HOST, 900);
    if (mdnsIp != IPAddress(0, 0, 0, 0) && probeMasterHealth(mdnsIp)) {
        cachedMasterIp = mdnsIp;
        return mdnsIp;
    }

    const IPAddress myIp = WiFi.localIP();
    const IPAddress mask = WiFi.subnetMask();
    const uint32_t ipHost = ntohl(static_cast<uint32_t>(myIp));
    uint32_t maskHost = ntohl(static_cast<uint32_t>(mask));
    uint32_t hostCount = (~maskHost);
    if (hostCount == 0 || hostCount > 254U) {
        maskHost = 0xFFFFFF00U;
        hostCount = 254U;
    }
    const uint32_t netBase = ipHost & maskHost;
    const uint32_t selfHost = ipHost & (~maskHost);
    const uint32_t maxHost = (hostCount > 1U) ? (hostCount - 1U) : 1U;

    constexpr size_t BATCH_SIZE = 12;
    uint32_t currentHost = 1;
    while (currentHost <= maxHost) {
        int fds[BATCH_SIZE];
        IPAddress ips[BATCH_SIZE];
        size_t active = 0;

        for (; currentHost <= maxHost && active < BATCH_SIZE; ++currentHost) {
            if (currentHost == selfHost) continue;
            int fd = lwip_socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
            if (fd < 0) continue;
            int flags = lwip_fcntl(fd, F_GETFL, 0);
            lwip_fcntl(fd, F_SETFL, flags | O_NONBLOCK);

            sockaddr_in addr{};
            addr.sin_family = AF_INET;
            addr.sin_port = htons(80);
            addr.sin_addr.s_addr = htonl(netBase | currentHost);

            int rc = lwip_connect(fd, reinterpret_cast<sockaddr*>(&addr), sizeof(addr));
            if (rc == 0 || errno == EINPROGRESS) {
                fds[active] = fd;
                ips[active] = IPAddress(addr.sin_addr.s_addr);
                ++active;
            } else {
                lwip_close(fd);
            }
        }

        if (active == 0) continue;

        fd_set writeSet;
        FD_ZERO(&writeSet);
        int maxFd = -1;
        for (size_t i = 0; i < active; ++i) {
            FD_SET(fds[i], &writeSet);
            if (fds[i] > maxFd) maxFd = fds[i];
        }
        timeval tv{};
        tv.tv_sec = 0;
        tv.tv_usec = 320000;
        lwip_select(maxFd + 1, nullptr, &writeSet, nullptr, &tv);

        IPAddress openHosts[BATCH_SIZE];
        size_t openCount = 0;
        for (size_t i = 0; i < active; ++i) {
            if (FD_ISSET(fds[i], &writeSet)) {
                int err = 0;
                socklen_t len = sizeof(err);
                if (lwip_getsockopt(fds[i], SOL_SOCKET, SO_ERROR, &err, &len) == 0 && err == 0) {
                    openHosts[openCount++] = ips[i];
                }
            }
            lwip_close(fds[i]);
        }

        for (size_t i = 0; i < openCount; ++i) {
            if (probeMasterHealth(openHosts[i])) {
                cachedMasterIp = openHosts[i];
                return openHosts[i];
            }
        }
    }
    return IPAddress(0, 0, 0, 0);
}

static bool postRegisterToMaster(const IPAddress& masterIp) {
    WiFiClient client;
    client.setTimeout(1500);
    if (!client.connect(masterIp, 80)) {
        return false;
    }
    const String selfUrl = String("http://") + WiFi.localIP().toString();
    const String body = String("{\"type\":\"cam\",\"url\":\"") + selfUrl + "\"}";

    client.printf("POST /api/v1/provisioning/register-peer HTTP/1.1\r\n");
    client.printf("Host: %s\r\n", masterIp.toString().c_str());
    client.print("Content-Type: application/json\r\n");
    client.printf("Content-Length: %u\r\n", static_cast<unsigned>(body.length()));
    client.print("Connection: close\r\n\r\n");
    client.print(body);

    const unsigned long deadline = millis() + 1200;
    String statusLine;
    while (client.connected() && millis() < deadline) {
        if (client.available()) {
            statusLine = client.readStringUntil('\n');
            break;
        }
        delay(10);
    }
    client.stop();
    const bool ok = statusLine.indexOf("200") >= 0;
    Serial.printf("MASTER_REGISTER:%s -> %s (ok=%d)\n", selfUrl.c_str(), masterIp.toString().c_str(), ok);
    return ok;
}

static void attemptRegisterWithMaster() {
    lastRegisterAt = millis();
    IPAddress masterIp;
    if (WiFi.SSID() == MASTER_AP_SSID) {
        masterIp = IPAddress(SLAVE_AP_GW[0], SLAVE_AP_GW[1], SLAVE_AP_GW[2], SLAVE_AP_GW[3]);
    } else {
        masterIp = findMasterIpOnLan();
    }
    if (masterIp == IPAddress(0, 0, 0, 0)) {
        return;
    }
    if (postRegisterToMaster(masterIp)) {
        masterRegistered = true;
    }
}

static bool scanHasMasterAp() {
    int n = WiFi.scanNetworks(false, false, false, 120, 6, MASTER_AP_SSID);
    bool found = (n > 0);
    WiFi.scanDelete();
    return found;
}

esp_err_t captivePortalHandler(httpd_req_t* r) {
    httpd_resp_set_status(r, "204 No Content");
    return httpd_resp_send(r, nullptr, 0);
}

static bool hasValidStaIp() {
    const uint32_t rawIp = static_cast<uint32_t>(WiFi.localIP());
    return WiFi.status() == WL_CONNECTED && rawIp != 0U && rawIp != 0xFFFFFFFFU;
}

esp_err_t wifiStatusHandler(httpd_req_t* r) {
    const char* states[] = {"idle", "joining", "joined", "failed", "storage"};
    bool connected = hasValidStaIp();
    String ip = connected ? WiFi.localIP().toString() : String("");
    String connSsid = connected ? WiFi.SSID() : String("");

    char savedEsc[70]{}, connEsc[70]{}, apSsidEsc[70]{};
    if (netMutex) xSemaphoreTake(netMutex, pdMS_TO_TICKS(500));
    jsonEscape(saved.ssid, savedEsc, sizeof(savedEsc));
    if (netMutex) xSemaphoreGive(netMutex);

    jsonEscape(connSsid.c_str(), connEsc, sizeof(connEsc));
    jsonEscape(MASTER_AP_SSID, apSsidEsc, sizeof(apSsidEsc));

    char response[512];
    snprintf(
        response,
        sizeof(response),
        "{\"setup\":false,\"ap_active\":false,\"ap_ssid\":\"%s\",\"state\":\"%s\","
        "\"saved_ssid\":\"%s\",\"connected_ssid\":\"%s\",\"ip\":\"%s\","
        "\"hostname\":\"%s.local\",\"lan_url\":\"%s%s\","
        "\"stream_url\":\"%s%s%s\",\"ap_off_in_ms\":0}",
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
        connected ? ":81/stream" : ""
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

    if (strcmp(input.ssid, MASTER_AP_SSID) == 0) {
        resetRequested = true;
        httpd_resp_set_type(r, "application/json");
        httpd_resp_set_hdr(r, "Cache-Control", "no-store");
        return httpd_resp_sendstr(r, "{\"ok\":true,\"state\":\"master_ap\"}");
    }

    if (!storageReady || !requests) {
        return httpd_resp_send_err(r, HTTPD_500_INTERNAL_SERVER_ERROR, "Storage unavailable");
    }
    if (!testing) {
        xQueueReset(requests);
        result = Joining;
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
    resetRequested = true;
    httpd_resp_set_type(r, "application/json");
    httpd_resp_set_hdr(r, "Cache-Control", "no-store");
    return httpd_resp_sendstr(r, "{\"ok\":true,\"master_ap\":\"PhenoSenz-Chamber-01\"}");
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
    if (strcmp(saved.ssid, MASTER_AP_SSID) == 0) {
        memset(&saved, 0, sizeof(saved));
    }

    WiFi.persistent(false);
    WiFi.setAutoReconnect(false);
    WiFi.setHostname(MDNS_HOST);

    disconnectedSince = millis();
    lastRetryAt = millis();

    if (saved.ssid[0]) {
        connectToHomeWifi(saved.ssid, saved.password, false);
        result = Joining;
    } else {
        connectToMasterAp();
        result = Idle;
    }
}

void pollNetwork() {
    unsigned long now = millis();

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
        delay(120);
        if (netMutex) xSemaphoreTake(netMutex, portMAX_DELAY);
        clearSavedWifiAndJoinMaster();
        if (netMutex) xSemaphoreGive(netMutex);
        return;
    }

    if (requests && xQueueReceive(requests, &candidate, 0) == pdTRUE) {
        delay(150);
        fallbackMasterMode = false;
        disconnectedSince = now;
        connectToHomeWifi(candidate.ssid, candidate.password);
        joinStartedAt = millis();
        testing = true;
        return;
    }

    bool connected = hasValidStaIp();

    if (testing) {
        if (connected && WiFi.SSID() == candidate.ssid) {
            if (netMutex) xSemaphoreTake(netMutex, portMAX_DELAY);
            if (prefs.putBytes("wifi", &candidate, sizeof(candidate)) == sizeof(candidate)) {
                saved = candidate;
                result = Joined;
            } else {
                result = StorageError;
            }
            if (netMutex) xSemaphoreGive(netMutex);
            ensureMdns();
            testing = false;
            masterRegistered = false;
            lastRegisterAt = 0;
            memset(&candidate, 0, sizeof(candidate));
            lastRetryAt = now;
        } else if (now - joinStartedAt >= WIFI_JOIN_TIMEOUT_MS) {
            result = Failed;
            testing = false;
            memset(&candidate, 0, sizeof(candidate));
            if (saved.ssid[0]) {
                connectToHomeWifi(saved.ssid, saved.password);
            } else {
                connectToMasterAp();
            }
        }
        return;
    }

    if (connected) {
        disconnectedSince = 0;
        const bool connectedToMaster = (WiFi.SSID() == MASTER_AP_SSID);
        if (connectedToMaster) {
            stopMdns();
        } else {
            fallbackMasterMode = false;
            if (result.load() == Joining || result.load() == Idle) {
                result = Joined;
            }
            ensureMdns();
        }
        if (!masterRegistered && (lastRegisterAt == 0 || (now - lastRegisterAt) >= MASTER_REGISTER_RETRY_MS)) {
            attemptRegisterWithMaster();
        } else if (connectedToMaster && (now - lastRegisterAt) >= 25000) {
            attemptRegisterWithMaster();
        }
        // If already on home/4G Wi-Fi and Master goes offline (e.g. D33 reset), follow Master back to AP
        if (!connectedToMaster && cachedMasterIp != IPAddress(0, 0, 0, 0) &&
            (now - lastMasterCheckAt) >= 10000) {
            lastMasterCheckAt = now;
            if (probeMasterHealth(cachedMasterIp)) {
                masterMissedCount = 0;
            } else {
                ++masterMissedCount;
                if (masterMissedCount >= 2 && scanHasMasterAp()) {
                    Serial.println("MASTER_LOST_FOLLOWING_AP:PhenoSenz-Chamber-01");
                    fallbackMasterMode = true;
                    disconnectedSince = now;
                    connectToMasterAp();
                    return;
                }
            }
        }
    } else {
        stopMdns();
        masterRegistered = false;
        masterMissedCount = 0;
        if (!disconnectedSince) disconnectedSince = now;

        if (!saved.ssid[0]) {
            if (now - lastRetryAt >= 5000) {
                connectToMasterAp();
            }
        } else if (fallbackMasterMode) {
            if (now - disconnectedSince >= 8000) {
                fallbackMasterMode = false;
                disconnectedSince = now;
                connectToHomeWifi(saved.ssid, saved.password);
            }
        } else {
            if ((now - disconnectedSince >= WIFI_OFFLINE_FALLBACK_MS) &&
                (lastApProbeAt == 0 || (now - lastApProbeAt) >= 15000)) {
                lastApProbeAt = now;
                if (scanHasMasterAp()) {
                    fallbackMasterMode = true;
                    disconnectedSince = now;
                    connectToMasterAp();
                    return;
                }
            }
            if (now - lastRetryAt >= WIFI_RETRY_MS) {
                connectToHomeWifi(saved.ssid, saved.password);
            }
        }
    }

    static bool wasConnected = false;
    if (connected && !wasConnected) {
        Serial.print("STA_URL:http://");
        Serial.println(WiFi.localIP());
    }
    wasConnected = connected;

    if (now - lastHeartbeatAt >= 5000) {
        lastHeartbeatAt = now;
        Serial.printf("[CAM-NET] connected=%d ssid=%s saved=%s ip=%s reg=%d\n",
                      connected ? 1 : 0,
                      connected ? WiFi.SSID().c_str() : "-",
                      saved.ssid[0] ? saved.ssid : "-",
                      connected ? WiFi.localIP().toString().c_str() : "0.0.0.0",
                      masterRegistered ? 1 : 0);
    }
}
