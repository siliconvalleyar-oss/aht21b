#include "web/WebServer.hpp"

#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <unistd.h>

#include <cerrno>
#include <cstdio>
#include <cstring>
#include <sstream>

namespace Web {

namespace {

std::string httpResponse(const std::string& status, const std::string& contentType,
                         const std::string& body) {
    std::ostringstream out;
    out << "HTTP/1.1 " << status << "\r\n"
        << "Content-Type: " << contentType << "\r\n"
        << "Content-Length: " << body.size() << "\r\n"
        << "Connection: close\r\n"
        << "Cache-Control: no-store\r\n"
        << "\r\n"
        << body;
    return out.str();
}

}  // namespace

WebServer::WebServer(uint16_t port, ReadingsProvider provider)
    : port_(port), provider_(std::move(provider)) {}

WebServer::~WebServer() { stop(); }

bool WebServer::start() {
    if (running_.load()) {
        return true;
    }
    serverFd_ = ::socket(AF_INET, SOCK_STREAM, 0);
    if (serverFd_ < 0) {
        std::perror("[web] socket");
        return false;
    }

    int opt = 1;
    setsockopt(serverFd_, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));

    sockaddr_in addr{};
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons(port_);

    if (::bind(serverFd_, reinterpret_cast<sockaddr*>(&addr), sizeof(addr)) < 0) {
        std::perror("[web] bind");
        ::close(serverFd_);
        serverFd_ = -1;
        return false;
    }
    if (::listen(serverFd_, 8) < 0) {
        std::perror("[web] listen");
        ::close(serverFd_);
        serverFd_ = -1;
        return false;
    }

    stop_.store(false);
    running_.store(true);
    thread_ = std::thread(&WebServer::serve, this);
    std::printf("[web] server listening on port %u\n", static_cast<unsigned>(port_));
    return true;
}

void WebServer::stop() {
    stop_.store(true);
    if (serverFd_ >= 0) {
        ::shutdown(serverFd_, SHUT_RDWR);
        ::close(serverFd_);
        serverFd_ = -1;
    }
    if (thread_.joinable()) {
        thread_.join();
    }
    running_.store(false);
}

void WebServer::serve() {
    while (!stop_.load()) {
        sockaddr_in clientAddr{};
        socklen_t clientLen = sizeof(clientAddr);
        int clientFd = ::accept(serverFd_, reinterpret_cast<sockaddr*>(&clientAddr), &clientLen);
        if (clientFd < 0) {
            if (stop_.load()) {
                break;
            }
            if (errno == EINTR) {
                continue;
            }
            std::perror("[web] accept");
            continue;
        }
        handleClient(clientFd);
        ::close(clientFd);
    }
}

void WebServer::handleClient(int clientFd) {
    char buf[1024];
    const ssize_t n = ::recv(clientFd, buf, sizeof(buf) - 1, 0);
    if (n <= 0) {
        return;
    }
    buf[n] = '\0';
    const std::string req(buf, static_cast<size_t>(n));
    const std::string firstLine = req.substr(0, req.find("\r\n"));

    std::string body;
    std::string status = "200 OK";
    std::string contentType = "text/html; charset=utf-8";

    if (firstLine.rfind("GET /api/readings ", 0) == 0 || firstLine.rfind("GET /api/readings\r", 0) == 0) {
        contentType = "application/json; charset=utf-8";
        body = buildJson();
    } else if (firstLine.rfind("GET / ", 0) == 0 || firstLine.rfind("GET /index.html ", 0) == 0) {
        body = buildHtml();
    } else if (firstLine.rfind("GET /health ", 0) == 0) {
        contentType = "application/json; charset=utf-8";
        body = "{\"status\":\"ok\"}";
    } else {
        status = "404 Not Found";
        contentType = "application/json; charset=utf-8";
        body = "{\"error\":\"not_found\"}";
    }

    const std::string resp = httpResponse(status, contentType, body);
    (void)::send(clientFd, resp.data(), resp.size(), 0);
}

std::string WebServer::buildJson() const {
    const Readings r = provider_ ? provider_() : Readings{};
    std::ostringstream out;
    out.setf(std::ios::fixed);
    out.precision(2);
    out << "{"
        << "\"version\":\"" << r.version << "\","
        << "\"timestamp\":\"" << r.timestamp << "\","
        << "\"loop_count\":" << r.loop_count << ","
        << "\"aht21b\":{"
        << "\"ok\":" << (r.aht21b_ok ? "true" : "false") << ","
        << "\"temperature_c\":" << r.temperature_c << ","
        << "\"humidity_pct\":" << r.humidity_pct
        << "},"
        << "\"bh1750\":{"
        << "\"ok\":" << (r.bh1750_ok ? "true" : "false") << ","
        << "\"lux\":" << r.lux
        << "}"
        << "}";
    return out.str();
}

std::string WebServer::buildHtml() const {
    const Readings r = provider_ ? provider_() : Readings{};
    std::ostringstream out;
    out.setf(std::ios::fixed);
    out.precision(2);
    out << "<!doctype html><html><head><meta charset='utf-8'>"
        << "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        << "<meta http-equiv='refresh' content='2'>"
        << "<title>AHT21B Sensor</title>"
        << "<style>body{font-family:system-ui,sans-serif;max-width:720px;margin:2rem auto;padding:0 1rem;"
        << "background:#0f172a;color:#e2e8f0} .card{background:#1e293b;border-radius:12px;padding:1rem 1.25rem;margin:1rem 0}"
        << "h1{margin:.2rem 0 1rem 0;font-size:1.6rem} .ok{color:#4ade80}.err{color:#f87171} .muted{color:#94a3b8}"
        << "code{background:#0b1220;padding:.1rem .35rem;border-radius:4px}</style></head><body>";
    out << "<h1>AHT21B / BH1750 Monitor</h1>";
    out << "<div class='card'><div class='muted'>Version <code>" << r.version << "</code> · "
        << r.timestamp << " · loop " << r.loop_count << "</div></div>";

    out << "<div class='card'><h2>AHT21B</h2>";
    if (r.aht21b_ok) {
        out << "<p class='ok'>OK</p><p>Temperature: <strong>" << r.temperature_c
            << " &deg;C</strong></p><p>Humidity: <strong>" << r.humidity_pct << " %</strong></p>";
    } else {
        out << "<p class='err'>Read error / not detected</p>";
    }
    out << "</div>";

    out << "<div class='card'><h2>BH1750</h2>";
    if (r.bh1750_ok) {
        out << "<p class='ok'>OK</p><p>Light: <strong>" << r.lux << " lux</strong></p>";
    } else {
        out << "<p class='err'>Read error / not detected</p>";
    }
    out << "</div>";

    out << "<div class='card muted'>API: <code>/api/readings</code> · <code>/health</code></div>";
    out << "</body></html>";
    return out.str();
}

}  // namespace Web
