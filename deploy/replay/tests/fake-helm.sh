#!/usr/bin/env bash
# 시험용 가짜 helm. 받은 인자를 $FAKE_LOG 에 적는다.
printf '%s\n' "helm $*" >> "$FAKE_LOG"
