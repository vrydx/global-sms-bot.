# Global SMS Directory

Country-specific public website links only. The bot does not read SMS inboxes or retrieve or forward OTPs. Public SMS inboxes are shared and unsuitable for sensitive messages. Links are not verified live.

## Hosting
Python 3.9+ with no third-party dependencies. Build: `python -m py_compile bot.py web.py`. Start: `python web.py`. Health endpoint: `/healthz`.

Set `TELEGRAM_BOT_TOKEN` in the hosting dashboard to a new BotFather token. Do not commit credentials. Revoke any previously shared token. Optional `TELEGRAM_OWNER_ID` restricts the bot to your own Telegram numeric user ID; without it the directory is accessible to private chats with the bot. Set `PUBLIC_BASE_URL` if the host does not provide `RENDER_EXTERNAL_URL`. The webhook authenticates incoming requests with a secret generated at startup unless `TELEGRAM_WEBHOOK_SECRET` is configured.

Commands: `/start`, `/id`, country names and country codes. The server can start without credentials but Telegram access remains disabled until configured.
