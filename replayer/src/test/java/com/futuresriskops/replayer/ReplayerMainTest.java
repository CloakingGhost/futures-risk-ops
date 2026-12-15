package com.futuresriskops.replayer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertInstanceOf;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.futuresriskops.simulator.market.TradeSource;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import org.junit.jupiter.api.Test;

class ReplayerMainTest {

    @Test
    void replayOptionsComeFromEnvThenArgsAndTheRestGoesToTheSimulator() {
        List<String> rest = new ArrayList<>();
        ReplayerMain.Settings s = ReplayerMain.settings(
                new String[] {"--replay.file=/data/x.csv.gz", "--server.port=0", "--replay.speed=10"},
                Map.of("REPLAY_SPEED", "5", "REPLAY_CONTROL_PORT", "18090", "REPLAY_WAIT_FOR_FILE", "true"), rest);
        assertEquals(Path.of("/data/x.csv.gz"), s.file());
        assertEquals(10, s.speed());
        assertEquals(18090, s.controlPort());
        assertTrue(s.waitForFile());
        assertEquals("127.0.0.1", s.controlHost());
        assertEquals(List.of("--server.port=0"), rest);
    }

    @Test
    void badReplayOptionsAreRefused() {
        Map<String, String> none = Map.of();
        assertThrows(IllegalArgumentException.class, () -> ReplayerMain.settings(new String[] {}, none, new ArrayList<>()));
        assertThrows(IllegalArgumentException.class,
                () -> ReplayerMain.settings(new String[] {"--replay.file=x", "--replay.bogus=1"}, none, new ArrayList<>()));
        assertThrows(IllegalArgumentException.class,
                () -> ReplayerMain.settings(new String[] {"--replay.file=x", "--replay.speed=0"}, none, new ArrayList<>()));
        assertThrows(IllegalArgumentException.class,
                () -> ReplayerMain.settings(new String[] {"--replay.file=x", "--replay.speed=fast"}, none, new ArrayList<>()));
        assertThrows(IllegalArgumentException.class,
                () -> ReplayerMain.settings(new String[] {"--replay.file=x", "--replay.control-port=70000"}, none, new ArrayList<>()));
        assertThrows(IllegalArgumentException.class,
                () -> ReplayerMain.settings(new String[] {"--replay.file=x", "--replay.wait-for-file=yes"}, none, new ArrayList<>()));
    }

    @Test
    void onlyTheFirstSubscribedSymbolIsReplayed() throws Exception {
        ReplayFile file = ReplayFile.open(Path.of("src/test/resources/synthetic-small.csv"));
        TradeSource.Factory f = ReplayerMain.factory(file, new ReplayControl(1));
        assertInstanceOf(ReplaySource.class, f.create("A01612"));
        TradeSource second = f.create("A01703");
        assertTrue(second.finished());
        file.close();
    }

    @Test
    void usageListsTheReplayOptions() {
        String u = ReplayerMain.usage();
        for (ReplayerMain.Option o : ReplayerMain.OPTIONS) {
            assertTrue(u.contains("--" + o.key()), o.key());
        }
        assertFalse(u.isBlank());
    }
}
