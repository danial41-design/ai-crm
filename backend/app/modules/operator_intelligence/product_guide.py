"""Verified navigation answers for the AI Operator.

These answers describe the shipped IFlowCRM UI, rather than relying on the language
model's generic knowledge of CRMs.  Keep this small, explicit and independent of a
tenant's data: a route must never expose another organization's settings or records.
"""

from __future__ import annotations

import re


def navigation_answer(question: str) -> str | None:
    """Return a deterministic answer for a known IFlowCRM navigation question."""
    text = question.casefold()

    asks_knowledge = bool(re.search(r"баз[ауе]\s+знани|knowledge", text))
    asks_price_list = bool(re.search(r"прайс|ценник|price\s*list", text))
    asks_add = bool(
        re.search(r"(?:где|как).{0,50}(?:добав|загруз)|добав.{0,30}(?:прайс|ценник)", text)
    )
    if asks_knowledge or (asks_price_list and asks_add):
        return (
            "Прайс добавляется не отдельным разделом. Откройте «Настройки» → "
            "«База знаний ИИ» → «Загрузить материалы», выберите файл, укажите название "
            "и нажмите «Загрузить». Если ИИ должен отправлять этот прайс клиентам, "
            "отметьте «ИИ может отправлять клиентам»."
        )

    if "интеграц" in text and re.search(r"(?:где|как).{0,50}(?:подключ|настро|добав)", text):
        return (
            "Откройте «Настройки» → «Интеграции», выберите нужный сервис "
            "и заполните его параметры подключения."
        )

    if "воронк" in text and re.search(r"(?:где|как).{0,50}(?:добав|настро|созда)", text):
        return "Воронки и этапы настраиваются в «Настройки» → «Воронки»."

    asks_autopilot_log = "автопилот" in text and bool(
        re.search(r"(?:что|где|как).{0,50}(?:дела|истори|журнал|посмотр)", text)
    )
    asks_event_log = "журнал" in text and bool(
        re.search(r"(?:действ|событ|касани)|(?:где|как).{0,50}(?:наход|посмотр|найти|провер)", text)
    )
    if asks_autopilot_log or asks_event_log:
        return (
            "Действия автопилота смотрите в «Настройки» → «Журнал событий». "
            "Там видны отправки, ошибки и изменения очереди касаний."
        )

    return None


GUIDE_FOR_MODEL = """ПРОВЕРЕННАЯ КАРТА ИНТЕРФЕЙСА IFLOWCRM:
- Прайс, презентация, инструкция и другие файлы для ответов ИИ: «Настройки» →
  «База знаний ИИ» → «Загрузить материалы». Это не пункт главного меню.
- Чтобы ИИ мог отправлять загруженный прайс: при загрузке включить «ИИ может отправлять
  клиентам»; условия отправки редактируются у самого материала.
- Воронки и этапы: «Настройки» → «Воронки».
- Подключения: «Настройки» → «Интеграции».
- События и ошибки: «Настройки» → «Журнал событий».
- История работы автопилота (отправки, ошибки, очередь): «Настройки» → «Журнал событий».
Если маршрут отсутствует в этой карте, не придумывай названия экранов или кнопок;
честно скажи, что не можешь подтвердить путь в текущей версии."""
