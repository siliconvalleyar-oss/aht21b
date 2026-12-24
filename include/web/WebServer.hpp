#pragma once

#include <atomic>
#include <cstdint>
#include <functional>
#include <string>
#include <thread>

namespace Web {

struct Readings {
    bool aht21b_ok = false;
    float temperature_c = 0.0f;
    float humidity_pct = 0.0f;
    bool bh1750_ok = false;
    float lux = 0.0f;
    unsigned long loop_count = 0;
    std::string version;
    std::string timestamp;
};

class WebServer {
public:
    using ReadingsProvider = std::function<Readings()>;

    WebServer(uint16_t port, ReadingsProvider provider);
    ~WebServer();

    WebServer(const WebServer&) = delete;
    WebServer& operator=(const WebServer&) = delete;

    bool start();
    void stop();
    bool isRunning() const { return running_.load(); }
    uint16_t port() const { return port_; }

private:
    void serve();
    void handleClient(int clientFd);
    std::string buildJson() const;
    std::string buildHtml() const;

    uint16_t port_;
    ReadingsProvider provider_;
    std::atomic<bool> running_{false};
    std::atomic<bool> stop_{false};
    int serverFd_ = -1;
    std::thread thread_;
};

}  // namespace Web
