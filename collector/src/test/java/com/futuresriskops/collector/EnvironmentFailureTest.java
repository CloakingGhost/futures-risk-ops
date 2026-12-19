package com.futuresriskops.collector;

import static org.junit.jupiter.api.Assertions.assertDoesNotThrow;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import com.futuresriskops.collector.daily.DailyCloseProperties;
import java.net.ConnectException;
import java.net.UnknownHostException;
import java.sql.SQLException;
import java.util.HashMap;
import java.util.Map;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.junit.jupiter.params.provider.ValueSource;
import org.springframework.boot.context.properties.bind.BindException;
import org.springframework.boot.context.properties.bind.Binder;
import org.springframework.boot.context.properties.source.ConfigurationPropertySources;
import org.springframework.boot.convert.ApplicationConversionService;
import org.springframework.boot.diagnostics.FailureAnalysis;
import org.springframework.boot.diagnostics.FailureAnalyzer;
import org.springframework.core.env.StandardEnvironment;
import org.springframework.core.env.SystemEnvironmentPropertySource;
import org.springframework.core.io.support.SpringFactoriesLoader;

/** 환경변수를 잘못 넣은 네 경우(없음, 형식, 값, 이름)에 시작이 멈추고 로그에 고칠 이름이 나오는지 본다. DB·KIS 에 붙지 않는다. */
class EnvironmentFailureTest {

    /** 차트와 compose 가 넣는 이름, 쿠버네티스가 Service 마다 넣는 이름. */
    private static Map<String, String> good() {
        Map<String, String> env = new HashMap<>();
        for (String name : new String[] {"SPRING_PROFILES_ACTIVE", "SPRING_DATASOURCE_URL", "POSTGRES_USER", "POSTGRES_PASSWORD", "KIS_APP_KEY",
                "KIS_APP_SECRET", "COLLECTOR_SOURCE", "COLLECTOR_WSURL", "COLLECTOR_WS_URL", "COLLECTOR_SYMBOLS_0", "COLLECTOR_INSTRUMENTS_QUOTES",
                "COLLECTOR_SESSION_CALENDAR", "COLLECTOR_DAILYCLOSE_RUNONSTART", "COLLECTOR_DAILYCLOSE_MARKETS", "COLLECTOR_DAILYCLOSE_LOOKBACKDAYS",
                "COLLECTOR_PROFILE", "COLLECTOR_SERVICE_HOST", "COLLECTOR_SERVICE_PORT", "COLLECTOR_SERVICE_PORT_MANAGEMENT", "COLLECTOR_PORT",
                "COLLECTOR_PORT_8081_TCP_ADDR", "POSTGRES_SERVICE_HOST", "POSTGRES_PORT", "POSTGRES_PORT_5432_TCP", "JAVA_TOOL_OPTIONS", "TZ"}) {
            env.put(name, "FAKEVALUE");
        }
        return env;
    }

    @Test
    void namesUsedByTheChartComposeAndKubernetesPass() {
        assertDoesNotThrow(() -> EnvironmentCheck.check(good()));
        assertDoesNotThrow(() -> EnvironmentCheck.check(Map.of("PATH", "x", "POSTGRES_USER", "FAKEVALUE", "POSTGRES_PASSWORD", "FAKEVALUE")));
    }

    @ParameterizedTest
    @ValueSource(strings = {"POSTGRES_USER", "POSTGRES_PASSWORD"})
    void missingDatabaseAccountStopsTheStart(String name) {
        Map<String, String> env = good();
        env.put(name, " ");
        assertTrue(assertThrows(IllegalStateException.class, () -> EnvironmentCheck.check(env)).getMessage().contains(name + " is required"));
        env.remove(name);
        assertTrue(assertThrows(IllegalStateException.class, () -> EnvironmentCheck.check(env)).getMessage().contains(name + " is required"));
    }

