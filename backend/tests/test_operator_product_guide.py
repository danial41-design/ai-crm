from app.modules.operator_intelligence.product_guide import navigation_answer


def test_knowledge_base_route_is_the_real_iflow_route() -> None:
    answer = navigation_answer("нет я имею где вообще добавлять базу знаний")
    assert answer is not None
    assert "Настройки» → «База знаний ИИ»" in answer
    assert "главного меню" not in answer


def test_price_list_route_explains_how_to_make_it_sendable() -> None:
    answer = navigation_answer("как добавить ещё один прайс?")
    assert answer is not None
    assert "ИИ может отправлять клиентам" in answer


def test_unknown_route_is_left_to_the_conversation_model() -> None:
    assert navigation_answer("где поменять неизвестную настройку") is None


def test_autopilot_activity_log_uses_the_events_journal() -> None:
    answer = navigation_answer("где посмотреть что делал автопилот")
    assert answer is not None
    assert "Настройки» → «Журнал событий»" in answer
    assert "журнале касаний" not in answer
