"""Per-language catalog of UI-visible runtime strings.

Story story-v1.2.11-ui-english-localization.md: every string the Status
Console or Touchstrip can display that is produced on the Python side
lives here, in one catalog keyed by UI language. The runtime resolves
strings through this module using [ui].language from config.py; nothing
outside this module hardcodes UI-visible prose.

Boundary: this is UI chrome only. The dialog language - the Russian
system prompt, TTS output, and speech markup - is runtime data, not UI
text, and is deliberately not represented here.
"""

from jarvis.ui.contract import ModuleId, RuntimeState

SUPPORTED_UI_LANGUAGES = ("en", "ru")
DEFAULT_UI_LANGUAGE = "en"

# Labels/default substatus text for each RuntimeState. Kept out of app.js
# so the mapping is covered by a pure Python test and localizes in one
# place (see status_console.runtime_state_payload()).
_RUNTIME_STATE_TEXT: dict[str, dict[RuntimeState, tuple[str, str]]] = {
    "en": {
        RuntimeState.IDLE: ("Idle", 'Say "Jarvis" to begin.'),
        RuntimeState.WARMING: (
            "Warming up (local)",
            "Loading the model into GPU memory...",
        ),
        RuntimeState.LISTENING: ("Ready", "Waiting for a request"),
        RuntimeState.MCP_WAITING: ("MCP waiting", "Waiting for a request"),
        RuntimeState.THINKING: (
            "Thinking",
            "Gathering context and composing a response...",
        ),
        RuntimeState.SPEAKING: ("Speaking", "Speaking the response aloud..."),
        RuntimeState.ERROR: ("Error", ""),
    },
    "ru": {
        RuntimeState.IDLE: ("Ожидание", "Скажите «Джарвис», чтобы начать."),
        RuntimeState.WARMING: (
            "Прогрев (локально)",
            "Модель загружается в память GPU...",
        ),
        RuntimeState.LISTENING: ("Готов", "Ожидаю запрос"),
        RuntimeState.MCP_WAITING: ("MCP ожидает", "Ожидаю запрос"),
        RuntimeState.THINKING: ("Думаю", "Собираю контекст и формирую ответ..."),
        RuntimeState.SPEAKING: ("Отвечаю", "Произношу ответ вслух..."),
        RuntimeState.ERROR: ("Ошибка", ""),
    },
}

# Genitive-friendly module names used inside the module-reset message.
_MODULE_LABELS: dict[str, dict[ModuleId, str]] = {
    "en": {
        ModuleId.BACKEND: "model/backend",
        ModuleId.MICROPHONE: "microphone",
        ModuleId.TTS: "TTS",
        ModuleId.MEMORY: "memory",
        ModuleId.VISION: "vision/screen",
        ModuleId.CAMERA: "camera",
    },
    "ru": {
        ModuleId.BACKEND: "модели/backend",
        ModuleId.MICROPHONE: "микрофона",
        ModuleId.TTS: "TTS",
        ModuleId.MEMORY: "памяти",
        ModuleId.VISION: "vision/экрана",
        ModuleId.CAMERA: "камеры",
    },
}

_MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        # Runtime substatus lines pushed by main.py/ui_transport.py.
        "warming_model": "Warming up the model...",
        "ready_to_listen": "Waiting for a request",
        "processing_voice": "Processing voice...",
        "processing_text": "Processing text...",
        "processing_attachment": "Processing attachment...",
        "speaking_response": "Speaking the response...",
        "voice_guide_preparing": "Preparing an external answer...",
        "voice_guide_speaking": "Speaking an external answer...",
        # Microphone module-health details. "not in use" (user-muted) is
        # the wording settled by story-v1.2.10-task-5-ui-cosmetic-polish.md.
        "mic_detail_listening": "listening",
        "mic_detail_muted": "not in use",
        "mic_detail_capture_failed": "capture stopped",
        "mic_detail_off_mcp_mode": "off in MCP mode",
        "mic_detail_off_proxy_not_started": "off: the personal proxy did not start",
        # Module-health details published by ModuleHealthTracker.
        "backend_detail_ready": "responding",
        "backend_detail_proxy_ready": "check model ready",
        "backend_detail_warmup_failed": "warm-up failed",
        "backend_detail_request_failed": "request failed",
        "tts_detail_ready": "speaking",
        "tts_detail_failed": "synthesis failed",
        "tts_detail_load_failed": "engine load failed",
        "tts_detail_muted": "muted",
        "vision_detail_ready": "capture ok",
        "vision_detail_failed": "capture failed",
        "camera_detail_disabled": "privacy off",
        "camera_detail_ready": "ready",
        "camera_detail_partial": "some cameras unreachable",
        "camera_detail_failed": "capture failed",
        "memory_detail_ready": "ready",
        "memory_detail_semantic_down": "semantic search unavailable",
        "memory_detail_file_full": "memory file full",
        "memory_detail_files_unreadable": "memory files unreadable",
        # System event ui_message strings.
        "camera_sources_unreachable": "Camera on, but unreachable: {sources}",
        "context_reset": "Conversation context reset",
        "module_reset_unsupported": (
            "Reset of {module} requested, but not supported by the engine yet"
        ),
        "hidden_mode_enabled": "Hidden mode activated: screen preview is hidden",
        "open_mode_restored": "Open mode restored",
        "shutdown_requested": "Jarvis shutdown requested",
        "debug_mode_active": (
            "Debug mode is active: this session's model exchange is being "
            "recorded and privacy is not guaranteed"
        ),
        "model_options_failed": (
            "Failed to fetch the Ollama model list - showing the current value"
        ),
        "microphone_options_failed": (
            "Failed to fetch the microphone list - showing the current value"
        ),
        "microphone_capture_failed": (
            "The microphone stopped: Jarvis no longer hears you. Check the "
            "microphone in Settings and restart."
        ),
        "mic_toggle_after_capture_failed": (
            "The microphone is stopped: sleep/wake changes nothing until restart"
        ),
        "config_save_rejected_no_model": "Save cancelled: no model selected",
        "config_save_rejected_invalid": (
            "Save cancelled: some settings values are invalid"
        ),
        "config_save_rejected_would_not_load": (
            "Save cancelled, Jarvis could not start with these settings: {reason}"
        ),
        "config_saved_restart_to_apply": "Settings saved - restart Jarvis to apply",
        "warmup_failed": "Model warm-up failed - the first response may be slow",
        "warmup_succeeded": "Model warm-up complete",
        "personal_proxy_ready": "Personal proxy ready: the check model is warmed up",
        "personal_proxy_starting": "The personal proxy is still starting.",
        "mic_awake": "Microphone woken up",
        "mic_asleep": "Microphone put to sleep",
        "reasoning_level_off": "Reasoning level: off",
        "reasoning_level_low": "Reasoning level: low",
        "reasoning_level_medium": "Reasoning level: medium",
        "reasoning_level_high": "Reasoning level: high",
        # Response mode system events (story-v1.9.0 task 2).
        "response_mode_text": "Response mode: text",
        "response_mode_voice": "Response mode: voice",
        "response_mode_text_voice": "Response mode: text+voice",
        # MCP host/interception system events (story-v1.4.0 task 3).
        "mcp_enabled": "MCP enabled",
        "mcp_enabled_degraded": "MCP enabled (not everything connected)",
        "mcp_disabled": "MCP disabled",
        "mcp_server_unavailable": "Server {server} is unavailable",
        "mcp_mode_token_file_unusable": (
            "MCP server not started: the token file {path} cannot be used; "
            "see [mcp_mode].token_file"
        ),
        "mcp_mode_port_unavailable": (
            "MCP server not started: port {port} is unavailable; change [mcp_mode].port"
        ),
        "personal_proxy_control_refused": (
            "Personal proxy mode: this control is not available"
        ),
        "personal_proxy_inbox_full": (
            "Personal proxy: the input queue is full, a message was dropped"
        ),
        "personal_proxy_not_started_topics_file": (
            "Personal proxy not started: the topics file cannot be used; "
            "see [personal_proxy].topics_file"
        ),
        "personal_proxy_not_started_public_names_file": (
            "Personal proxy not started: the public names file cannot be used; "
            "see [personal_proxy].public_names_file"
        ),
        "personal_proxy_not_started_api_key": (
            "Personal proxy not started: the API key variable is missing or "
            "unusable; see [personal_proxy].api_key_env"
        ),
        "personal_proxy_not_started_endpoint": (
            "Personal proxy not started: the endpoint must be https or a local "
            "http address; see [personal_proxy].endpoint"
        ),
        "personal_proxy_not_started_speech_dependency": (
            "Personal proxy not started: the speech package is not installed; "
            "run pip install -r requirements-stt.txt"
        ),
        "personal_proxy_not_started_speech_model": (
            "Personal proxy not started: the speech model is not on this "
            "machine; run python setup_stt_model.py once"
        ),
        "personal_proxy_not_started_speech_device": (
            "Personal proxy not started: the speech engine cannot start on "
            "[personal_proxy].stt_device"
        ),
        "personal_proxy_not_started_ollama": (
            "Personal proxy not started: Ollama is not reachable at [backend].endpoint"
        ),
        "personal_proxy_not_started_check_model": (
            "Personal proxy not started: the check model is not installed in "
            "Ollama; see [personal_proxy].check_model"
        ),
        "personal_proxy_not_started_warm_up": (
            "Personal proxy not started: the check model did not answer"
        ),
        "personal_proxy_not_started_internal": (
            "Personal proxy not started: an unexpected error stopped the start"
        ),
        "mcp_server_disconnect_failed": "Error disconnecting server {server}",
        "mcp_tool_name_collision": "Tool name collision: {tool} ({server})",
        "mcp_server_call_failed": (
            "Server {server} failed during a tool call and was marked unavailable"
        ),
        "mcp_calling_tool": "Calling tool {tool} ({provider}): {summary}",
        "mcp_tool_call_failed": "Tool {tool} failed ({duration:.1f}s)",
        "mcp_tool_call_finished": "{tool} ({provider}) finished in {duration:.1f}s",
        "mcp_tool_call_cancelled": "Tool {tool} ({provider}) call was cancelled",
        "mcp_call_rejected_unknown_tool": "Tool call rejected: unknown tool {tool}",
        "mcp_call_rejected_tool_disabled": "Tool call rejected: {tool} is disabled",
        "mcp_call_rejected_tool_not_granted": (
            "Tool call rejected: {tool} is not approved for this project"
        ),
        "mcp_call_rejected_arguments": (
            "Tool call rejected: {tool} received unsupported arguments"
        ),
        "mcp_call_rejected_provider_not_connected": (
            "Tool call to {tool} rejected: provider {provider} is not connected"
        ),
        "tool_call_rejected_provider_unavailable": (
            "Tool call to {tool} rejected: provider {provider} is unavailable"
        ),
        "tool_call_rejected_untrusted_turn": (
            "Tool call to {tool} blocked: this turn already read untrusted "
            "text from {source}"
        ),
        "mcp_tool_adapter_rejected": (
            "MCP server {server} does not match its configured tool adapter"
        ),
        "replay_busy": "Cannot replay now: Jarvis is speaking",
        "replay_unavailable": "Nothing to replay for that message",
        "replay_tts_disabled": "Cannot replay: speech is turned off",
    },
    "ru": {
        "warming_model": "Прогреваю модель...",
        "ready_to_listen": "Ожидаю запрос",
        "processing_voice": "Обрабатываю голос...",
        "processing_text": "Обрабатываю текст...",
        "processing_attachment": "Обрабатываю вложение...",
        "speaking_response": "Произношу ответ...",
        "voice_guide_preparing": "Готовлю внешний ответ...",
        "voice_guide_speaking": "Озвучиваю внешний ответ...",
        "mic_detail_listening": "слушает",
        "mic_detail_muted": "не используется",
        "mic_detail_capture_failed": "захват остановлен",
        "mic_detail_off_mcp_mode": "выключен в режиме MCP",
        "mic_detail_off_proxy_not_started": "выключен: личный прокси не запущен",
        "backend_detail_ready": "отвечает",
        "backend_detail_proxy_ready": "модель проверки готова",
        "backend_detail_warmup_failed": "прогрев не удался",
        "backend_detail_request_failed": "сбой запроса",
        "tts_detail_ready": "озвучивает",
        "tts_detail_failed": "сбой синтеза",
        "tts_detail_load_failed": "сбой загрузки движка",
        "tts_detail_muted": "заглушено",
        "vision_detail_ready": "захват в норме",
        "vision_detail_failed": "сбой захвата",
        "camera_detail_disabled": "приватность выключена",
        "camera_detail_ready": "готова",
        "camera_detail_partial": "часть камер недоступна",
        "camera_detail_failed": "сбой захвата",
        "memory_detail_ready": "готова",
        "memory_detail_semantic_down": "семантический поиск недоступен",
        "memory_detail_file_full": "файл памяти заполнен",
        "memory_detail_files_unreadable": "файлы памяти недоступны",
        "camera_sources_unreachable": "Камера включена, но недоступны: {sources}",
        "context_reset": "Контекст диалога сброшен",
        "module_reset_unsupported": (
            "Сброс {module} запрошен, но пока не поддерживается движком"
        ),
        "hidden_mode_enabled": "Режим Hidden активирован: превью экрана скрыто",
        "open_mode_restored": "Режим Open восстановлен",
        "shutdown_requested": "Запрошено завершение работы Jarvis",
        "debug_mode_active": (
            "Режим отладки активен: обмен с моделью в этой сессии записывается, "
            "приватность не гарантируется"
        ),
        "model_options_failed": (
            "Не удалось получить список моделей Ollama - показано текущее значение"
        ),
        "microphone_options_failed": (
            "Не удалось получить список микрофонов - показано текущее значение"
        ),
        "microphone_capture_failed": (
            "Микрофон остановлен: Jarvis вас больше не слышит. Проверьте "
            "микрофон в настройках и перезапустите."
        ),
        "mic_toggle_after_capture_failed": (
            "Микрофон остановлен: сон/пробуждение ничего не меняет до перезапуска"
        ),
        "config_save_rejected_no_model": "Сохранение отменено: модель не выбрана",
        "config_save_rejected_invalid": (
            "Сохранение отменено: часть значений настроек недопустима"
        ),
        "config_save_rejected_would_not_load": (
            "Сохранение отменено, с такими настройками Jarvis не запустится: {reason}"
        ),
        "config_saved_restart_to_apply": (
            "Настройки сохранены - перезапустите Jarvis, чтобы применить"
        ),
        "warmup_failed": "Прогрев модели не удался - первый ответ может быть медленным",
        "warmup_succeeded": "Прогрев модели завершён",
        "personal_proxy_ready": "Личный прокси готов: модель проверки прогрета",
        "personal_proxy_starting": "Личный прокси ещё запускается.",
        "mic_awake": "Микрофон разбужен",
        "mic_asleep": "Микрофон усыплён",
        "reasoning_level_off": "Уровень мышления: выключен",
        "reasoning_level_low": "Уровень мышления: низкий",
        "reasoning_level_medium": "Уровень мышления: средний",
        "reasoning_level_high": "Уровень мышления: высокий",
        "response_mode_text": "Режим ответа: текст",
        "response_mode_voice": "Режим ответа: голос",
        "response_mode_text_voice": "Режим ответа: текст+голос",
        "mcp_enabled": "MCP включён",
        "mcp_enabled_degraded": "MCP включён (не всё подключилось)",
        "mcp_disabled": "MCP выключен",
        "mcp_server_unavailable": "Сервер «{server}» недоступен",
        "mcp_mode_token_file_unusable": (
            "MCP-сервер не запущен: файл токена {path} нельзя использовать; "
            "см. [mcp_mode].token_file"
        ),
        "mcp_mode_port_unavailable": (
            "MCP-сервер не запущен: порт {port} недоступен; измените [mcp_mode].port"
        ),
        "personal_proxy_control_refused": (
            "Режим личного прокси: этот элемент управления недоступен"
        ),
        "personal_proxy_inbox_full": (
            "Личный прокси: очередь ввода заполнена, сообщение отброшено"
        ),
        "personal_proxy_not_started_topics_file": (
            "Личный прокси не запущен: файл тем недоступен; "
            "см. [personal_proxy].topics_file"
        ),
        "personal_proxy_not_started_public_names_file": (
            "Личный прокси не запущен: файл публичных имён недоступен; "
            "см. [personal_proxy].public_names_file"
        ),
        "personal_proxy_not_started_api_key": (
            "Личный прокси не запущен: переменная с ключом API не задана или "
            "непригодна; см. [personal_proxy].api_key_env"
        ),
        "personal_proxy_not_started_endpoint": (
            "Личный прокси не запущен: адрес должен быть https или локальным "
            "http; см. [personal_proxy].endpoint"
        ),
        "personal_proxy_not_started_speech_dependency": (
            "Личный прокси не запущен: не установлен пакет распознавания речи; "
            "выполните pip install -r requirements-stt.txt"
        ),
        "personal_proxy_not_started_speech_model": (
            "Личный прокси не запущен: модели распознавания речи нет на этом "
            "компьютере; один раз выполните python setup_stt_model.py"
        ),
        "personal_proxy_not_started_speech_device": (
            "Личный прокси не запущен: распознавание речи не стартует на "
            "[personal_proxy].stt_device"
        ),
        "personal_proxy_not_started_ollama": (
            "Личный прокси не запущен: Ollama недоступна по [backend].endpoint"
        ),
        "personal_proxy_not_started_check_model": (
            "Личный прокси не запущен: модель проверки не установлена в Ollama; "
            "см. [personal_proxy].check_model"
        ),
        "personal_proxy_not_started_warm_up": (
            "Личный прокси не запущен: модель проверки не ответила"
        ),
        "personal_proxy_not_started_internal": (
            "Личный прокси не запущен: запуск остановила непредвиденная ошибка"
        ),
        "mcp_server_disconnect_failed": "Ошибка отключения сервера «{server}»",
        "mcp_tool_name_collision": "Конфликт имён инструментов: «{tool}» ({server})",
        "mcp_server_call_failed": (
            "Сервер «{server}» отказал во время вызова инструмента и помечен "
            "недоступным"
        ),
        "mcp_calling_tool": "Вызов инструмента «{tool}» ({provider}): {summary}",
        "mcp_tool_call_failed": (
            "Инструмент «{tool}» завершился с ошибкой ({duration:.1f} с)"
        ),
        "mcp_tool_call_finished": "«{tool}» ({provider}) завершён за {duration:.1f} с",
        "mcp_tool_call_cancelled": "Вызов «{tool}» ({provider}) отменён",
        "mcp_call_rejected_unknown_tool": (
            "Вызов отклонён: неизвестный инструмент «{tool}»"
        ),
        "mcp_call_rejected_tool_disabled": "Вызов отклонён: «{tool}» отключён",
        "mcp_call_rejected_tool_not_granted": (
            "Вызов отклонён: «{tool}» не разрешён для этого проекта"
        ),
        "mcp_call_rejected_arguments": (
            "Вызов отклонён: «{tool}» получил неподдерживаемые аргументы"
        ),
        "mcp_call_rejected_provider_not_connected": (
            "Вызов «{tool}» отклонён: провайдер «{provider}» не подключён"
        ),
        "tool_call_rejected_provider_unavailable": (
            "Вызов «{tool}» отклонён: провайдер «{provider}» недоступен"
        ),
        "tool_call_rejected_untrusted_turn": (
            "Вызов «{tool}» заблокирован: в этом ходе уже прочитан "
            "недоверенный текст от «{source}»"
        ),
        "mcp_tool_adapter_rejected": (
            "MCP-сервер {server} не соответствует настроенному адаптеру инструментов"
        ),
        "replay_busy": "Нельзя переслушать: Джарвис сейчас говорит",
        "replay_unavailable": "Нечего переслушать для этого сообщения",
        "replay_tts_disabled": "Нельзя переслушать: озвучивание выключено",
    },
}


def runtime_state_text(
    state: RuntimeState, language: str = DEFAULT_UI_LANGUAGE
) -> tuple[str, str]:
    return _RUNTIME_STATE_TEXT[language][state]


def module_label(module: ModuleId, language: str = DEFAULT_UI_LANGUAGE) -> str:
    return _MODULE_LABELS[language][module]


def ui_text(
    key: str,
    language: str = DEFAULT_UI_LANGUAGE,
    **format_args: str | int | float,
) -> str:
    return _MESSAGES[language][key].format(**format_args)
