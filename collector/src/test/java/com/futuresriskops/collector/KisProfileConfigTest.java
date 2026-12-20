package com.futuresriskops.collector;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.futuresriskops.collector.daily.DailyCloseProperties;
import com.futuresriskops.collector.instrument.SubscriptionPlanner;
import com.futuresriskops.collector.session.TestCalendars;
import java.time.Clock;
import java.time.Duration;
import java.time.LocalDateTime;
import java.time.LocalTime;
import java.time.ZoneId;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.config.YamlPropertiesFactoryBean;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.boot.context.properties.bind.PropertySourcesPlaceholdersResolver;
import org.springframework.boot.context.properties.source.MapConfigurationPropertySource;
import org.springframework.boot.convert.ApplicationConversionService;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.io.ClassPathResource;

/** 프로필 파일이 가리키는 도메인이 실전·모의투자에서 섞이지 않는지, 설정이 CollectorProperties 로 묶이는지 본다. 접속하지 않는다. */
class KisProfileConfigTest {

    private static Properties load(String file) {
        YamlPropertiesFactoryBean y = new YamlPropertiesFactoryBean();
        y.setResources(new ClassPathResource(file));
        Properties p = y.getObject();
        assertNotNull(p, file);
        return p;
    }

    @Test
    void paperProfileUsesThePaperWebsocketAndRestDomains() {
        Properties p = load("application-kis-paper.yml");
        assertEquals("ws://ops.koreainvestment.com:31000/tryitout", p.getProperty("collector.ws-url"));
        assertEquals("https://openapivts.koreainvestment.com:29443", p.getProperty("collector.approval.rest-base-url"));
        assertEquals("KIS", p.getProperty("collector.approval.mode"));
        assertEquals("KIS_PAPER", p.getProperty("collector.source"));
        assertEquals("KIS_PAPER_APP_KEY", p.getProperty("collector.approval.app-key-env"));
        assertEquals("KIS_PAPER_APP_SECRET", p.getProperty("collector.approval.app-secret-env"));
    }

    @Test
    void realProfileUsesTheRealWebsocketAndKeepsTheDefaultRestDomain() {
        Properties p = load("application-kis.yml");
        assertEquals("ws://ops.koreainvestment.com:21000/tryitout", p.getProperty("collector.ws-url"));
        assertEquals("KIS", p.getProperty("collector.approval.mode"));
        assertEquals("KIS", p.getProperty("collector.source"));
        assertEquals("https://openapi.koreainvestment.com:9443",
                load("application.yml").getProperty("collector.approval.rest-base-url"));
        // 실전은 프로필에서 이름을 덮어쓰지 않고 기본(KIS_APP_*)을 쓴다
        assertEquals(null, p.getProperty("collector.approval.app-key-env"));
        assertEquals("KIS_APP_KEY", load("application.yml").getProperty("collector.approval.app-key-env"));
        assertEquals("KIS_APP_SECRET", load("application.yml").getProperty("collector.approval.app-secret-env"));
    }

    private static CollectorProperties bind(Properties... layers) {
        Map<Object, Object> merged = new HashMap<>();
        for (Properties l : layers) {
            merged.putAll(l);
        }
        // 실제 시작처럼 ${SIMULATOR_HOST:127.0.0.1} 같은 자리를 먼저 푼다(주소 검사는 푼 값을 본다)
        Map<String, Object> byName = new HashMap<>();
        merged.forEach((k, v) -> byName.put(k.toString(), v));
        return new Binder(List.of(new MapConfigurationPropertySource(merged)),
                new PropertySourcesPlaceholdersResolver(List.of(new MapPropertySource("files", byName))),
                ApplicationConversionService.getSharedInstance())
                .bind("collector", CollectorProperties.class).get();
    }

    @Test
    void everyProfileKeepsTheConnectionForTenSecondsAfterTheSessionCloses() {
        // 마감 종가 단일가 체결이 정각 0.2~1.6초 전에 도착해 여유가 0.6초뿐이었다(2026-11-18 실전). 값이 빠지면 null 이 된다
        assertEquals(java.time.Duration.ofSeconds(10), bind(load("application.yml")).session().disconnectLinger());
        assertEquals(java.time.Duration.ofSeconds(10),
                bind(load("application.yml"), load("application-kis.yml")).session().disconnectLinger());
        assertEquals(java.time.Duration.ofSeconds(10),
                bind(load("application.yml"), load("application-kis-paper.yml")).session().disconnectLinger());
    }

    @Test
    void defaultsPickTheNearMonthWithQuotesAndOnlyKisProfilesDownloadTheMaster() {
        CollectorProperties sim = bind(load("application.yml"));
        assertEquals(SubscriptionPlanner.Mode.AUTO, sim.instruments().mode());
        assertTrue(sim.instruments().quotes());
        assertFalse(sim.instruments().master().download());
        assertEquals(LocalTime.of(7, 30), sim.instruments().master().refreshAt());
        assertNull(sim.clockStart());
        assertTrue(bind(load("application.yml"), load("application-kis.yml")).instruments().master().download());
        CollectorProperties paper = bind(load("application.yml"), load("application-kis-paper.yml"));
        assertTrue(paper.instruments().master().download());
        assertEquals(sim.instruments().master().url(), paper.instruments().master().url());
    }

