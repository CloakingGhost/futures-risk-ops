# syntax=docker/dockerfile:1
# collector 이미지. 멀티모듈이라 저장소 루트에서 빌드한다:
#   docker build -f collector/Dockerfile -t futures-risk-ops-collector:local .
# 키·DB 계정은 이미지에 넣지 않고 실행할 때 환경변수로 받는다(compose.yaml).

FROM eclipse-temurin:17-jdk AS build
# CI 만 넘긴다(-I .github/ci-init.gradle: Maven Central 미러를 먼저 본다, docs/ci.md). PC 빌드는 비어 있다
ARG GRADLE_ARGS=""
WORKDIR /src
COPY . .
# Windows 에서 복사하면 실행 권한이 빠질 수 있어 다시 준다. 테스트는 이미지 밖(./gradlew test)에서 돌린다
# 동시에(병렬로) 빌드하면서, 세 Gradle 프로세스가 똑같은 캐시 볼륨(/root/.gradle)의 락 파일(journal-1.lock)을 서로 잡으려고 경쟁했기 때문에 `,sharing=locked`로 막음
RUN --mount=type=cache,target=/root/.gradle,sharing=locked \
    chmod +x gradlew \
    && ./gradlew --no-daemon -q $GRADLE_ARGS :collector:bootJar \
    && find collector/build/libs -name '*.jar' ! -name '*-plain.jar' -exec cp {} /app.jar \;

FROM eclipse-temurin:17-jre
# 베이스 이미지가 다시 빌드되기 전에 나온 OS 보안 패치를 받는다. 2026-12-11 glibc CVE-2026-136270(HIGH)이
# Ubuntu 에서는 고쳐졌는데 temurin 이미지에 아직 없어 CI Trivy 가 막혔다(docs/ci.md). 새 패키지는 설치하지 않는다
# 2026-12-16 베이스(Ubuntu 26.04)에 딸린 /usr/bin/pebble(Go, apt 패키지 아님)이 Go stdlib HIGH 5건으로 Trivy 를 막았다.
# 이 이미지는 pebble 을 쓰지 않고 apt 로도 못 고치므로 지운다(.trivyignore 로 숨기지 않는다)
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && rm -f /usr/bin/pebble \
    && useradd --system --no-create-home --uid 10001 app
WORKDIR /app
COPY --from=build /app.jar app.jar
USER app
# 컨테이너 안에서는 모든 주소에서 받아야 다른 컨테이너·호스트가 붙는다. 호스트 쪽 공개는 compose 가 127.0.0.1 로 묶는다
ENV SERVER_ADDRESS=0.0.0.0
EXPOSE 8081
ENTRYPOINT ["java", "-jar", "/app/app.jar"]
