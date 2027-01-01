# CF SSH Tunnel + Mail Deploy

Разворачивает **Cloudflare Quick Tunnel для SSH** + автоматическую отправку нового адреса на почту при его смене.

Замечает смену URL туннеля, отправляет письмо с готовой командой подключения и инструкцией — не нужно лезть на хост чтобы узнать актуальный адрес.

---

## Что делает

1. Устанавливает `cloudflared` (если нет)
2. Копирует `gmail.py` — отправка через **Gmail API** (не SMTP, работает через порт 443 который не блокируется)
3. Создаёт systemd user-сервис для туннеля (`cloudflared-ssh-tunnel`)
4. Ставит cron-скрипт который следит за URL и шлёт письмо при смене
5. Письмо содержит готовую команду подключения + инструкцию для `~/.ssh/config`

---

## Требования

- Linux с systemd (user-сервисы)
- `cloudflared` (ставится автоматически)
- `python3` + `requests`
- Gmail OAuth токены (см. ниже)

---

## Установка

### 1. Клонировать

```bash
git clone https://github.com/KrasniOktyabr/cf-ssh-mail-deploy.git
cd cf-ssh-mail-deploy
```

### 2. Настроить Gmail OAuth (один раз)

#### 2a. Создать OAuth Client ID в Google Cloud Console

1. Зайди на https://console.cloud.google.com/apis/credentials
2. **+ CREATE CREDENTIALS** → **OAuth client ID**
3. Если первый раз — настрой **OAuth consent screen**:
   - User Type: **External**
   - Добавь свой email в **Test users**
4. Application type: **Desktop app**
5. Скачай `client_secret.json`

#### 2b. Сохранить credentials

```bash
# Создай файл с credentials
cat > ~/.gmail_credentials.json << 'EOF'
{
  "client_id": "ТВОЙ_CLIENT_ID.apps.googleusercontent.com",
  "client_secret": "ТВОЙ_CLIENT_SECRET"
}
EOF
chmod 600 ~/.gmail_credentials.json
```

#### 2c. Получить токены

```bash
python3 gmail.py auth
```

Откроется браузер — разреши доступ. Токены сохранятся в `~/.gmail_tokens.json`.

> **Важно:** Токены действительны indefinitely (refresh_token). Если токен отозван — запусти `python3 gmail.py auth` заново.

### 3. Запустить deploy

```bash
./deploy.sh --mail-to max.pwr.3316@gmail.com
```

Или без флага (по умолчанию `max.pwr.3316@gmail.com`):

```bash
./deploy.sh
```

---

## Что создаётся

| Что | Путь |
|---|---|
| Systemd сервис | `~/.config/systemd/user/cloudflared-ssh-tunnel.service` |
| Email watcher | `~/.local/bin/cf_tunnel_email.sh` |
| Cron задача | `*/2 * * * *` (каждые 2 минуты) |
| State файл | `~/.cf_local_tunnel_url` |
| Gmail токены | `~/.gmail_tokens.json` |
| Gmail credentials | `~/.gmail_credentials.json` |

---

## Управление

### Туннель

```bash
# Статус
systemctl --user status cloudflared-ssh-tunnel

# Текущий URL
journalctl --user -u cloudflared-ssh-tunnel | grep trycloudflare | tail -1

# Перезапуск (сменит URL)
systemctl --user restart cloudflared-ssh-tunnel

# Остановить
systemctl --user stop cloudflared-ssh-tunnel

# Отключить автозапуск
systemctl --user disable cloudflared-ssh-tunnel
```

### Email watcher

```bash
# Проверить cron
crontab -l | grep cf_tunnel

# Запустить вручную
~/.local/bin/cf_tunnel_email.sh

# Удалить cron
crontab -l | grep -v cf_tunnel | crontab -
```

### Gmail

```bash
# Проверить что токены работают
python3 gmail.py list 5

# Отправить тестовое письмо
python3 gmail.py send test@example.com "Test" --body "Hello"

# Переавторизоваться
python3 gmail.py auth
```

