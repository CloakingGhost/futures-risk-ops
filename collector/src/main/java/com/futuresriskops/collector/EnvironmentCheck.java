package com.futuresriskops.collector;

import com.futuresriskops.collector.daily.DailyCloseProperties;
import java.lang.reflect.RecordComponent;
import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.TreeSet;

/**
 * 스프링이 뜨기 전에 환경변수의 <b>이름</b>을 본다. 스프링은 모르는 환경변수를 조용히 무시하므로, 이름에 오타가 나면 기본값으로
 * 떠서 엉뚱한 곳에 붙거나 설정이 안 먹은 채로 돈다. 그런 배포는 조용히 도는 것보다 시작에서 멈추는 편이 낫다.
 *
 * <ul>
 *   <li>{@code COLLECTOR_*} 인데 설정에 없는 이름이면 실패한다.</li>
 *   <li>DB 계정({@code POSTGRES_USER}, {@code POSTGRES_PASSWORD})이 없거나 비어 있으면 실패한다. 스프링은 풀지 못한 자리를
 *       {@code ${POSTGRES_USER}} 글자 그대로 계정으로 써서, 변수가 없는데도 '비밀번호가 틀렸다'로 보인다(2026-12-19 확인).</li>
 *   <li>꼭 쓰는 이름이 없고 그와 두 글자 안으로 비슷한 이름이 있으면 오타로 보고 실패한다.</li>
 * </ul>
 * 메시지에는 이름만 쓰고 값은 쓰지 않는다(절대 규칙 2).
 */
final class EnvironmentCheck {

    private static final List<String> WATCHED = List.of("SPRING_DATASOURCE_URL", "SPRING_PROFILES_ACTIVE", "POSTGRES_USER",
            "POSTGRES_PASSWORD", "KIS_APP_KEY", "KIS_APP_SECRET", "KIS_PAPER_APP_KEY", "KIS_PAPER_APP_SECRET");
    private static final List<String> REQUIRED = List.of("POSTGRES_USER", "POSTGRES_PASSWORD");
    /** compose 가 프로필을 고를 때 쓰는 이름. .env 를 불러온 터미널에는 이것도 들어 있다. */
    private static final String COMPOSE_PROFILE = "COLLECTOR_PROFILE";

    private EnvironmentCheck() {
    }

    static void check(Map<String, String> env) {
        Set<String> known = knownNames();
        List<String> problems = new ArrayList<>();
        for (String name : new TreeSet<>(env.keySet())) {
            if (name.startsWith("COLLECTOR_") && !known.contains(name.replaceFirst("(_\\d+)+$", "")) && !fromKubernetes(name)) {
                String near = nearest(name, known);
                problems.add("unknown environment variable " + name + (near == null ? "" : " (did you mean " + near + "?)"));
            } else if (!WATCHED.contains(name)) {
                String near = nearest(name, WATCHED);
                if (near != null && !env.containsKey(near)) {
                    problems.add("environment variable " + near + " is not set but " + name + " is (misspelled name?)");
                }
            }
        }
        for (String name : REQUIRED) {
            String value = env.get(name);
            if (value == null || value.isBlank()) {
                problems.add("environment variable " + name + " is required");
            }
        }
        if (!problems.isEmpty()) {
            throw new IllegalStateException("bad environment: " + String.join("; ", problems));
        }
    }

    /** 쿠버네티스가 Service 마다 넣는 이름(COLLECTOR_SERVICE_HOST, COLLECTOR_PORT_8081_TCP_ADDR 등). 사람이 적은 것이 아니다. */
    private static boolean fromKubernetes(String name) {
        return name.matches("COLLECTOR_(SERVICE_(HOST|PORT)|PORT)(_.*)?");
    }

    static Set<String> knownNames() {
        Set<String> names = new TreeSet<>();
        names.add(COMPOSE_PROFILE);
        add(names, "COLLECTOR", "COLLECTOR", CollectorProperties.class);
        add(names, "COLLECTOR_DAILYCLOSE", "COLLECTOR_DAILY_CLOSE", DailyCloseProperties.class);
        return names;
    }

    /** 스프링이 받는 두 모양: 낱말을 붙인 것(WSURL)과 낱말마다 밑줄을 넣은 옛 모양(WS_URL). */
    private static void add(Set<String> names, String joined, String split, Class<?> type) {
        for (RecordComponent c : type.getRecordComponents()) {
            String j = joined + "_" + c.getName().toUpperCase(Locale.ROOT);
            String s = split + "_" + c.getName().replaceAll("([A-Z])", "_$1").toUpperCase(Locale.ROOT);
            if (c.getType().isRecord()) {
                add(names, j, s, c.getType());
            } else {
                names.add(j);
                names.add(s);
            }
        }
    }

    private static String nearest(String name, Iterable<String> candidates) {
        String best = null;
        int least = 3;
        for (String c : candidates) {
            int d = distance(name, c);
            if (d < least) {
                least = d;
                best = c;
            }
        }
        return best;
    }

    /** 한 글자를 넣고 빼고 바꾸는 횟수(레벤슈타인 거리). */
    private static int distance(String a, String b) {
        int[] row = new int[b.length() + 1];
        for (int j = 0; j <= b.length(); j++) {
            row[j] = j;
        }
        for (int i = 1; i <= a.length(); i++) {
            int diagonal = row[0];
            row[0] = i;
            for (int j = 1; j <= b.length(); j++) {
                int above = row[j];
                row[j] = Math.min(Math.min(above, row[j - 1]) + 1, diagonal + (a.charAt(i - 1) == b.charAt(j - 1) ? 0 : 1));
                diagonal = above;
            }
        }
        return row[b.length()];
    }
}
