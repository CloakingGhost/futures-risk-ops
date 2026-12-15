package com.futuresriskops.replayer;

import java.util.concurrent.atomic.AtomicLong;

/**
 * 실행 중에 바꾸는 재생 상태: 배속, 일시정지. 제어 HTTP({@link ControlServer})와 재생({@link ReplaySource})이 같이 본다.
 * 배속을 바꿔도 재생 위치는 그대로다(재시작하면 처음으로 돌아가 누적거래량이 되감기므로 재시작으로 바꾸지 않는다).
 */
public final class ReplayControl {

    public static final double MIN_SPEED = 0.1;
    /** 이 값이면 기다리지 않고 가능한 한 빨리 보낸다. */
    public static final double MAX_SPEED = 1000;

    private volatile double speed;
    private volatile boolean paused;
    private volatile boolean finished;
    private final AtomicLong sent = new AtomicLong();

    public ReplayControl(double speed) {
        setSpeed(speed);
    }

    public double speed() {
        return speed;
    }

    /** @throws IllegalArgumentException 범위 밖 */
    public void setSpeed(double value) {
        if (!(value >= MIN_SPEED && value <= MAX_SPEED)) {
            throw new IllegalArgumentException("speed must be between " + MIN_SPEED + " and " + MAX_SPEED);
        }
        speed = value;
    }

    public boolean paused() {
        return paused;
    }

    public void pause() {
        paused = true;
    }

    public void resume() {
        paused = false;
    }

    public boolean finished() {
        return finished;
    }

    void markFinished() {
        finished = true;
    }

    long sent() {
        return sent.get();
    }

    void countSent() {
        sent.incrementAndGet();
    }

    /** 상태 JSON(값은 숫자·불리언뿐, 체결 내용은 없다). */
    public String statusJson() {
        return String.format(java.util.Locale.ROOT, "{\"speed\":%s,\"paused\":%s,\"finished\":%s,\"sent\":%d}",
                speed, paused, finished, sent());
    }
}
