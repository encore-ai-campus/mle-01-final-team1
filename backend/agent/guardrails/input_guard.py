"""로컬 입력 길이와 형식만 검증. 개인정보/인증 승인은 서버 서비스의 책임."""
from agent.node_agents.final_advice_agent.tools.result_resolver import latest_question


def validate_input(state):
    question=latest_question(state)
    if not question.strip() or len(question)>16000 or '\x00' in question:
        raise ValueError('INVALID_USER_INPUT')
    return question
