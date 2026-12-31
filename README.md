# CF SSH Tunnel + Mail Deploy

Разворачивает Cloudflare Quick Tunnel для SSH + отправку нового URL на почту при смене адреса.

## Что делает

1. Устанавливает `cloudflared` (если нет)
2. Копирует `gmail.py` (отправка через Gmail API, не SMTP)
3. Создаёт systemd user-сервис для туннеля
4. Ставит cron-скрипт который следит за URL и шлёт письмо при смене
5. Письмо содержит готовую команду подключения + инструкцию

## Быстрый старт

```bash
git clone https://github.com/YOUR_USER/cf-ssh-mail-deploy.git
cd cf-ssh-mail-deploy
./deploy.sh --mail-to your@email.com
```

## Требования

- Linux с systemd (user-сервисы)
- `cloudflared` (ставится автоматически)
- `python3`
- Gmail OAuth токены в `~/.gmail_tokens.json` (получить: `python3 gmail.py auth`)

## Gmail авторизация (один раз)

1. Создай OAuth Client ID в Google Cloud Console (Desktop app)
2. Положи `client_secret.json` рядом с gmail.py
3. `python3 gmail.py auth` — откроется браузер, разреши доступ
4. Токены сохранятся в `~/.gmail_tokens.json`

## Управление

```bash
# Статус туннеля
systemctl --user status cloudflared-ssh-tunnel

# Текущий URL
journalctl --user -u cloudflared-ssh-tunnel | grep trycloudflare | tail -1

# Логи отправщика
cat ~/.local/bin/cf_tunnel_email.sh  # сам скрипт
crontab -l | grep cf_tunnel          # cron

# Остановить
systemctl --user stop cloudflared-ssh-tunnel
crontab -l | grep -v cf_tunnel | crontab -
```

## Подключение с другого хоста

```bash
ssh -o ProxyCommand="cloudflared access ssh --hostname %h" user@<trycloudflare-url>
```

Или добавь в `~/.ssh/config`:
```
Host my-tunnel
  HostName <trycloudflare-url>
  User user
  ProxyCommand "cloudflared access ssh --hostname %h"
  StrictHostKeyChecking no
```