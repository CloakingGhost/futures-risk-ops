package com.futuresriskops.replayer;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.nio.file.Path;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class SyntheticFileTest {

    @Test
    void writesAReadableMarkedFileWithGrowingVolume(@TempDir Path dir) throws Exception {
        Path out = dir.resolve("s.csv.gz");
        long rows = SyntheticFile.write(out, 2, 7, 5);
        assertTrue(rows > 300 && rows < 900, "rows " + rows);
        try (ReplayFile f = ReplayFile.open(out)) {
            assertTrue(f.synthetic());
            assertEquals(SyntheticFile.SYMBOL, f.symbol().orElseThrow());
            long n = 0;
            long lastVol = 0;
            ReplayFile.Row r;
            while ((r = f.next()) != null) {
                assertTrue(r.accVolume() > lastVol);
                lastVol = r.accVolume();
                n++;
            }
            assertEquals(rows, n);
        }
        // 같은 seed 는 같은 파일
        Path again = dir.resolve("t.csv");
        Path first = dir.resolve("u.csv");
        SyntheticFile.write(again, 1, 3, 5);
        SyntheticFile.write(first, 1, 3, 5);
        assertEquals(java.nio.file.Files.readString(first), java.nio.file.Files.readString(again));
    }
}
