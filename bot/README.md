# Nexus bot

The bot that runs inside a BotHive server.

## Run

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
# edit .env and add DISCORD_TOKEN and GEMINI_API_KEY
python3 -u bot.py
```

`cookies.txt` is optional and only needed for YouTube/music features.
