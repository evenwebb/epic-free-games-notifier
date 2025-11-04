# Epic Games Free Games Notifier

A lightweight Python application that monitors the Epic Games Store for free games and sends notifications via Apprise. Never miss a free game again!

## Features

- 🎮 **Automatic Detection**: Monitors Epic Games Store for current and upcoming free games
- 🔔 **Multi-Platform Notifications**: Uses Apprise to support 80+ notification services (Discord, Telegram, Pushover, Email, Slack, etc.)
- 🖼️ **Image Attachments**: Includes game cover images in notifications
- 📊 **Smart Tracking**: Prevents duplicate notifications using SQLite database
- ⚙️ **Flexible Configuration**: Easy YAML-based configuration
- 🔒 **Secure**: No hardcoded credentials, proper error handling
- 🚀 **Optimized**: Efficient with retry logic and connection pooling
- 📝 **Comprehensive Logging**: Detailed logs for monitoring and debugging

## Installation

1. **Clone or download this directory**

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Create configuration file**
   ```bash
   cp config.example.yaml config.yaml
   ```

4. **Edit config.yaml** and add your Apprise notification URLs

## Configuration

The `config.yaml` file controls all aspects of the notifier. Here's what you can configure:

### Apprise URLs

Add one or more notification service URLs. Examples:

```yaml
apprise:
  urls:
    - "discord://webhook_id/webhook_token"
    - "tgram://bottoken/ChatID"
    - "pover://user@token"
    - "mailto://user:pass@gmail.com"
```

See [Apprise documentation](https://github.com/caronc/apprise) for all supported services.

### Notification Settings

```yaml
notifications:
  notify_current: true      # Notify for currently free games
  notify_upcoming: false    # Notify for upcoming free games
  send_summary: false       # Send summary after each run
  send_errors: true         # Send notifications on errors
```

### Tracking Database

```yaml
tracker:
  db_path: "data/notifications.db"  # SQLite database path
  cleanup_days: 90                  # Keep history for 90 days
```

## Usage

### Basic Usage

Run the notifier:
```bash
python epic_notifier.py
```

### Test Notifications

Send a test notification to verify your configuration:
```bash
python epic_notifier.py --test
```

### View Statistics

View notification history and statistics:
```bash
python epic_notifier.py --stats
```

### Custom Config File

Use a different configuration file:
```bash
python epic_notifier.py --config my_config.yaml
```

### Debug Mode

Enable detailed logging:
```bash
python epic_notifier.py --log-level DEBUG
```

### Save Logs to File

Write logs to a file:
```bash
python epic_notifier.py --log-file logs/notifier.log
```

## Scheduling

### Linux/macOS (cron)

Edit your crontab:
```bash
crontab -e
```

Add a line to run every hour:
```cron
0 * * * * cd /path/to/epic-games-notifier && /usr/bin/python3 epic_notifier.py
```

Or run twice daily at 10 AM and 6 PM:
```cron
0 10,18 * * * cd /path/to/epic-games-notifier && /usr/bin/python3 epic_notifier.py
```

### Windows (Task Scheduler)

1. Open Task Scheduler
2. Create Basic Task
3. Set trigger (e.g., Daily at 10:00 AM)
4. Action: Start a program
5. Program: `python.exe`
6. Arguments: `epic_notifier.py`
7. Start in: `C:\path\to\epic-games-notifier`

### Docker

Create a `Dockerfile`:
```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "epic_notifier.py"]
```

Build and run:
```bash
docker build -t epic-notifier .
docker run -v $(pwd)/config.yaml:/app/config.yaml -v $(pwd)/data:/app/data epic-notifier
```

Use with cron for scheduling:
```cron
0 * * * * docker run --rm -v /path/to/config.yaml:/app/config.yaml -v /path/to/data:/app/data epic-notifier
```

## Command-Line Options

```
usage: epic_notifier.py [-h] [-c CONFIG] [-t] [-s] [-l {DEBUG,INFO,WARNING,ERROR,CRITICAL}] [-f LOG_FILE]

options:
  -h, --help            Show help message
  -c, --config CONFIG   Path to config file (default: config.yaml)
  -t, --test           Send test notification and exit
  -s, --stats          Show statistics and exit
  -l, --log-level      Set logging level (default: INFO)
  -f, --log-file       Write logs to file
```

## Security Best Practices

1. **Never commit `config.yaml`** with real credentials to version control
2. **Use environment variables** for sensitive data in production
3. **Restrict file permissions** on config.yaml: `chmod 600 config.yaml`
4. **Regularly update dependencies**: `pip install --upgrade -r requirements.txt`
5. **Review Apprise URLs** before sharing configuration files

## Troubleshooting

### No notifications received

1. Run with `--test` flag to verify notification setup
2. Check logs with `--log-level DEBUG`
3. Verify Apprise URL format in config.yaml
4. Ensure firewall allows outbound connections

### Duplicate notifications

- The tracker database prevents duplicates automatically
- Check that the database file is persisted between runs
- Verify `db_path` in config.yaml is correct

### Images not attaching

1. Check `download_images: true` in config.yaml
2. Verify internet connection for image downloads
3. Some notification services don't support image attachments
4. Check logs for download errors

## File Structure

```
epic-games-notifier/
├── epic_notifier.py           # Main application script
├── epic_games.py              # Epic Games API client
├── notification_manager.py    # Apprise notification handler
├── tracker.py                 # Notification tracking database
├── config.example.yaml        # Example configuration
├── config.yaml               # Your configuration (create this)
├── requirements.txt          # Python dependencies
├── README.md                 # This file
└── data/                     # Created automatically
    └── notifications.db      # SQLite tracking database
```

## How It Works

1. **Fetch**: Queries Epic Games Store API for free games
2. **Process**: Identifies currently free and upcoming free games
3. **Check**: Queries local database to see if notification was already sent
4. **Download**: Downloads game cover images (if enabled)
5. **Notify**: Sends notifications via Apprise to your configured services
6. **Track**: Records sent notifications to prevent duplicates
7. **Cleanup**: Periodically removes old tracking records

## Supported Notification Services

Apprise supports 80+ services including:

- **Messaging**: Discord, Slack, Telegram, Microsoft Teams, Mattermost
- **Email**: Gmail, Outlook, SMTP, Mailgun, SendGrid
- **Push**: Pushover, Pushbullet, Prowl, Notify My Android
- **SMS**: Twilio, MessageBird, Nexmo
- **Social**: Twitter
- **Home Automation**: Home Assistant, IFTTT
- **And many more!**

See the [full list](https://github.com/caronc/apprise#supported-notifications).

## Performance

- **Fast**: Uses connection pooling and HTTP/2
- **Reliable**: Automatic retry logic with exponential backoff
- **Efficient**: SQLite database for fast duplicate checking
- **Lightweight**: Minimal dependencies and resource usage

## Contributing

Found a bug or have a feature request? Feel free to open an issue or submit a pull request!

## License

This project is provided as-is for personal use. Epic Games and the Epic Games logo are trademarks of Epic Games, Inc.

## Disclaimer

This is an unofficial tool and is not affiliated with, endorsed by, or connected to Epic Games, Inc. Use at your own discretion.