    @ParameterizedTest
    @CsvSource({
        "SPRING_DATASOURCE_URL, SPRING_DATASOURCE_URLL",
        "SPRING_DATASOURCE_URL, SPRING_DATASORCE_URL",
        "POSTGRES_PASSWORD, POSTGRES_PASSWROD",
        "KIS_APP_SECRET, KIS_APP_SECERT",
        "COLLECTOR_SOURCE, COLLECTOR_SORCE",
        "COLLECTOR_DAILYCLOSE_LOOKBACKDAYS, COLLECTOR_DAILYCLOSE_LOOKBACKDAY"})
    void misspelledNameStopsTheStartAndNamesBothWithoutTheValue(String right, String wrong) {
        Map<String, String> env = good();
        env.put(wrong, env.remove(right));
        String message = assertThrows(IllegalStateException.class, () -> EnvironmentCheck.check(env)).getMessage();
        assertTrue(message.contains(right) && message.contains(wrong), message);
        assertFalse(message.contains("FAKEVALUE"), message);
    }

    @Test
    void aSimilarExtraNameIsFineWhenTheRightOneIsThere() {
        Map<String, String> env = good();
        env.put("KIS_APP_KEY2", "FAKEVALUE");
        assertDoesNotThrow(() -> EnvironmentCheck.check(env));
        env.put("COLLECTOR_NO_SUCH_THING", "FAKEVALUE");
        assertThrows(IllegalStateException.class, () -> EnvironmentCheck.check(env));
    }

    private static String bindFailure(Class<?> type, String prefix, Map<String, Object> vars) {
        StandardEnvironment env = new StandardEnvironment();
        env.getPropertySources().addFirst(new SystemEnvironmentPropertySource("test-systemEnvironment", vars));
        Binder binder = new Binder(ConfigurationPropertySources.get(env), null, ApplicationConversionService.getSharedInstance());
        Throwable t = assertThrows(BindException.class, () -> binder.bind(prefix, type));
        StringBuilder all = new StringBuilder();
        for (; t != null; t = t.getCause()) {
            all.append(t.getMessage()).append('\n');
        }
        return all.toString();
    }

    @Test
    void wrongTypeNamesTheProperty() {
        String message = bindFailure(DailyCloseProperties.class, "collector.daily-close", Map.of("COLLECTOR_DAILYCLOSE_LOOKBACKDAYS", "five"));
        assertTrue(message.contains("lookback-days"), message);
    }

    @ParameterizedTest
    @ValueSource(strings = {"", "http//kis.example/x", "htps://kis.example", "ws://"})
    void malformedWebsocketAddressFailsAtStartInsteadOfStoppingQuietly(String url) {
        String message = bindFailure(CollectorProperties.class, "collector", Map.of("COLLECTOR_WSURL", url, "COLLECTOR_SOURCE", "SIMULATOR"));
        assertTrue(message.contains("collector.ws-url"), message);
    }

    @Test
    void databaseFailuresNameTheVariableToCheck() {
        assertAdvice(new SQLException("failed", "08001", new UnknownHostException("postgress")), "host name in SPRING_DATASOURCE_URL");
        assertAdvice(new SQLException("failed", "08001", new ConnectException("refused")), "port in SPRING_DATASOURCE_URL");
        assertAdvice(new SQLException("failed", "28P01"), "POSTGRES_USER and POSTGRES_PASSWORD");
        assertAdvice(new SQLException("failed", "3D000"), "database name in SPRING_DATASOURCE_URL");
        assertNull(new DatabaseFailureAnalyzer().analyze(new SQLException("syntax", "42601")));
    }

    private static void assertAdvice(SQLException e, String advice) {
        FailureAnalysis a = new DatabaseFailureAnalyzer().analyze(new IllegalStateException("bean", new SQLException("pool", e)));
        assertNotNull(a);
        assertTrue(a.getAction().contains(advice), a.getAction());
    }

    @Test
    void springFindsTheAnalyzer() {
        assertEquals(1, SpringFactoriesLoader.loadFactoryNames(FailureAnalyzer.class, null).stream()
                .filter(DatabaseFailureAnalyzer.class.getName()::equals).count());
    }
}
