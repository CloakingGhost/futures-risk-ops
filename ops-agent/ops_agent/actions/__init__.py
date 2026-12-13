"""승인형 조치 실행기(U5). python -m ops_agent.actions

모델(claude)은 여기에 닿지 못한다. 모델은 보고에 '제안 조치'를 적을 뿐이고, 요청은 사람이 승인해야 실행된다.
조치는 허용 표(model.ACTIONS)의 넷뿐이고, 모든 단계는 해시 체인 감사 로그(audit.py)에 남는다.
"""
