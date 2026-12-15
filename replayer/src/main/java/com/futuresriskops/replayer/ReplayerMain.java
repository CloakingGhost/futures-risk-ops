package com.futuresriskops.replayer;

import com.futuresriskops.simulator.SimulatorServer;
import com.futuresriskops.simulator.config.SimulatorConfig;
import com.futuresriskops.simulator.kis.H0IFCNT0;
import com.futuresriskops.simulator.market.TradeSource;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Clock;
import java.time.LocalTime;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * 리플레이어 진입점. {@code ./gradlew :replayer:run --args="--replay.file=<파일> --replay.speed=10"}
 *
 * <p>{@code replay.*} 옵션은 여기서 읽고, 나머지는 시뮬레이터 송출부 설정({@code --help} 의 아래쪽, {@code SIM_*})으로 넘긴다.
 * 처음 구독된 종목 하나에 파일을 재생한다. 그 뒤 다른 종목이 구독되면 아무것도 보내지 않는다.
 */
public final class ReplayerMain {

    /** 키, 기본값, 설명. {@code --help} 와 README 가 같은 목록을 쓴다. */
    record Option(String key, String defaultValue, String description) {
    }

    static final List<Option> OPTIONS = List.of(
            new Option("replay.file", "", "replay file (CSV or .csv.gz, see replayer/README.md); required"),
            new Option("replay.speed", "1", "playback speed: original gaps divided by this (0.1 - 1000, 1000 = as fast as possible)"),
            new Option("replay.wait-for-file", "false", "true = wait until replay.file exists (it is copied in after start)"),
            new Option("replay.control-host", "127.0.0.1", "bind address of the control HTTP"),
            new Option("replay.control-port", "0", "control HTTP port (GET /replay, /replay/speed?x=N, /replay/pause, /replay/resume); 0 = off"));

    /** replay.* 설정. */
    record Settings(Path file, double speed, boolean waitForFile, String controlHost, int controlPort) {
    }

    private ReplayerMain() {
    }