---

## Подключение с другого хоста

### Быстрый тест (без конфига)

```bash
ssh -o ProxyCommand="cloudflared access ssh --hostname %h" \
    -o StrictHostKeyChecking=no \
    user@<trycloudflare-url>
```

### Через SSH config

Добавь в `~/.ssh/config`:

```
Host my-tunnel
  HostName <trycloudflare-url>
  User user
  ProxyCommand "cloudflared access ssh --hostname %h"
  StrictHostKeyChecking no
```

Потом просто:

```bash
ssh my-tunnel
```

---

## Как это работает

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────┐
│  cloudflared    │────▶│  Cloudflare Edge │◀────│  Твой хост  │
│  (туннель)      │     │  (trycloudflare) │     │  (клиент)   │
└─────────────────┘     └──────────────────┘     └─────────────┘
        │
        ▼
┌─────────────────┐     ┌──────────────────┐
│  systemd        │     │  Gmail API       │
│  (автоперезапуск│     │  (письмо при     │
│   при падении)  │     │   смене URL)     │
└─────────────────┘     └──────────────────┘
        │
        ▼
┌─────────────────┐
│  cron (2 мин)   │
│  (проверка URL, │
│   отправка mail)│
└─────────────────┘
```

1. **cloudflared** создаёт Quick Tunnel → получает случайный URL `xxx.trycloudflare.com`
2. **systemd** следит чтобы процесс не упал (`Restart=always`)
3. **cron** каждые 2 минуты проверяет URL в логах
4. Если URL изменился → отправляет письмо через **Gmail API**
5. Письмо содержит готовую команду + инструкцию

---

## Надёжность

| Сценарий | Что происходит |
|---|---|
| cloudflared упал | systemd перезапускает через 5 сек |
| Хост перезагрузился | `Linger=yes` + `enabled` → сервис стартует автоматически |
| URL сменился | cron замечает → письмо на почту |
| Токен Gmail истёк | gmail.py автоматически рефрешит через refresh_token |
| Токен отозван | Нужно вручную: `python3 gmail.py auth` |

---

## Безопасность

- **Не коммить** `~/.gmail_credentials.json` и `~/.gmail_tokens.json` в git
- Токены хранятся с правами `600` (только владелец)
- GitHub push protection может заблокировать коммит если обнаружит секреты
- Quick Tunnel URL публичный — но SSH требует аутентификацию

---

## Удаление

```bash
# Остановить сервис
systemctl --user stop cloudflared-ssh-tunnel
systemctl --user disable cloudflared-ssh-tunnel

# Удалить cron
crontab -l | grep -v cf_tunnel | crontab -

# Удалить файлы
rm ~/.config/systemd/user/cloudflared-ssh-tunnel.service
rm ~/.local/bin/cf_tunnel_email.sh
rm ~/.cf_local_tunnel_url

# (опционально) удалить токены
rm ~/.gmail_tokens.json ~/.gmail_credentials.json
```

---

## Troubleshooting

### Туннель не поднимается

```bash
# Проверить логи
journalctl --user -u cloudflared-ssh-tunnel -n 50

# Запустить вручную
cloudflared tunnel --url ssh://localhost:22
```

### Письмо не приходит

```bash
# Проверить cron
crontab -l | grep cf_tunnel

# Запустить watcher вручную с отладкой
bash -x ~/.local/bin/cf_tunnel_email.sh

# Проверить Gmail
python3 gmail.py list 1
```

### SSH через туннель не работает

```bash
# Проверить что SSH слушает на localhost:22
ss -tlnp | grep :22

# Проверить что cloudflared видит туннель
cloudflared tunnel --url ssh://localhost:22 --metrics 127.0.0.1:3000
# потом: curl http://127.0.0.1:3000/quicktunnel
```

---

## Лицензия

MIT — используй как хочешь.