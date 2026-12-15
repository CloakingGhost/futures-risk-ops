package com.futuresriskops.replayer;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;

import java.io.IOException;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.util.Set;
import java.util.concurrent.Executors;

/**
 * 재생 제어 HTTP(JDK {@code HttpServer}). 경로는 아래 넷뿐이고 받는 값은 배속 숫자 하나다. 그 밖은 404·400.
 * <pre>
 * GET  /replay                    상태 {"speed":..,"paused":..,"finished":..,"sent":..}
 * POST /replay/speed?x=10         배속(0.1~1000, 1000 = 최대)
 * POST /replay/pause              일시정지
 * POST /replay/resume             다시 재생
 * </pre>
 * 바꾸는 경로도 GET 을 받는다(간단한 클라이언트로 부르기 쉽게). 클러스터에서는 파드 안 127.0.0.1 에만 열고
 * {@code kubectl exec} 로 부른다(deploy/replay/README.md '배속 바꾸기'). 서비스로 내보내지 않는다.
 */
public final class ControlServer implements AutoCloseable {

    private static final Set<String> METHODS = Set.of("GET", "POST");

    private final HttpServer server;

    public ControlServer(String host, int port, ReplayControl control) throws IOException {
        server = HttpServer.create(new InetSocketAddress(host, port), 0);
        server.setExecutor(Executors.newSingleThreadExecutor(r -> {
            Thread t = new Thread(r, "replay-control");
            t.setDaemon(true);
            return t;
        }));
        server.createContext("/", exchange -> handle(exchange, control));
    }

    public void start() {
        server.start();
    }

    public int port() {
        return server.getAddress().getPort();
    }

    static void handle(HttpExchange exchange, ReplayControl control) throws IOException {
        try (exchange) {
            if (!METHODS.contains(exchange.getRequestMethod())) {
                send(exchange, 405, "{\"error\":\"method not allowed\"}");
                return;
            }
            URI uri = exchange.getRequestURI();
            String path = uri.getPath();
            String query = uri.getRawQuery();
            switch (path) {
                case "/replay" -> send(exchange, 200, control.statusJson());
                case "/replay/pause" -> {
                    control.pause();
                    send(exchange, 200, control.statusJson());
                }
                case "/replay/resume" -> {
                    control.resume();
                    send(exchange, 200, control.statusJson());
                }
                case "/replay/speed" -> {
                    Double x = speedParam(query);
                    if (x == null) {
                        send(exchange, 400, "{\"error\":\"use /replay/speed?x=<0.1..1000>\"}");
                        return;
                    }
                    try {
                        control.setSpeed(x);
                    } catch (IllegalArgumentException e) {
                        send(exchange, 400, "{\"error\":\"speed out of range\"}");
                        return;
                    }
                    System.out.println("replay speed set to x" + x);
                    send(exchange, 200, control.statusJson());
                }
                default -> send(exchange, 404, "{\"error\":\"not found\"}");
            }
        }
    }

    /** {@code x=<숫자>} 하나만 받는다. 다른 모양이면 null. */
    static Double speedParam(String query) {
        if (query == null || !query.matches("x=[0-9]{1,4}(\\.[0-9]{1,3})?")) {
            return null;
        }
        return Double.parseDouble(query.substring(2));
    }

    private static void send(HttpExchange exchange, int status, String body) throws IOException {
        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
        exchange.getResponseHeaders().set("Content-Type", "application/json");
        exchange.sendResponseHeaders(status, bytes.length);
        try (OutputStream out = exchange.getResponseBody()) {
            out.write(bytes);
        }
    }

    @Override
    public void close() {
        server.stop(0);
    }
}
