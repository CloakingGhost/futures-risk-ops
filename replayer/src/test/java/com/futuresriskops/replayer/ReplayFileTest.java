package com.futuresriskops.replayer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.OutputStream;
import java.io.StringReader;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.LocalTime;
import java.util.List;
import java.util.stream.Stream;
import java.util.zip.GZIPOutputStream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** 값은 모두 손으로 만든 합성값이다. */
class ReplayFileTest {

    static ReplayFile of(String text) throws IOException {
        return ReplayFile.of(new BufferedReader(new StringReader(text)));
    }

    static Path resource(String name) {
        return Path.of("src/test/resources", name);
    }

    @Test
    void readsHeaderCommentsAndRowsInOrder() throws IOException {
        try (ReplayFile f = ReplayFile.open(resource("synthetic-small.csv"))) {
            assertTrue(f.synthetic());
            assertEquals("A01612", f.symbol().orElseThrow());
            ReplayFile.Row first = f.next();
            assertEquals(LocalTime.of(9, 0, 0), first.bsopHour());
            assertEquals(new BigDecimal("400.05"), first.price());
            assertEquals(2, first.qty());
            assertEquals(2, first.accVolume());
            assertEquals(new BigDecimal("0.27"), first.marketBasis());
            f.next();
            ReplayFile.Row third = f.next();
            assertNull(third.theoreticalPrice()); // V6 이전 행처럼 빈 칸
            assertEquals(f.peek(), f.next());
            f.next();
            assertNull(f.next());
            assertNull(f.next());
        }
    }

    @Test
    void readsGzip(@TempDir Path dir) throws IOException {
        Path gz = dir.resolve("x.csv.gz");
        try (OutputStream out = new GZIPOutputStream(Files.newOutputStream(gz))) {
            out.write(Files.readAllBytes(resource("synthetic-small.csv")));
        }
        try (ReplayFile f = ReplayFile.open(gz)) {
            int n = 0;
            while (f.next() != null) {
                n++;
            }
            assertEquals(5, n);
        }
    }

    @Test
    void fileWithoutSyntheticMarkIsReadButNotMarked() throws IOException {
        try (ReplayFile f = of(ReplayFile.HEADER + "\n1,090000,1.00,1,1,1,,,\n")) {
            assertFalse(f.synthetic());
            assertTrue(f.symbol().isEmpty());
        }
    }

    @Test
    void wrongHeaderIsRefused() {
        assertThrows(IllegalArgumentException.class, () -> of("a,b,c\n"));
        assertThrows(IllegalArgumentException.class, () -> of("# synthetic\n"));
        assertThrows(IllegalArgumentException.class, () -> of("# symbol=a01612; rm\n" + ReplayFile.HEADER + "\n"));
    }

    @Test
    void brokenRowsAreRefusedWithLineNumberButWithoutTheValue() throws IOException {
        for (String bad : List.of("1,090000,1.00,1,1,1,,", "1,0900,1.00,1,1,1,,,", "1,090000,NOTPRICE77,1,1,1,,,",
                "1,090000,-1.00,1,1,1,,,", "1,090000,1.00,-1,1,1,,,")) {
            try (ReplayFile f = of(ReplayFile.HEADER + "\n" + bad + "\n")) {
                IllegalArgumentException e = assertThrows(IllegalArgumentException.class, f::next);
                assertTrue(e.getMessage().startsWith("line 2"), e.getMessage());
                assertFalse(e.getMessage().contains("NOTPRICE77"));
            }
        }
    }

    @Test
    void rowsMustBeInReceivedOrder() throws IOException {
        try (ReplayFile f = of(ReplayFile.HEADER + "\n5,090000,1.00,1,1,1,,,\n4,090000,1.00,1,2,1,,,\n")) {
            f.next();
            assertThrows(IllegalArgumentException.class, f::next);
        }
    }

    @Test
    void everyReplayFileInTheRepositoryIsMarkedSynthetic() throws IOException {
        // 절대 규칙 3: 저장소에 둔 리플레이 파일은 합성뿐이다(실제 체결 파일은 저장소 밖 local-data/replay/)
        Path root = Path.of("..").toAbsolutePath().normalize();
        try (Stream<Path> files = Files.walk(root)) {
            List<Path> replayFiles = files
                    .filter(p -> {
                        String rel = root.relativize(p).toString().replace('\\', '/');
                        return !rel.matches("(.*/)?(build|\\.git|\\.claude|node_modules|\\.venv|\\.gradle)(/.*)?");
                    })
                    .filter(p -> {
                        String n = p.getFileName().toString();
                        return n.endsWith(".csv") || n.endsWith(".csv.gz");
                    })
                    .toList();
            assertFalse(replayFiles.isEmpty());
            for (Path p : replayFiles) {
                if (p.getFileName().toString().endsWith(".gz")) {
                    throw new AssertionError("compressed replay files are not kept in the repository: " + root.relativize(p));
                }
                String first = Files.readAllLines(p, StandardCharsets.UTF_8).stream().findFirst().orElse("");
                assertEquals("# synthetic", first, "not marked synthetic: " + root.relativize(p));
            }
        }
    }
}
