# News Fetcher

This project is designed to automatically fetch news articles daily based on specified keywords from multiple sources, categorize them, remove duplicates, and output the results in Markdown format. It also provides options to send notifications via Telegram or email.

## Features

- Fetch news from Google Alerts and other sources.
- Categorize articles into Funeral, Care, and Travel based on keywords.
- Remove duplicate articles.
- Output results in Markdown format.
- Optional notifications via Telegram and email.

## Installation

1. Clone the repository:
   ```
   git clone https://github.com/yourusername/news-fetcher.git
   cd news-fetcher
   ```

2. Install the required dependencies:
   ```
   pip install -r requirements.txt
   ```

3. Configure environment variables by copying `.env.example` to `.env` and filling in the necessary values:
   ```
   cp .env.example .env
   ```

## Configuration

- **Google Alerts RSS Feeds**: Update the RSS feed URLs in the `.env` file.
- **Telegram Notifications**: Set `USE_TELEGRAM=True` and provide your `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`.
- **Email Notifications**: Set `USE_EMAIL=True` and provide your `SMTP_SENDER`, `SMTP_PASSWORD`, and `SMTP_RECEIVER`.

## Usage

To run the application, execute the following command:
```
python src/main.py
```

You can also set up a scheduled task to run this script daily using Task Scheduler on Windows or cron jobs on macOS/Linux.

## Compliance

Please ensure that you comply with the terms of service of the sources you are scraping. Be mindful of the frequency of your requests to avoid being blocked.

## License

This project is licensed under the MIT License. See the LICENSE file for more details.