    @Test
    void clockStartBindsAndIsRefusedForKis() {
        Properties extra = new Properties();
        extra.setProperty("collector.clock-start", "2026-12-10T15:43:00");
        CollectorProperties sim = bind(load("application.yml"), extra);
        assertEquals(LocalDateTime.of(2026, 12, 10, 15, 43), sim.clockStart());
        Clock c = CollectorApplication.collectorClock(sim, TestCalendars.standard(), Clock.systemUTC());
        assertEquals(2026, c.instant().atZone(ZoneId.of("Asia/Seoul")).getYear());
        assertEquals(12, c.instant().atZone(ZoneId.of("Asia/Seoul")).getMonthValue());
        CollectorProperties kis = bind(load("application.yml"), load("application-kis.yml"), extra);
        assertThrows(IllegalStateException.class,
                () -> CollectorApplication.collectorClock(kis, TestCalendars.standard(), Clock.systemUTC()));
    }

    @Test
    void metricsAreServedOnlyOnLoopbackWithHealthAndPrometheus() {
        Properties base = load("application.yml");
        assertEquals("127.0.0.1", base.getProperty("server.address"));
        assertEquals("8081", base.getProperty("server.port"));
        assertEquals("health,prometheus", base.getProperty("management.endpoints.web.exposure.include"));
        for (String profile : List.of("application-kis.yml", "application-kis-paper.yml")) {
            Properties p = load(profile);
            assertNull(p.getProperty("server.address"), profile + " must not open the port to other machines");
            assertNull(p.getProperty("management.endpoints.web.exposure.include"), profile);
        }
    }

    private static DailyCloseProperties bindDaily(Properties... layers) {
        Map<Object, Object> merged = new HashMap<>();
        for (Properties l : layers) {
            merged.putAll(l);
        }
        return new Binder(List.of(new MapConfigurationPropertySource(merged)), null,
                ApplicationConversionService.getSharedInstance())
                .bind("collector.daily-close", DailyCloseProperties.class).get();
    }

    /** compose.yaml 이 넘기는 환경변수 이름(COLLECTOR_DAILYCLOSE_*)이 실제로 설정에 묶이는지. 이름이 틀리면 조용히 무시되기 때문이다. */
    @Test
    void theEnvironmentVariablesComposePassesBindToTheDailyCloseSettings() {
        var env = new org.springframework.core.env.SystemEnvironmentPropertySource("systemEnvironment", new HashMap<String, Object>(Map.of(
                "COLLECTOR_DAILYCLOSE_RUNONSTART", "true", "COLLECTOR_DAILYCLOSE_MARKETS", "F,CM",
                "COLLECTOR_DAILYCLOSE_LOOKBACKDAYS", "15")));
        DailyCloseProperties p = new Binder(org.springframework.boot.context.properties.source.ConfigurationPropertySources.from(env))
                .bind("collector.daily-close", DailyCloseProperties.class).get();
        assertTrue(p.runOnStart());
        assertEquals(List.of("F", "CM"), p.markets());
        assertEquals(15, p.lookbackDays());
    }

    @Test
    void dailyCloseIsOffForTheSimulatorAndOnForBothKisProfiles() {
        DailyCloseProperties sim = bindDaily(load("application.yml"));
        assertFalse(sim.enabled(), "the simulator has no REST API");
        assertEquals(LocalTime.of(16, 0), sim.runAt());
        assertEquals(Duration.ofMinutes(15), sim.afterClose());
        assertEquals(5, sim.lookbackDays());
        assertEquals(List.of("F"), sim.markets(), "CM is turned on only after the first real call shows it works");
        assertFalse(sim.runOnStart());
        assertTrue(bindDaily(load("application.yml"), load("application-kis.yml")).enabled());
        assertFalse(bindDaily(load("application.yml"), load("application-kis.yml")).runOnStart(), "the first real call turns it on by hand");
        assertTrue(bindDaily(load("application.yml"), load("application-kis-paper.yml")).enabled());
    }

    /** Helm 차트의 probe(/actuator/health/liveness·readiness)가 쓰는 설정. 빠지면 probe 가 404 로 실패해 파드가 계속 재시작된다. */
    @Test
    void kubernetesProbesAreEnabledOutsideKubernetesToo() {
        Properties base = load("application.yml");
        assertEquals("true", base.getProperty("management.endpoint.health.probes.enabled"));
        assertEquals("health,prometheus", base.getProperty("management.endpoints.web.exposure.include"));
    }

    @Test
    void approvalKeyTtlDefaultsToTheAssumed24Hours() {
        assertEquals(Duration.ofHours(24), bind(load("application.yml")).approval().keyTtl());
        assertEquals(Duration.ofHours(24), bind(load("application.yml"), load("application-kis-paper.yml"))
                .approval().keyTtlOrDefault());
        Properties noTtl = load("application.yml");
        noTtl.remove("collector.approval.key-ttl");
        assertEquals(Duration.ofHours(24), bind(noTtl).approval().keyTtlOrDefault());
    }
}
