package com.futuresriskops.collector;

import java.net.ConnectException;
import java.net.SocketTimeoutException;
import java.net.UnknownHostException;
import java.sql.SQLException;
import org.springframework.boot.diagnostics.AbstractFailureAnalyzer;
import org.springframework.boot.diagnostics.FailureAnalysis;

/**
 * 시작할 때 DB 에 붙지 못하면 어느 환경변수를 볼지 로그에 적는다. 드라이버 오류에는 '호스트를 모름', '비밀번호 틀림'만 나오고
 * 환경변수 이름은 나오지 않아 사람이 거꾸로 찾아야 했다. 값은 쓰지 않는다. DB 접속 오류가 아니면 스프링의 원래 출력에 맡긴다.
 */
class DatabaseFailureAnalyzer extends AbstractFailureAnalyzer<SQLException> {

    @Override
    protected FailureAnalysis analyze(Throwable rootFailure, SQLException cause) {
        for (Throwable t = cause; t != null; t = t.getCause()) {
            if (t instanceof UnknownHostException) {
                return found("unknown database host '" + t.getMessage() + "'", "the host name in SPRING_DATASOURCE_URL", rootFailure);
            }
            if (t instanceof ConnectException || t instanceof SocketTimeoutException) {
                return found("the database does not answer", "the host and port in SPRING_DATASOURCE_URL, and that the database is running", rootFailure);
            }
            String state = t instanceof SQLException e && e.getSQLState() != null ? e.getSQLState() : "";
            if (state.startsWith("28")) {
                return found("the database refused the login", "POSTGRES_USER and POSTGRES_PASSWORD", rootFailure);
            }
            if (state.equals("3D000")) {
                return found("the database name does not exist", "the database name in SPRING_DATASOURCE_URL", rootFailure);
            }
        }
        return null;
    }

    private static FailureAnalysis found(String what, String check, Throwable failure) {
        return new FailureAnalysis("Cannot connect to the database at startup: " + what + ".", "Check environment variable(s): " + check + ".", failure);
    }
}
