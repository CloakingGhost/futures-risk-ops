# 동기화 창 판단(source 로 읽는다). project.yaml 의 deny 창 두 개와 같은 규칙이다. 시험: deploy/argocd/test-check.sh
#   deny 평일 08:30~16:05, deny 평일 17:45~다음 날 06:15(금요일 밤은 토 06:15 까지)
#   → 열림: 월 00:00~08:30(주말에서 이어짐), 화~금 06:15~08:30, 평일 16:05~17:45, 토 06:15~, 일 종일

# in_window <요일 1=월…7=일> <HHMM> : 열려 있으면 0
in_window() {
    local dow="$1" hm=$((10#$2))
    case "$dow" in
        6) [ "$hm" -ge 615 ] ;;
        7) true ;;
        1) [ "$hm" -lt 830 ] || { [ "$hm" -ge 1605 ] && [ "$hm" -lt 1745 ]; } ;;
        2|3|4|5) { [ "$hm" -ge 615 ] && [ "$hm" -lt 830 ]; } || { [ "$hm" -ge 1605 ] && [ "$hm" -lt 1745 ]; } ;;
        *) return 2 ;;
    esac
}
