package com.futuresriskops.replayer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

class ControlServerTest {

    private ControlServer server;
    private ReplayControl control;
    private final HttpClient http = HttpClient.newHttpClient();

    @BeforeEach
    void start() throws Exception {
        control = new ReplayControl(1);
        server = new ControlServer("127.0.0.1", 0, control);
        server.start();
    }

    @AfterEach
    void stop() {
        server.close();
    }

    HttpResponse<String> call(String method, String path) throws Exception {
        HttpRequest req = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + server.port() + path))
                .method(method, HttpRequest.BodyPublishers.noBody()).build();
        return http.send(req, HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void statusSpeedPauseResume() throws Exception {
        assertEquals(200, call("GET", "/replay").statusCode());
        HttpResponse<String> r = call("POST", "/replay/speed?x=10");
        assertEquals(200, r.statusCode());
        assertTrue(r.body().contains("\"speed\":10.0"), r.body());
        assertEquals(10.0, control.speed());
        assertEquals(200, call("GET", "/replay/speed?x=2.5").statusCode()); // kubectl get --raw 로도
        assertEquals(2.5, control.speed());
        call("POST", "/replay/pause");
        assertTrue(control.paused());
        call("GET", "/replay/resume");
        assertTrue(!control.paused());
    }

    @Test
    void anythingElseIsRefused() throws Exception {
        assertEquals(400, call("POST", "/replay/speed").statusCode());
        assertEquals(400, call("POST", "/replay/speed?x=0").statusCode());
        assertEquals(400, call("POST", "/replay/speed?x=5000").statusCode());
        assertEquals(400, call("POST", "/replay/speed?x=-1").statusCode());
        assertEquals(400, call("POST", "/replay/speed?x=10&y=1").statusCode());
        assertEquals(404, call("GET", "/").statusCode());
        assertEquals(404, call("GET", "/replay/seek?pos=1").statusCode());
        assertEquals(405, call("DELETE", "/replay").statusCode());
        assertEquals(1.0, control.speed());
        assertNull(ControlServer.speedParam("x=1e3"));
    }
}
