# syntax=docker/dockerfile:1
# replayer 이미지. 멀티모듈이라 저장소 루트에서 빌드한다:
#   docker build -f replayer/Dockerfile -t futures-risk-ops-replayer:local .
# 이미지에는 재생할 파일이 없다. deploy/replay/up.sh 가 띄운 뒤 /data 에 넣는다(실제 체결 파일을 이미지·레지스트리에 넣지 않는다).
# 키가 필요 없다.

FROM eclipse-temurin:17-jdk AS build
WORKDIR /src
COPY . .
# Windows 에서 복사하면 실행 권한이 빠질 수 있어 다시 준다. 테스트는 이미지 밖(./gradlew test)에서 돌린다
RUN --mount=type=cache,target=/root/.gradle \
    chmod +x gradlew \
    && ./gradlew --no-daemon -q :replayer:installDist

FROM eclipse-temurin:17-jre
RUN useradd --system --no-create-home --uid 10001 app \
    && mkdir /data && chown app /data
WORKDIR /app
COPY --from=build /src/replayer/build/install/replayer/ /app/
USER app
# 웹소켓은 모든 주소에서 받는다(collector 가 Toxiproxy 를 거쳐 붙는다). 제어 HTTP 는 파드 안 127.0.0.1 에만 연다(kubectl exec 로 부름)
ENV SIM_SERVER_HOST=0.0.0.0 \
    REPLAY_CONTROL_HOST=127.0.0.1 \
    REPLAY_CONTROL_PORT=18090 \
    REPLAY_FILE=/data/replay.csv.gz \
    REPLAY_WAIT_FOR_FILE=true
EXPOSE 18080 18090
ENTRYPOINT ["/app/bin/replayer"]
