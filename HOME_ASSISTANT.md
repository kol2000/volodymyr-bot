# Bubus в Home Assistant

Подготовлен отдельный исходящий клиент TLS. Брокер и NAS не настраивались. Требуются доступ к брокеру, доверенный сертификат и выделенный пользователь. Не используйте учётную запись администратора. См. [MQTT Discovery](https://www.home-assistant.io/integrations/mqtt/), [срок действия сенсора](https://www.home-assistant.io/integrations/sensor.mqtt/) и [Paho](https://eclipse.dev/paho/files/paho.mqtt.python/html/client.html).

После согласования разрешите клиенту запись только в bubus/monitor/state, bubus/monitor/availability, homeassistant/sensor/bubus/+/config и homeassistant/binary_sensor/bubus/+/config. Подписки и команды не нужны. У Home Assistant должны быть права чтения. Не открывайте порт извне.

В корне проекта под пользователем службы создайте отдельное окружение.

```bash
python3 -m venv state/mqtt-venv
state/mqtt-venv/bin/pip install 'paho-mqtt==2.1.0'
```

Создайте /etc/bubus-mqtt.env с правами root 0600. Переменные BUBUS_MQTT_HOST, BUBUS_MQTT_USER, BUBUS_MQTT_PASSWORD обязательны. BUBUS_MQTT_PORT по умолчанию 8883, BUBUS_MQTT_CA указывает путь к доверенному CA, BUBUS_MQTT_SECONDS от 15 до 300, обычно 60. Не передавайте содержимое файла в чат.

Пример отдельного /etc/systemd/system/bubus-mqtt.service после разрешения владельца.

```ini
[Unit]
Description=Bubus MQTT telemetry
After=network-online.target
[Service]
User=botadmin
WorkingDirectory=/home/botadmin/volodymyr_bot
EnvironmentFile=/etc/bubus-mqtt.env
ExecStart=/home/botadmin/volodymyr_bot/state/mqtt-venv/bin/python -B bubus_mqtt.py
Restart=on-failure
RestartSec=30
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=read-only
PrivateTmp=yes
[Install]
WantedBy=multi-user.target
```

Проверить systemd-analyze verify и затем daemon-reload и enable --now bubus-mqtt.service. Проверить одно устройство с 22 сущностями, отсутствие персональных полей и повторных идентификаторов. Клиент публикует retained discovery и availability, LWT offline. Состояние без retain, срок три интервала. При возрасте снимка от 15 минут клиент публикует offline. Сбой бота отражает online, полное падение ВМ ловит брокер. Для независимого оповещения нужна автоматизация HA на off и unavailable. Для отката disable --now. Не удалять retained discovery до согласования. Связь с настоящим брокером, TLS и обработка LWT в HA пока не проверены.