    public static void main(String[] args) throws Exception {
        if (Arrays.stream(args).anyMatch(a -> a.equals("--help") || a.equals("-h"))) {
            System.out.print(usage());
            return;
        }
        Settings settings;
        SimulatorConfig cfg;
        try {
            List<String> rest = new ArrayList<>();
            settings = settings(args, System.getenv(), rest);
            cfg = SimulatorConfig.load(rest.toArray(String[]::new), System.getenv());
        } catch (IllegalArgumentException e) {
            System.err.println("Configuration error: " + e.getMessage());
            System.exit(2);
            return;
        }

        if (settings.waitForFile()) {
            while (!Files.isRegularFile(settings.file())) {
                System.out.println("waiting for replay file " + settings.file());
                Thread.sleep(5000);
            }
        }
        ReplayFile file = ReplayFile.open(settings.file());
        ReplayControl control = new ReplayControl(settings.speed());
        System.out.println("replay file " + settings.file().getFileName() + (file.synthetic() ? " (synthetic)" : "")
                + file.symbol().map(s -> ", symbol " + s).orElse("") + ", speed x" + settings.speed());

        ControlServer controlServer = null;
        if (settings.controlPort() > 0) {
            controlServer = new ControlServer(settings.controlHost(), settings.controlPort(), control);
            controlServer.start();
            System.out.println("replay control on http://" + settings.controlHost() + ":" + controlServer.port() + "/replay");
        }

        SimulatorServer server = new SimulatorServer(cfg, Clock.system(SimulatorServer.KST), factory(file, control));
        server.start();
        System.out.println("replayer listening on ws://" + cfg.server().host() + ":" + server.port()
                + "/tryitout; playback starts at the first subscription. Ctrl+C to stop.");

        CountDownLatch stop = new CountDownLatch(1);
        ControlServer finalControl = controlServer;
        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            server.close();
            if (finalControl != null) {
                finalControl.close();
            }
            try {
                file.close();
            } catch (IOException ignored) {
                // 끝나는 중
            }
            stop.countDown();
        }, "shutdown"));
        stop.await();
    }

    /** 처음 구독된 종목에 파일을 붙이고, 그 뒤 종목은 아무것도 보내지 않는 소스를 준다. */
    static TradeSource.Factory factory(ReplayFile file, ReplayControl control) {
        AtomicBoolean used = new AtomicBoolean();
        return symbol -> {
            if (used.compareAndSet(false, true)) {
                file.symbol().filter(s -> !s.equals(symbol)).ifPresent(s ->
                        System.out.println("note: replay file is for " + s + " but " + symbol + " was subscribed; replaying it as " + symbol));
                return new ReplaySource(symbol, file, control);
            }
            System.out.println("note: only one symbol is replayed; " + symbol + " gets nothing");
            return new Silent(symbol);
        };
    }

    /** 아무것도 보내지 않는 소스. */
    record Silent(String symbol) implements TradeSource {
        @Override
        public H0IFCNT0.Record next(LocalTime now) {
            return null;
        }

        @Override
        public boolean finished() {
            return true;
        }
    }

    /** args 와 환경변수(REPLAY_*)에서 replay.* 를 읽고, 나머지 인자는 rest 에 담는다. 우선순위: 기본값 < 환경변수 < 명령행. */
    static Settings settings(String[] args, Map<String, String> env, List<String> rest) {
        Map<String, String> values = new LinkedHashMap<>();
        for (Option o : OPTIONS) {
            values.put(o.key(), o.defaultValue());
            String envName = "REPLAY_" + o.key().substring("replay.".length()).toUpperCase(Locale.ROOT).replace('-', '_').replace('.', '_');
            String v = env.get(envName);
            if (v != null && !v.isBlank()) {
                values.put(o.key(), v.trim());
            }
        }
        for (String a : args) {
            if (a.startsWith("--replay.")) {
                int eq = a.indexOf('=');
                if (eq < 0) {
                    throw new IllegalArgumentException("expected --key=value: " + a);
                }
                String key = a.substring(2, eq);
                if (!values.containsKey(key)) {
                    throw new IllegalArgumentException("unknown option: " + key);
                }
                values.put(key, a.substring(eq + 1).trim());
            } else {
                rest.add(a);
            }
        }
        String file = values.get("replay.file");
        if (file.isEmpty()) {
            throw new IllegalArgumentException("replay.file is required");
        }
        double speed;
        int port;
        try {
            speed = Double.parseDouble(values.get("replay.speed"));
            port = Integer.parseInt(values.get("replay.control-port"));
        } catch (NumberFormatException e) {
            throw new IllegalArgumentException("replay.speed and replay.control-port must be numbers");
        }
        new ReplayControl(speed); // 범위 확인
        if (port < 0 || port > 65535) {
            throw new IllegalArgumentException("replay.control-port must be 0 - 65535");
        }
        String wait = values.get("replay.wait-for-file");
        if (!wait.equals("true") && !wait.equals("false")) {
            throw new IllegalArgumentException("replay.wait-for-file must be true or false");
        }
        return new Settings(Path.of(file), speed, wait.equals("true"), values.get("replay.control-host"), port);
    }

    static String usage() {
        StringBuilder sb = new StringBuilder("Usage: replayer --replay.file=<file> [--replay.KEY=VALUE ...] [simulator options]\n\n");
        sb.append("Replay options (env REPLAY_<KEY>, e.g. REPLAY_SPEED):\n");
        for (Option o : OPTIONS) {
            sb.append(String.format(Locale.ROOT, "  --%-24s default %-10s %s%n", o.key(), o.defaultValue().isEmpty() ? "(none)" : o.defaultValue(), o.description()));
        }
        sb.append("\nTransport options (shared with the simulator; rate.* and price.* are not used):\n");
        sb.append(SimulatorConfig.usage());
        return sb.toString();
    }
}
